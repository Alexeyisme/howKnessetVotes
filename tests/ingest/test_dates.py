"""The day a vote was held where the source dates it by its sitting (hkv.ingest.dates).

Built on the recorded slice: 46700 (second reading, electronic, ballots 2026-07-28 14:43:03-05) and 46699 (third
reading of the same bill, ballots 14:43:36-37), sitting 2245272. Each test moves the sitting's opening to the day
before, as in sitting 13 of the 26th Knesset (opened 7 Dec 2026, voted 9 Dec).
"""

from __future__ import annotations

import copy
import datetime as dt
from zoneinfo import ZoneInfo

import psycopg

from tests.ingest.test_loader import SLICE, ingest, one

IL = ZoneInfo("Asia/Jerusalem")
SITTING = 2245272
OPENED = "2026-07-27T12:00:00+03:00"


def slice_with(**votes: dict) -> dict:
    """The slice with the sitting opened the day before and the given vote rows changed (vote id -> fields)."""
    data = copy.deepcopy(SLICE)
    next(s for s in data["KNS_PlenumSession"] if s["Id"] == SITTING)["StartDate"] = OPENED
    for row in data["KNS_PlenumVote"]:
        row.update(votes.get(f"v{row['Id']}", {}))
    return data


def shown(url: str, vote: int) -> tuple:
    return one(url, "SELECT occurred_at, occurred_on, occurred_basis, source_occurred_at, source_occurred_on FROM vote WHERE knesset_vote_id = %s", vote)


def open_issues(url: str) -> list[tuple]:
    with psycopg.connect(url) as conn:
        return conn.execute("""SELECT d.issue_type, v.knesset_vote_id FROM data_issue d JOIN vote v ON v.id = d.entity_id
                               WHERE d.status = 'open' AND d.issue_type LIKE 'vote_%%' ORDER BY 1, 2""").fetchall()


def test_vote_stamped_at_sitting_opening_takes_ballot_time(new_database):
    url = new_database()
    ingest(url, slice_with(v46700={"VoteDateTime": OPENED}))
    at, on, basis, src_at, src_on = shown(url, 46700)
    assert (at.astimezone(IL).replace(tzinfo=None), on, basis) == (dt.datetime(2026, 7, 28, 14, 43), dt.date(2026, 7, 28), "ballot_times")
    assert (src_at, src_on) == (dt.datetime.fromisoformat(OPENED), dt.date(2026, 7, 27))
    assert open_issues(url) == [("vote_time_placeholder", 46700)]
    assert shown(url, 46699)[2] is None  # its own date, published correctly


def test_final_reading_dated_before_its_second_reading(new_database):
    url = new_database()
    ingest(url, slice_with(v46699={"VoteDateTime": "2026-07-27T00:00:00+03:00", "VoteMethodID": 2}))
    at, on, basis, _, src_on = shown(url, 46699)
    assert (at, on, basis, src_on) == (None, dt.date(2026, 7, 28), "sitting_order", dt.date(2026, 7, 27))
    assert open_issues(url) == [("vote_date_sitting", 46699)]
    # factions are resolved on the day the vote was held
    assert one(url, "SELECT count(*) FILTER (WHERE faction_id IS NULL) FROM ballot b JOIN vote v ON v.id = b.vote_id WHERE v.knesset_vote_id = 46699") == (0,)


def test_reimport_keeps_shown_date_without_revisions(new_database):
    url = new_database()
    data = slice_with(v46700={"VoteDateTime": OPENED}, v46699={"VoteDateTime": "2026-07-27T00:00:00+03:00"})
    ingest(url, data)
    before = shown(url, 46700), shown(url, 46699)
    ingest(url, data)
    assert (shown(url, 46700), shown(url, 46699)) == before
    assert one(url, "SELECT count(*) FROM row_revision WHERE table_name = 'vote'") == (0,)
    assert len(open_issues(url)) == 2


def test_source_fix_restores_published_date_and_resolves_issue(new_database):
    url = new_database()
    ingest(url, slice_with(v46700={"VoteDateTime": OPENED}))
    ingest(url, SLICE)  # the Knesset corrected the date
    at, on, basis, src_at, _ = shown(url, 46700)
    assert (on, basis, at == src_at) == (dt.date(2026, 7, 28), None, True)
    assert open_issues(url) == []
    # the source's own change of date is a revision, as before
    assert one(url, """SELECT r.old_row->>'source_occurred_on' FROM row_revision r JOIN vote v ON v.id = r.row_id
                       WHERE v.knesset_vote_id = 46700""") == ("2026-07-27",)


def test_vote_held_at_the_opening_minute_is_left_alone(new_database):
    """Ballots within minutes of the stamp: a real vote at the opening, not a placeholder."""
    url = new_database()
    data = copy.deepcopy(SLICE)
    next(s for s in data["KNS_PlenumSession"] if s["Id"] == SITTING)["StartDate"] = "2026-07-28T14:43:00+03:00"
    ingest(url, data)
    assert shown(url, 46700)[2] is None and open_issues(url) == []
