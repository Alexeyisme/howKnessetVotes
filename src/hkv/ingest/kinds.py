"""What a vote decides where the source's question says too little, and titles the source gives the wrong vote
(migration 0025).

- The vote that installs a government (Basic Law: The Government §13(d)) asks "to accept the government's statement"
  or "the Prime Minister's statement" (ForOptionID 25 and 26; the old Votes.svc: item "הודעת הממשלה"), the same
  question as for some 300 other statements since 2003. Its title tells it apart: "כינון הממשלה", "כינון ממשלת
  חילופים" (2013, 2015, 2020, 2021, 2026; checked against every source title with "כינון" on 2026-12-16).
  derived_motion = 'confidence' then takes precedence over the option's motion type.
- A title the source gives another vote is corrected by hand in vote_titles.toml, with evidence, while the source
  still has that title. The source's title stays in source_title_he and each correction is an open data_issue,
  resolved once the source changes the title.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Callable
from uuid import UUID

import psycopg

TITLES = Path(__file__).with_name("vote_titles.toml")
TITLE_ISSUE = "vote_title_curated"

# the shown title, so a corrected title counts; either question about a statement of the government
CONFIDENCE = """v.title_he ~ 'כינון (ה)?ממשל' AND (v.for_option_id IN (25, 26) OR v.legacy_item_he = 'הודעת הממשלה')"""

Issue = Callable[..., None]  # Loader.issue


def curated_titles(path: Path | None = None) -> list[dict]:
    path = path or TITLES
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("vote", []) if path.exists() else []
    for e in entries:
        missing = {"id", "source_title_he", "title_he", "evidence"} - e.keys()
        if missing or not str(e["evidence"]).strip():
            raise ValueError(f"{path.name}: vote {e.get('id')} needs {sorted(missing) or ['evidence']}")
    return entries


def derive(conn: psycopg.Connection, issue: Issue, vote_ids: list[int] | None = None) -> dict[str, int]:
    """Apply the curated titles, then set derived_motion, for vote_ids (every vote when None).
    Returns how many votes changed title and motion."""
    scope = {"all": vote_ids is None, "ids": vote_ids or []}
    in_scope = "(%(all)s OR v.knesset_vote_id = ANY(%(ids)s))"
    changed = {"titles": 0, "motions": 0}

    entries = {e["id"]: e for e in curated_titles()}
    rows = conn.execute(
        f"""SELECT v.id, v.knesset_vote_id, v.title_he, v.source_title_he, v.title_basis FROM vote v
            WHERE {in_scope} AND (v.title_basis IS NOT NULL OR v.knesset_vote_id = ANY(%(curated)s))""",
        scope | {"curated": list(entries)}).fetchall()
    for pk, kid, title, source, basis in rows:   # the loader's connection: tuple rows
        e = entries.get(kid)
        applies = e is not None and source == e["source_title_he"]
        new = (e["title_he"], "curated") if applies else (source, None)
        if (title, basis) != new:
            conn.execute("UPDATE vote SET title_he = %s, title_basis = %s WHERE id = %s", (*new, pk))
            changed["titles"] += 1
        if applies:
            issue(TITLE_ISSUE, "info", {"vote": kid, "source_title": source, "shown_title": e["title_he"], "evidence": e["evidence"]},
                  table="vote", entity_id=pk)
        else:
            _resolve(conn, pk)

    changed["motions"] = conn.execute(
        f"""UPDATE vote v SET derived_motion = x.motion
            FROM (SELECT v.id, CASE WHEN {CONFIDENCE} THEN 'confidence' END AS motion FROM vote v WHERE {in_scope}) x
            WHERE v.id = x.id AND v.derived_motion IS DISTINCT FROM x.motion""", scope).rowcount
    return changed


def _resolve(conn: psycopg.Connection, vote: UUID) -> None:
    conn.execute("""UPDATE data_issue SET status = 'resolved', resolved_at = now()
                    WHERE status = 'open' AND issue_type = %s AND entity_id = %s""", (TITLE_ISSUE, vote))
