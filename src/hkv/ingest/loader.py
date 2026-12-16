"""Load Knesset OData into the core schema.

Every step: fetch pages -> store a source_snapshot per page -> upsert rows keyed by official IDs.
Re-running a step is idempotent; real changes are kept in row_revision by trigger.
Rows that cannot be stored cleanly become data_issue rows instead of being dropped silently.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from collections import Counter
from contextlib import contextmanager
from typing import Iterator
from uuid import UUID

import psycopg

from hkv.ingest import dates, kinds, mapping as m
from hkv.sources.odata import Page, PageSource, chunks, or_filter

log = logging.getLogger("hkv.ingest")

START_MOVE_LIMIT = dt.timedelta(days=30)   # see Loader._position
# The history check (Loader._check_history): how many rows one load may shorten, or MKs it may leave without a
# faction, before it is taken for a source error. MKs resign and switch factions a few at a time.
HISTORY_LOSS_DAYS = 30
HISTORY_LOSS_ROWS = 5
FACTION_LOSS_MKS = 5


class SourceDamage(RuntimeError):
    """A reference load would rewrite history beyond the limits above; nothing of it is applied."""


def _lost_days(old: tuple, new: tuple, today: dt.date) -> int:
    """Days up to today that were inside the old interval and are not inside the new one (open upper = None)."""
    a, b = old[0], min(old[1] or today, today)
    c, d = new[0], min(new[1] or today, today)
    if b <= a:
        return 0
    kept = max(0, (min(b, d) - max(a, c)).days)
    return (b - a).days - kept


class Loader:
    def __init__(self, conn: psycopg.Connection, v4: PageSource, *, accept_source_changes: bool = False) -> None:
        # Autocommit, so every `with conn.transaction()` below is a real transaction that commits on exit.
        # Without it the first bare SELECT opens an implicit transaction and every block becomes a mere
        # savepoint: nothing is durable until the connection closes, and a killed worker loses everything.
        conn.autocommit = True
        self.conn = conn
        self.v4 = v4
        self.accept_source_changes = accept_source_changes   # skip the history check once, after review
        self.run_id: UUID | None = None
        self.counts: Counter[str] = Counter()

    # -- bookkeeping ------------------------------------------------------------------------------

    @contextmanager
    def run(self, resource: str, watermark: dict | None = None, atomic: bool = True,
            source: str = "knesset_odata_v4") -> Iterator[None]:
        """One ingestion_run. atomic=True: everything in one transaction. atomic=False: the body commits
        its own batches (long steps, resumable), and the run row records the outcome."""
        self.counts = Counter()
        with self.conn.transaction():
            self.run_id = self.conn.execute(
                "INSERT INTO ingestion_run (source, resource, watermark_before) VALUES (%s, %s, %s) RETURNING id",
                (source, resource, json.dumps(watermark) if watermark else None),
            ).fetchone()[0]
        try:
            if atomic:
                with self.conn.transaction():
                    yield
            else:
                yield
            with self.conn.transaction():
                self.conn.execute(
                    "UPDATE ingestion_run SET status = 'succeeded', finished_at = now(), counts = %s, watermark_after = %s WHERE id = %s",
                    (json.dumps(self.counts), json.dumps(watermark) if watermark else None, self.run_id),
                )
        except Exception as e:
            with self.conn.transaction():
                self.conn.execute(
                    "UPDATE ingestion_run SET status = 'failed', finished_at = now(), counts = %s, error = %s WHERE id = %s",
                    (json.dumps(self.counts), repr(e)[:2000], self.run_id),
                )
            raise

    def snapshot(self, page: Page) -> UUID:
        key = getattr(self.v4, "object_key", lambda p: None)(page)
        self.counts["pages"] += 1
        return self.conn.execute(
            """INSERT INTO source_snapshot (source, resource, request, content_sha256, object_key, row_count, ingestion_run_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (page.source, page.resource, page.request, page.sha256, key, len(page.rows), self.run_id),
        ).fetchone()[0]

    def issue(self, issue_type: str, severity: str, details: dict, *, table: str | None = None,
              entity_id: UUID | None = None, external_ref: str | None = None, snapshot: UUID | None = None) -> None:
        """Record once per (type, entity/external ref) while open."""
        exists = self.conn.execute(
            """SELECT 1 FROM data_issue WHERE status = 'open' AND issue_type = %s
               AND entity_id IS NOT DISTINCT FROM %s AND external_ref IS NOT DISTINCT FROM %s""",
            (issue_type, entity_id, external_ref),
        ).fetchone()
        if not exists:
            self.conn.execute(
                """INSERT INTO data_issue (entity_table, entity_id, external_ref, issue_type, severity, details, source_snapshot_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (table, entity_id, external_ref, issue_type, severity, json.dumps(details, ensure_ascii=False, default=str), snapshot),
            )
        self.counts[f"issue:{issue_type}"] += 1

    # -- reference data ---------------------------------------------------------------------------

    def load_reference(self) -> None:
        self.load_terms()
        self.load_statuses()
        self.load_people()
        self.load_factions()
        self.load_positions()

    def load_terms(self) -> None:
        with self.run("KNS_KnessetDates"):
            rows: list[dict] = []
            for page in self.v4.pages("KNS_KnessetDates", {"$orderby": "Id"}):
                self.snapshot(page)
                rows += page.rows
            starts: dict[int, str] = {}
            names: dict[int, str] = {}
            for r in rows:
                n = r["KnessetNum"]
                if r["PlenumStart"] and (n not in starts or r["PlenumStart"][:10] < starts[n]):
                    starts[n] = r["PlenumStart"][:10]
                names.setdefault(n, m.strip(r["Name"]))
            ordered = sorted(starts)
            for i, n in enumerate(ordered):
                ended = starts[ordered[i + 1]] if i + 1 < len(ordered) else None
                self.conn.execute(
                    """INSERT INTO knesset_term (number, name_he, started_on, ended_on) VALUES (%s, %s, %s, %s)
                       ON CONFLICT (number) DO UPDATE SET name_he = EXCLUDED.name_he, started_on = EXCLUDED.started_on, ended_on = EXCLUDED.ended_on""",
                    (n, names[n], starts[n], ended),
                )
                self.counts["terms"] += 1

    def load_statuses(self) -> None:
        with self.run("KNS_Status"):
            for page in self.v4.pages("KNS_Status", {"$orderby": "Id"}):
                self.snapshot(page)
                for r in page.rows:
                    self.conn.execute(
                        """INSERT INTO bill_status (knesset_status_id, label_he, is_active) VALUES (%s, %s, %s)
                           ON CONFLICT (knesset_status_id) DO UPDATE SET label_he = EXCLUDED.label_he, is_active = EXCLUDED.is_active""",
                        (r["Id"], m.strip(r["Desc"]), r["IsActive"]),
                    )
                    self.counts["statuses"] += 1

    def load_people(self) -> None:
        with self.run("KNS_Person"):
            for page in self.v4.pages("KNS_Person", {"$orderby": "Id"}):
                snap = self.snapshot(page)
                for r in page.rows:
                    self.conn.execute(
                        """INSERT INTO person (knesset_person_id, first_name_he, last_name_he, gender, source_updated_at, source_snapshot_id)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON CONFLICT (knesset_person_id) DO UPDATE SET first_name_he = EXCLUDED.first_name_he,
                             last_name_he = EXCLUDED.last_name_he, gender = EXCLUDED.gender,
                             source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                        (r["Id"], m.strip(r["FirstName"]) or "", m.strip(r["LastName"]) or "", m.GENDERS.get(r["GenderDesc"]),
                         r["LastUpdatedDate"], snap),
                    )
                    self.counts["people"] += 1

    def load_factions(self) -> None:
        with self.run("KNS_Faction"):
            for page in self.v4.pages("KNS_Faction", {"$orderby": "Id"}):
                snap = self.snapshot(page)
                for r in page.rows:
                    start, finish = m.day(r["StartDate"]), m.day(r["FinishDate"])
                    bounds = "[]" if finish is not None and finish <= start else "[)"
                    self.conn.execute(
                        """INSERT INTO faction (knesset_faction_id, term_number, name_he, valid, source_updated_at, source_snapshot_id)
                           VALUES (%s, %s, %s, daterange(%s::date, %s::date, %s), %s, %s)
                           ON CONFLICT (knesset_faction_id) DO UPDATE SET term_number = EXCLUDED.term_number, name_he = EXCLUDED.name_he,
                             valid = EXCLUDED.valid, source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                        (r["Id"], r["KnessetNum"], m.strip(r["Name"]), start, finish, bounds, r["LastUpdatedDate"], snap),
                    )
                    self.counts["factions"] += 1

    def load_positions(self) -> None:
        positions = sorted(m.MANDATE_POSITIONS | {m.FACTION_MEMBER_POSITION})
        with self.run("KNS_PersonToPosition"):
            before = self._history()
            people = dict(self.conn.execute("SELECT knesset_person_id, id FROM person").fetchall())
            factions = dict(self.conn.execute("SELECT knesset_faction_id, id FROM faction").fetchall())
            self.term_starts = {n: d.isoformat() for n, d in self.conn.execute("SELECT number, started_on FROM knesset_term")}
            # the earliest start each stored row has had, current or superseded (row_revision)
            self.earliest_start = {}
            for table in ("mandate", "faction_membership"):
                for rid, lo in self.conn.execute(
                        f"""SELECT t.knesset_position_row_id, least(lower(t.valid), min(lower((r.old_row->>'valid')::daterange)))
                            FROM {table} t LEFT JOIN row_revision r ON r.table_name = %s AND r.row_id = t.id
                            WHERE t.knesset_position_row_id IS NOT NULL GROUP BY t.id""", (table,)):
                    self.earliest_start[rid] = lo
            for page in self.v4.pages("KNS_PersonToPosition", {"$filter": or_filter("PositionID", positions), "$orderby": "Id"}):
                snap = self.snapshot(page)
                for r in page.rows:
                    if r["PositionID"] not in positions:
                        continue
                    self._position(r, snap, people, factions)
            # rows rejected as overlapping by an earlier run and stored since
            self.conn.execute(
                """UPDATE data_issue d SET status = 'resolved', resolved_at = now()
                   WHERE d.status = 'open' AND d.issue_type = 'overlapping_interval' AND d.external_ref LIKE 'KNS_PersonToPosition:%'
                     AND split_part(d.external_ref, ':', 2)::int IN (SELECT knesset_position_row_id FROM faction_membership
                                                                     UNION ALL SELECT knesset_position_row_id FROM mandate)""")
            self._check_history(before, self._history())

    def _history(self) -> dict:
        """What a source error would break: every stored mandate/membership interval, and who has a faction today."""
        rows = {}
        for table in ("mandate", "faction_membership"):
            for rid, pid, lo, hi in self.conn.execute(
                    f"SELECT knesset_position_row_id, person_id, lower(valid), upper(valid) FROM {table} WHERE knesset_position_row_id IS NOT NULL"):
                rows[(table, rid)] = (pid, lo, hi)
        in_faction = {r[0] for r in self.conn.execute(
            "SELECT DISTINCT fm.person_id FROM faction_membership fm WHERE fm.valid @> current_date")}
        return {"rows": rows, "in_faction": in_faction}

    def _check_history(self, before: dict, after: dict) -> None:
        """The source has rewritten history by mistake (2026-11-04: 117 MKs' mandates moved to start a week before
        they ended). A load that shortens more than a few stored intervals by over a month, or takes the faction
        away from more than a few sitting MKs, is rolled back whole: the site keeps the previous data, the update
        fails and alerts. If the source is right, `hkv update --accept-source-changes` applies it once."""
        today = dt.date.today()
        shortened = []
        for key, (pid, lo, hi) in before["rows"].items():
            new = after["rows"].get(key)
            lost = _lost_days((lo, hi), (new[1], new[2]) if new else (today, today), today)
            if lost > HISTORY_LOSS_DAYS:
                shortened.append((key, lo, hi, new[1:] if new else None, lost))
        unfactioned = before["in_faction"] - after["in_faction"]
        if len(shortened) <= HISTORY_LOSS_ROWS and len(unfactioned) <= FACTION_LOSS_MKS:
            return
        msg = (f"KNS_PersonToPosition: the source would shorten {len(shortened)} stored mandates/memberships by more than "
               f"{HISTORY_LOSS_DAYS} days and leave {len(unfactioned)} MKs without a faction today; nothing was applied. "
               + "; ".join(f"{t}:{rid} {lo}..{hi} -> {new[0]}..{new[1]}" if new else f"{t}:{rid} {lo}..{hi} -> gone"
                           for (t, rid), lo, hi, new, _ in shortened[:5])
               + ". Check the source; if it is right, run hkv update --accept-source-changes")
        if self.accept_source_changes:
            log.warning("accepted: %s", msg)
            return
        raise SourceDamage(msg)

    def _position(self, r: dict, snap: UUID, people: dict, factions: dict) -> None:
        ref = f"KNS_PersonToPosition:{r['Id']}"
        start, finish = m.day(r["StartDate"]), m.day(r["FinishDate"])
        person = people.get(r["PersonID"])
        # 1900-01-01 is used by the source as a placeholder for an unknown start date
        if person is None or start is None or start < "1948-01-01" or r["KnessetNum"] is None:
            self.issue("position_unresolvable", "warning", {"row": r}, external_ref=ref, snapshot=snap)
            return
        if finish is not None and finish <= start:
            self.issue("zero_length_position", "info", {"row": r}, external_ref=ref, snapshot=snap)
            return
        # On 2026-11-04 the source moved the start of the outgoing Knesset's open mandates and memberships to the
        # date the next Knesset was elected (2022 -> 2026-11-03), which would drop four years of votes from those
        # MKs' statistics. A start does not legitimately move later by more than a month, so such an update keeps
        # the earliest start the row has had and is recorded for review; the finish and everything else still apply.
        kept = self.earliest_start.get(r["Id"])
        if kept is not None and start > (kept + START_MOVE_LIMIT).isoformat():
            self.issue("position_start_moved", "warning", {"row": r, "kept_start": kept}, external_ref=ref, snapshot=snap)
            start = kept.isoformat()
        if r["PositionID"] in m.MANDATE_POSITIONS:
            sql = """INSERT INTO mandate (person_id, term_number, valid, knesset_position_row_id, source_updated_at, source_snapshot_id)
                     VALUES (%s, %s, daterange(%s::date, %s::date), %s, %s, %s)
                     ON CONFLICT (knesset_position_row_id) DO UPDATE SET person_id = EXCLUDED.person_id, term_number = EXCLUDED.term_number,
                       valid = EXCLUDED.valid, source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id"""
            params = (person, r["KnessetNum"], start, finish, r["Id"], r["LastUpdatedDate"], snap)
            kind = "mandates"
        else:
            faction = factions.get(r["FactionID"])
            if faction is None:
                self.issue("position_unknown_faction", "warning", {"row": r}, external_ref=ref, snapshot=snap)
                return
            sql = """INSERT INTO faction_membership (person_id, faction_id, valid, knesset_position_row_id, source_updated_at, source_snapshot_id)
                     VALUES (%s, %s, daterange(%s::date, %s::date), %s, %s, %s)
                     ON CONFLICT (knesset_position_row_id) DO UPDATE SET person_id = EXCLUDED.person_id, faction_id = EXCLUDED.faction_id,
                       valid = EXCLUDED.valid, source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id"""
            params = (person, faction, start, finish, r["Id"], r["LastUpdatedDate"], snap)
            kind = "faction_memberships"
        try:
            try:
                with self.conn.transaction():  # savepoint: one conflicting row must not abort the run
                    self.conn.execute(sql, params)
            except psycopg.errors.ExclusionViolation:
                # Since the 26th Knesset the source starts the new Knesset's memberships on election results day,
                # while the outgoing Knesset's run until the new one is sworn in. An MK is in one faction at a time:
                # the new membership starts with its Knesset, and the source's start is recorded.
                term_start = self.term_starts.get(r["KnessetNum"])
                if kind != "faction_memberships" or term_start is None or start >= term_start or (finish is not None and finish <= term_start):
                    raise
                with self.conn.transaction():
                    self.conn.execute(sql, (person, faction, term_start, *params[3:]))
                self.issue("membership_before_term", "info", {"row": r, "stored_start": term_start}, external_ref=ref, snapshot=snap)
            self.counts[kind] += 1
        except psycopg.errors.ExclusionViolation as e:
            self.issue("overlapping_interval", "warning", {"row": r, "error": str(e).splitlines()[0]}, external_ref=ref, snapshot=snap)
        except psycopg.errors.IntegrityError as e:
            self.issue("position_rejected", "warning", {"row": r, "error": str(e).splitlines()[0]}, external_ref=ref, snapshot=snap)

    # -- votes ------------------------------------------------------------------------------------

    def load_votes(self, date_from: dt.date, date_to: dt.date, *, resume: bool = False, label: str | None = None) -> list[int]:
        """Votes with date_from <= local vote date <= date_to, their sessions, bills and ballots.
        resume=True skips votes that already have ballots (ballots are committed per batch of votes)."""
        window = {"from": date_from.isoformat(), "to": date_to.isoformat()}
        flt = (f"VoteDateTime ge {date_from.isoformat()}T00:00:00+03:00 and "
               f"VoteDateTime lt {(date_to + dt.timedelta(days=1)).isoformat()}T00:00:00+02:00")
        with self.run("KNS_PlenumVote", window):
            rows: list[tuple[dict, UUID]] = []
            for page in self.v4.pages("KNS_PlenumVote", {"$filter": flt, "$orderby": "Id"}):
                snap = self.snapshot(page)
                rows += [(r, snap) for r in page.rows if date_from.isoformat() <= m.day(r["VoteDateTime"]) <= date_to.isoformat()]
            options = {r["ForOptionID"]: (r["ForOptionDesc"], snap) for r, snap in rows if r["ForOptionID"] is not None}
            for option_id in sorted(options):
                self._option(option_id, *options[option_id])
            self._load_sessions(sorted({r["SessionID"] for r, _ in rows}))
            sessions = {k: (i, t) for k, i, t in self.conn.execute("SELECT knesset_session_id, id, term_number FROM plenum_session")}
            for r, snap in rows:
                self._vote(r, snap, sessions)
        vote_ids = [r["Id"] for r, _ in rows]
        items = sorted({r["ItemID"] for r, _ in rows if r["ItemID"]})
        with self.run("KNS_Bill", {"items": len(items)}):
            self._load_bills(items)
            self._load_initiators(items)
            self.conn.execute(
                """INSERT INTO vote_subject (vote_id, bill_id, link_method)
                   SELECT v.id, b.id, 'item_id' FROM vote v JOIN bill b ON b.knesset_bill_id = v.knesset_item_id
                   WHERE v.knesset_vote_id = ANY(%s) ON CONFLICT DO NOTHING""",
                (vote_ids,),
            )
        with self.run("KNS_PlenumVoteResult", window, atomic=False):
            self._load_ballots(vote_ids, resume=resume, label=label or f"{date_from}..{date_to}")
        return vote_ids

    def _load_sessions(self, session_ids: list[int]) -> None:
        for chunk in chunks(session_ids):
            for page in self.v4.pages("KNS_PlenumSession", {"$filter": or_filter("Id", chunk)}):
                snap = self.snapshot(page)
                for r in page.rows:
                    self.conn.execute(
                        """INSERT INTO plenum_session (knesset_session_id, term_number, official_number, started_at, source_updated_at, source_snapshot_id)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON CONFLICT (knesset_session_id) DO UPDATE SET term_number = EXCLUDED.term_number, official_number = EXCLUDED.official_number,
                             started_at = EXCLUDED.started_at, source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                        (r["Id"], r["KnessetNum"], r["Number"], r["StartDate"], r["LastUpdatedDate"], snap),
                    )
                    self.counts["sessions"] += 1

    def _option(self, option_id: int, label: str | None, snap: UUID) -> None:
        kind = m.option_kind(option_id)
        self.conn.execute(
            """INSERT INTO vote_option_kind (knesset_option_id, label_he, motion_type, stage) VALUES (%s, %s, %s, %s)
               ON CONFLICT (knesset_option_id) DO UPDATE SET label_he = EXCLUDED.label_he
               WHERE vote_option_kind.label_he IS DISTINCT FROM EXCLUDED.label_he""",
            (option_id, m.strip(label) or "", kind.motion_type, kind.stage),
        )
        if kind.motion_type == "unknown":
            self.issue("unclassified_vote_option", "info", {"option": option_id, "label": label}, external_ref=f"ForOptionID:{option_id}", snapshot=snap)

    def _vote(self, r: dict, snap: UUID, sessions: dict) -> None:
        session = sessions.get(r["SessionID"])
        if session is None:
            self.issue("vote_without_session", "error", {"vote": r["Id"], "session": r["SessionID"]}, external_ref=f"KNS_PlenumVote:{r['Id']}", snapshot=snap)
            return
        session_id, term = session
        method = m.VOTE_METHODS.get(r["VoteMethodID"], "unknown")
        at, on = m.vote_time(r["VoteDateTime"])
        status = "valid" if r["VoteStatusCode"] == 7 else "pending_verification"
        self.conn.execute(
            """INSERT INTO vote (knesset_vote_id, session_id, knesset_item_id, term_number, occurred_at, occurred_on,
                                 source_occurred_at, source_occurred_on, ordinal,
                                 title_he, source_title_he, subject_he, for_option_id, for_option_he, against_option_id, against_option_he,
                                 method, is_no_confidence, status, source_status_code, present_in, source_updated_at, source_snapshot_id)
               VALUES (%(id)s, %(session)s, %(item)s, %(term)s, %(at)s, %(on)s, %(at)s, %(on)s,
                       %(ord)s, %(title)s, %(title)s, %(subject)s, %(for_id)s, %(for_he)s, %(against_id)s, %(against_he)s, %(method)s, %(noconf)s,
                       %(status)s, %(status_code)s, '{knesset_odata_v4}', %(updated)s, %(snap)s)
               ON CONFLICT (knesset_vote_id) DO UPDATE SET session_id = EXCLUDED.session_id, knesset_item_id = EXCLUDED.knesset_item_id,
                 term_number = EXCLUDED.term_number,
                 -- the shown date is derived (hkv.ingest.dates) and kept while the source's date is unchanged
                 occurred_at = CASE WHEN (vote.source_occurred_at, vote.source_occurred_on) IS NOT DISTINCT FROM (EXCLUDED.source_occurred_at, EXCLUDED.source_occurred_on) THEN vote.occurred_at ELSE EXCLUDED.occurred_at END,
                 occurred_on = CASE WHEN (vote.source_occurred_at, vote.source_occurred_on) IS NOT DISTINCT FROM (EXCLUDED.source_occurred_at, EXCLUDED.source_occurred_on) THEN vote.occurred_on ELSE EXCLUDED.occurred_on END,
                 occurred_basis = CASE WHEN (vote.source_occurred_at, vote.source_occurred_on) IS NOT DISTINCT FROM (EXCLUDED.source_occurred_at, EXCLUDED.source_occurred_on) THEN vote.occurred_basis END,
                 source_occurred_at = EXCLUDED.source_occurred_at, source_occurred_on = EXCLUDED.source_occurred_on,
                 ordinal = EXCLUDED.ordinal,
                 -- the shown title may be corrected by hand (hkv.ingest.kinds) and is kept while the source's is unchanged
                 title_he = CASE WHEN vote.source_title_he IS NOT DISTINCT FROM EXCLUDED.source_title_he THEN vote.title_he ELSE EXCLUDED.title_he END,
                 title_basis = CASE WHEN vote.source_title_he IS NOT DISTINCT FROM EXCLUDED.source_title_he THEN vote.title_basis END,
                 source_title_he = EXCLUDED.source_title_he, subject_he = EXCLUDED.subject_he,
                 for_option_id = EXCLUDED.for_option_id, for_option_he = EXCLUDED.for_option_he,
                 against_option_id = EXCLUDED.against_option_id, against_option_he = EXCLUDED.against_option_he,
                 method = EXCLUDED.method, is_no_confidence = EXCLUDED.is_no_confidence,
                 status = CASE WHEN vote.status IN ('cancelled', 'superseded') THEN vote.status ELSE EXCLUDED.status END,
                 source_status_code = EXCLUDED.source_status_code,
                 present_in = ARRAY(SELECT DISTINCT unnest(vote.present_in || EXCLUDED.present_in) ORDER BY 1),
                 source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
            {"id": r["Id"], "session": session_id, "item": r["ItemID"], "term": term, "at": at, "on": on, "ord": r["Ordinal"],
             "title": m.strip(r["VoteTitle"]) or "", "subject": m.strip(r["VoteSubject"]) or None,
             "for_id": r["ForOptionID"], "for_he": m.strip(r["ForOptionDesc"]), "against_id": r["AgainstOptionID"],
             "against_he": m.strip(r["AgainstOptionDesc"]), "method": method, "noconf": r["IsNoConfidenceInGov"],
             "status": status, "status_code": r["VoteStatusCode"], "updated": r["LastUpdatedDate"], "snap": snap},
        )
        self.counts["votes"] += 1

    def _load_bills(self, bill_ids: list[int]) -> None:
        wanted = set(bill_ids)
        for chunk in chunks(bill_ids):
            for page in self.v4.pages("KNS_Bill", {"$filter": or_filter("Id", chunk)}):
                snap = self.snapshot(page)
                for r in page.rows:
                    if r["Id"] not in wanted:
                        continue
                    self.conn.execute(
                        """INSERT INTO bill (knesset_bill_id, term_number, title_he, origin_type, bill_number, private_number, status_id,
                                             is_continuation, published_on, summary_he, source_updated_at, source_snapshot_id)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (knesset_bill_id) DO UPDATE SET term_number = EXCLUDED.term_number, title_he = EXCLUDED.title_he,
                             origin_type = EXCLUDED.origin_type, bill_number = EXCLUDED.bill_number, private_number = EXCLUDED.private_number,
                             status_id = EXCLUDED.status_id, is_continuation = EXCLUDED.is_continuation, published_on = EXCLUDED.published_on,
                             summary_he = EXCLUDED.summary_he, source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                        (r["Id"], r["KnessetNum"], m.strip(r["Name"]) or "", m.BILL_ORIGINS.get(m.strip(r["SubTypeDesc"])), r["Number"],
                         r["PrivateNumber"], r["StatusID"], r["IsContinuationBill"], m.day(r["PublicationDate"]), m.strip(r["SummaryLaw"]),
                         r["LastUpdatedDate"], snap),
                    )
                    self.counts["bills"] += 1

    def load_initiators(self, bill_ids: list[int]) -> None:
        with self.run("KNS_BillInitiator", {"bills": len(bill_ids)}, atomic=False):
            batches = list(chunks(sorted(bill_ids)))
            for i, chunk in enumerate(batches, 1):
                with self.conn.transaction():
                    self._load_initiators(chunk)
                if i % 20 == 0 or i == len(batches):
                    log.info("initiators: batch %d/%d, %d rows", i, len(batches), self.counts["initiators"])

    def _load_initiators(self, bill_ids: list[int]) -> None:
        """KNS_BillInitiator: IsInitiator=True -> initiator, False -> joined later."""
        wanted = set(bill_ids)
        bills = dict(self.conn.execute("SELECT knesset_bill_id, id FROM bill WHERE knesset_bill_id = ANY(%s)", (list(wanted),)).fetchall())
        people = dict(self.conn.execute("SELECT knesset_person_id, id FROM person").fetchall())
        for chunk in chunks(sorted(wanted)):
            for page in self.v4.pages("KNS_BillInitiator", {"$filter": or_filter("BillID", chunk)}):
                snap = self.snapshot(page)
                for r in page.rows:
                    bill, person = bills.get(r["BillID"]), people.get(r["PersonID"])
                    if bill is None or r["BillID"] not in wanted:
                        continue
                    if person is None:
                        self.issue("initiator_unknown_person", "warning", {"row": r}, external_ref=f"KNS_BillInitiator:{r['Id']}", snapshot=snap)
                        continue
                    self.conn.execute(
                        """INSERT INTO bill_initiator (bill_id, person_id, role, ordinal) VALUES (%s, %s, %s, %s)
                           ON CONFLICT (bill_id, person_id, role) DO UPDATE SET ordinal = EXCLUDED.ordinal""",
                        (bill, person, "initiator" if r["IsInitiator"] else "joined", r["Ordinal"]))
                    self.counts["initiators"] += 1

    def load_documents(self, bill_ids: list[int]) -> None:
        """KNS_DocumentBill: links to every official file of the given bills (proposals, committee versions, debate)."""
        with self.run("KNS_DocumentBill", {"bills": len(bill_ids)}, atomic=False):
            bills = dict(self.conn.execute("SELECT knesset_bill_id, id FROM bill WHERE knesset_bill_id = ANY(%s)", (bill_ids,)).fetchall())
            batches = list(chunks(sorted(bills)))
            for i, chunk in enumerate(batches, 1):
                with self.conn.transaction():
                    for page in self.v4.pages("KNS_DocumentBill", {"$filter": or_filter("BillID", chunk)}):
                        snap = self.snapshot(page)
                        for r in page.rows:
                            if r["BillID"] not in bills:
                                continue
                            self.conn.execute(
                                """INSERT INTO bill_document (knesset_document_id, bill_id, group_type_id, group_type_he, format, url,
                                                              source_updated_at, source_snapshot_id)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                   ON CONFLICT (knesset_document_id) DO UPDATE SET bill_id = EXCLUDED.bill_id, group_type_id = EXCLUDED.group_type_id,
                                     group_type_he = EXCLUDED.group_type_he, format = EXCLUDED.format, url = EXCLUDED.url,
                                     source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                                (r["Id"], bills[r["BillID"]], r["GroupTypeID"], m.strip(r["GroupTypeDesc"]), m.strip(r["ApplicationDesc"]),
                                 m.file_url(r["FilePath"]), r["LastUpdatedDate"], snap))
                            self.counts["documents"] += 1
                if i % 20 == 0 or i == len(batches):
                    log.info("documents: batch %d/%d, %d rows", i, len(batches), self.counts["documents"])

    def load_plenum_documents(self, session_ids: list[int]) -> None:
        """KNS_DocumentPlenumSession: links to the official files of the given sittings (above all the transcript)."""
        with self.run("KNS_DocumentPlenumSession", {"sessions": len(session_ids)}, atomic=False):
            sessions = dict(self.conn.execute("SELECT knesset_session_id, id FROM plenum_session WHERE knesset_session_id = ANY(%s)",
                                              (session_ids,)).fetchall())
            for chunk in chunks(sorted(sessions)):
                with self.conn.transaction():
                    for page in self.v4.pages("KNS_DocumentPlenumSession", {"$filter": or_filter("PlenumSessionID", chunk)}):
                        snap = self.snapshot(page)
                        for r in page.rows:
                            if r["PlenumSessionID"] not in sessions:
                                continue
                            self.conn.execute(
                                """INSERT INTO plenum_document (knesset_document_id, session_id, group_type_id, group_type_he, format, url,
                                                                source_updated_at, source_snapshot_id)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                   ON CONFLICT (knesset_document_id) DO UPDATE SET session_id = EXCLUDED.session_id, group_type_id = EXCLUDED.group_type_id,
                                     group_type_he = EXCLUDED.group_type_he, format = EXCLUDED.format, url = EXCLUDED.url,
                                     source_updated_at = EXCLUDED.source_updated_at, source_snapshot_id = EXCLUDED.source_snapshot_id""",
                                (r["Id"], sessions[r["PlenumSessionID"]], r["GroupTypeID"], m.strip(r["GroupTypeDesc"]), m.strip(r["ApplicationDesc"]),
                                 m.file_url(r["FilePath"]), r["LastUpdatedDate"], snap))
                            self.counts["plenum_documents"] += 1

    def _load_ballots(self, vote_ids: list[int], *, resume: bool = False, label: str = "") -> None:
        votes = dict(self.conn.execute("SELECT knesset_vote_id, id FROM vote WHERE knesset_vote_id = ANY(%s)", (vote_ids,)).fetchall())
        people = dict(self.conn.execute("SELECT knesset_person_id, id FROM person").fetchall())
        todo = sorted(vote_ids)
        if resume:
            done = {r[0] for r in self.conn.execute(
                "SELECT DISTINCT v.knesset_vote_id FROM ballot b JOIN vote v ON v.id = b.vote_id WHERE v.knesset_vote_id = ANY(%s)", (vote_ids,))}
            todo = [v for v in todo if v not in done]
            if done:
                log.info("%s ballots: resume, %d of %d votes already loaded", label, len(done), len(vote_ids))
        batches = list(chunks(todo, 10))
        started = time.monotonic()
        for i, chunk in enumerate(batches, 1):
            with self.conn.transaction():  # a batch is all-or-nothing, so resume can trust "has ballots"
                self._ballot_batch(chunk, votes, people)
            elapsed = time.monotonic() - started
            log.info("%s ballots: batch %d/%d, votes %d/%d, ballots %d, pages %d, %.1f s/page",
                     label, i, len(batches), min(i * 10, len(todo)), len(todo), self.counts["ballots"], self.counts["pages"],
                     elapsed / max(self.counts["pages"], 1))

    def _ballot_batch(self, chunk: list[int], votes: dict, people: dict) -> None:
        for page in self.v4.pages("KNS_PlenumVoteResult", {"$filter": or_filter("VoteID", chunk), "$orderby": "Id"}):
            snap = self.snapshot(page)
            for r in page.rows:
                vote = votes.get(r["VoteID"])
                if vote is None or r["VoteID"] not in chunk:
                    continue
                person = people.get(r["MkId"])
                ref = f"KNS_PlenumVoteResult:{r['Id']}"
                if person is None:
                    self.issue("ballot_unknown_person", "error", {"row": r}, external_ref=ref, snapshot=snap)
                    continue
                choice, participation = m.ballot_values(r["ResultCode"])
                if participation == "unknown":
                    self.issue("unknown_result_code", "warning", {"code": r["ResultCode"], "desc": r["ResultDesc"]},
                               external_ref=f"ResultCode:{r['ResultCode']}", snapshot=snap)
                self.conn.execute(
                    """INSERT INTO ballot (vote_id, person_id, choice, participation, source_result_code, knesset_ballot_id, voted_at,
                                           source_updated_at, source_snapshot_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (vote_id, person_id) DO UPDATE SET choice = EXCLUDED.choice, participation = EXCLUDED.participation,
                         source_result_code = EXCLUDED.source_result_code, knesset_ballot_id = EXCLUDED.knesset_ballot_id,
                         voted_at = EXCLUDED.voted_at, source_updated_at = EXCLUDED.source_updated_at,
                         source_snapshot_id = EXCLUDED.source_snapshot_id""",
                    (vote, person, choice, participation, r["ResultCode"], r["Id"], r["VoteDate"], r["LastUpdatedDate"], snap),
                )
                self.counts["ballots"] += 1

    # -- derived: faction and mandate at vote time -----------------------------------------------

    def resolve_affiliations(self, vote_ids: list[int]) -> None:
        with self.run("resolve_affiliations", {"votes": len(vote_ids)}):
            # the day a vote was held, where the source dates it by its sitting: factions are resolved on that day
            moved = dates.derive(self.conn, self.issue, vote_ids)
            # what a vote decides where the source's question says too little (the vote that installs a government)
            kinds.derive(self.conn, self.issue, vote_ids)
            vote_ids = sorted(set(vote_ids) | set(moved))
            self.counts["dates_moved"] += len(moved)
            scope = "v.knesset_vote_id = ANY(%(ids)s) AND b.faction_method IN ('unresolved', 'temporal_join')"
            # 1. membership interval contains the vote date; ambiguous if another membership ends that same day
            n1 = self.conn.execute(
                f"""UPDATE ballot b SET faction_id = fm.faction_id, faction_method = 'temporal_join',
                      faction_ambiguous = EXISTS (SELECT 1 FROM faction_membership o WHERE o.person_id = b.person_id
                                                  AND o.id <> fm.id AND upper(o.valid) = v.occurred_on)
                    FROM vote v, faction_membership fm, faction f
                    WHERE b.vote_id = v.id AND {scope} AND fm.person_id = b.person_id AND fm.valid @> v.occurred_on
                      AND f.id = fm.faction_id AND f.term_number = v.term_number""",
                {"ids": vote_ids},
            ).rowcount
            # 2. vote on the last day of a membership with no successor: [start, finish) excludes it; take it, flag ambiguous
            n2 = self.conn.execute(
                f"""UPDATE ballot b SET faction_id = fm.faction_id, faction_method = 'temporal_join', faction_ambiguous = true
                    FROM vote v, faction_membership fm, faction f
                    WHERE b.vote_id = v.id AND {scope} AND b.faction_id IS NULL AND fm.person_id = b.person_id
                      AND upper(fm.valid) = v.occurred_on AND f.id = fm.faction_id AND f.term_number = v.term_number""",
                {"ids": vote_ids},
            ).rowcount
            self.conn.execute(
                """UPDATE ballot b SET mandate_id = md.id FROM vote v, mandate md
                   WHERE b.vote_id = v.id AND v.knesset_vote_id = ANY(%s) AND md.person_id = b.person_id
                     AND md.term_number = v.term_number AND md.valid @> v.occurred_on""",
                (vote_ids,),
            )
            unresolved = self.conn.execute(
                """SELECT b.id, v.knesset_vote_id, p.knesset_person_id, v.occurred_on FROM ballot b
                   JOIN vote v ON v.id = b.vote_id JOIN person p ON p.id = b.person_id
                   WHERE v.knesset_vote_id = ANY(%s) AND b.faction_id IS NULL""",
                (vote_ids,),
            ).fetchall()
            for ballot_id, vote, person, on in unresolved:
                self.issue("no_faction_on_vote_date", "warning", {"vote": vote, "person": person, "date": on}, table="ballot", entity_id=ballot_id)
            self.counts.update(resolved=n1, resolved_last_day=n2, unresolved=len(unresolved))
