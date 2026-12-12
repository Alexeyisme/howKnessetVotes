"""The day a vote was held, where the Knesset dates it by its sitting instead (migration 0024).

Two patterns, both checked against the Knesset's own vote pages on 2026-12-12 (sitting 13 of the 26th Knesset opened
on 7 Dec and voted on 9 Dec):

- ballot_times: an electronic vote stamped with the exact moment its sitting opened, while most MKs' ballots carry
  the real time (46789: stamped 7 Dec 09:00, ballots 9 Dec 10:31). The shown time is the median of those ballots.
- sitting_order: a final (third) reading dated before a second-reading vote on the same bill in the same sitting.
  A third reading follows the second, so it was held on the day of the bill's last second-reading vote; roll-call
  ballots carry no time, so the time is unknown (46856/46857; the 2025 budget, 43638, dated 24 Mar 2025).

The source's values stay in source_occurred_at/on. Each correction is a data_issue, resolved once it no longer applies
(the source fixed the date). Nothing else is inferred: a vote that fits neither pattern keeps the published date.
"""

from __future__ import annotations

from typing import Callable
from uuid import UUID

import psycopg

ISSUES = {"ballot_times": "vote_time_placeholder", "sitting_order": "vote_date_sitting"}

# Votes of the sittings in scope with the date they should show. Ballots count as "later" when more than 10 minutes
# after the stamp, so a genuine vote at the opening minute with one late correction is left alone.
DERIVED = """
WITH scope AS (
    SELECT DISTINCT session_id FROM vote WHERE session_id IS NOT NULL AND (%(all)s OR knesset_vote_id = ANY(%(ids)s))
), v AS (
    SELECT v.id, v.knesset_vote_id, v.session_id, v.knesset_item_id, v.method, coalesce(k.stage, v.stage) AS stage,
           coalesce(v.source_occurred_at, v.occurred_at) AS src_at, coalesce(v.source_occurred_on, v.occurred_on) AS src_on,
           v.occurred_at, v.occurred_on, v.occurred_basis, ps.started_at
    FROM vote v JOIN scope USING (session_id) JOIN plenum_session ps ON ps.id = v.session_id
    LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
), by_ballots AS (
    SELECT v.id, date_trunc('minute', percentile_disc(0.5) WITHIN GROUP (ORDER BY b.voted_at)
                                      FILTER (WHERE b.voted_at > v.src_at + interval '10 minutes')) AS at
    FROM v JOIN ballot b ON b.vote_id = v.id
    WHERE v.method = 'electronic' AND v.src_at = v.started_at
    GROUP BY v.id
    HAVING 2 * count(*) FILTER (WHERE b.voted_at > v.src_at + interval '10 minutes') > count(*)
), step1 AS (
    SELECT v.*, coalesce(x.at, v.src_at) AS at1,
           coalesce((x.at AT TIME ZONE 'Asia/Jerusalem')::date, v.src_on) AS on1,
           CASE WHEN x.id IS NOT NULL THEN 'ballot_times' END AS basis1
    FROM v LEFT JOIN by_ballots x USING (id)
), step2 AS (
    SELECT s.*, (SELECT max(w.on1) FROM step1 w WHERE w.session_id = s.session_id AND w.knesset_item_id = s.knesset_item_id
                                                  AND w.stage = 'second') AS last_second
    FROM step1 s
)
SELECT id, knesset_vote_id, src_at, src_on, occurred_at, occurred_on, occurred_basis,
       CASE WHEN late THEN NULL ELSE at1 END AS new_at,
       CASE WHEN late THEN last_second ELSE on1 END AS new_on,
       CASE WHEN late THEN 'sitting_order' ELSE basis1 END AS new_basis
FROM (SELECT *, stage = 'third' AND last_second > on1 AS late FROM step2) x
"""

Issue = Callable[..., None]  # Loader.issue


def derive(conn: psycopg.Connection, issue: Issue, vote_ids: list[int] | None = None) -> list[int]:
    """Set the shown date of every vote in the sittings of vote_ids (all sittings when None).
    Returns the Knesset ids of votes whose shown date changed, so their factions can be resolved again."""
    rows = conn.execute(DERIVED, {"all": vote_ids is None, "ids": vote_ids or []}).fetchall()
    open_issues = set(conn.execute("SELECT issue_type, entity_id FROM data_issue WHERE status = 'open' AND issue_type = ANY(%s)",
                                   (list(ISSUES.values()),)).fetchall())
    changed: list[int] = []
    for (pk, kid, src_at, src_on, at, on, basis, new_at, new_on, new_basis) in rows:
        if (at, on, basis) != (new_at, new_on, new_basis):
            conn.execute("UPDATE vote SET occurred_at = %s, occurred_on = %s, occurred_basis = %s WHERE id = %s",
                         (new_at, new_on, new_basis, pk))
            if on != new_on:
                changed.append(kid)
        for kind, issue_type in ISSUES.items():
            if new_basis == kind:
                issue(issue_type, "info", {"vote": kid, "source_at": src_at, "source_on": src_on, "shown_at": new_at,
                                           "shown_on": new_on}, table="vote", entity_id=pk)
            elif (issue_type, pk) in open_issues:
                _resolve(conn, issue_type, pk)
    return changed


def _resolve(conn: psycopg.Connection, issue_type: str, vote: UUID) -> None:
    conn.execute("""UPDATE data_issue SET status = 'resolved', resolved_at = now()
                    WHERE status = 'open' AND issue_type = %s AND entity_id = %s""", (issue_type, vote))
