"""The vote that installs a government, and titles corrected by hand (hkv.ingest.kinds).

Built on the recorded slice: 37689 (2022-12-13, a roll call on a bill) is dressed as the vote on a government, as the
source publishes it: title "כינון הממשלה", question "to accept the Prime Minister's statement" (ForOptionID 26).
"""

from __future__ import annotations

import copy
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from hkv.api.app import create_app
from hkv.ingest import kinds
from tests.ingest.test_loader import SLICE, ingest, one

STATEMENT = {"ForOptionID": 26, "ForOptionDesc": "לקבל את הודעת ראש הממשלה"}


def slice_with(**votes: dict) -> dict:
    data = copy.deepcopy(SLICE)
    for row in data["KNS_PlenumVote"]:
        row.update(votes.get(f"v{row['Id']}", {}))
    return data


def motions(url: str) -> dict[int, str | None]:
    with psycopg.connect(url) as conn:
        return dict(conn.execute("SELECT knesset_vote_id, derived_motion FROM vote ORDER BY 1").fetchall())


def title(url: str, vote: int) -> tuple:
    return one(url, "SELECT title_he, source_title_he, title_basis FROM vote WHERE knesset_vote_id = %s", vote)


def open_issues(url: str) -> list[tuple]:
    with psycopg.connect(url) as conn:
        return conn.execute("""SELECT d.issue_type, v.knesset_vote_id FROM data_issue d JOIN vote v ON v.id = d.entity_id
                               WHERE d.status = 'open' AND d.issue_type = %s ORDER BY 2""", (kinds.TITLE_ISSUE,)).fetchall()


@pytest.fixture
def titles(tmp_path, monkeypatch):
    """A curated titles file of the test's own, in place of the real one."""
    path = tmp_path / "vote_titles.toml"
    monkeypatch.setattr(kinds, "TITLES", path)

    def write(*entries: dict) -> Path:
        path.write_text("".join(
            f'[[vote]]\nid = {e["id"]}\nsource_title_he = "{e["source"]}"\ntitle_he = "{e["title"]}"\nevidence = "{e.get("evidence", "test")}"\n\n'
            for e in entries), encoding="utf-8")
        return path
    return write


def test_vote_on_a_government_is_confidence(new_database):
    url = new_database()
    ingest(url, slice_with(v37689={"VoteTitle": "כינון הממשלה", **STATEMENT},
                           v46700={"VoteTitle": "הודעת הממשלה על צירוף שר נוסף לממשלה", **STATEMENT}))
    assert motions(url) == {37689: "confidence", 46699: None, 46700: None}  # another statement of the government is not


def test_government_debate_with_another_question_is_not_confidence(new_database):
    """2022: "כינון הממשלה - דיון" was the Speaker's election, asked "to approve the proposal" (ForOptionID 38)."""
    url = new_database()
    ingest(url, slice_with(v37689={"VoteTitle": "כינון הממשלה - דיון", "ForOptionID": 38, "ForOptionDesc": "לאשר את ההצעה"}))
    assert motions(url)[37689] is None


def test_curated_title_is_shown_and_kept_on_reimport(new_database, titles):
    url = new_database()
    source = SLICE_TITLE
    titles({"id": 37689, "source": source, "title": "הצבעה על כינון הממשלה"})
    data = slice_with(v37689=STATEMENT)
    ingest(url, data)
    assert title(url, 37689) == ("הצבעה על כינון הממשלה", source, "curated")
    assert motions(url)[37689] == "confidence"   # the corrected title tells what the vote decided
    assert open_issues(url) == [(kinds.TITLE_ISSUE, 37689)]
    ingest(url, data)
    assert title(url, 37689) == ("הצבעה על כינון הממשלה", source, "curated")
    assert one(url, "SELECT count(*) FROM row_revision WHERE table_name = 'vote'") == (0,)
    assert len(open_issues(url)) == 1


def test_source_fix_restores_its_title_and_resolves_issue(new_database, titles):
    url = new_database()
    titles({"id": 37689, "source": SLICE_TITLE, "title": "הצבעה על כינון הממשלה"})
    ingest(url, slice_with(v37689=STATEMENT))
    ingest(url, slice_with(v37689={"VoteTitle": "כינון הממשלה", **STATEMENT}))  # the Knesset corrected the title
    assert title(url, 37689) == ("כינון הממשלה", "כינון הממשלה", None)
    assert motions(url)[37689] == "confidence" and open_issues(url) == []
    # the source's own change of title is a revision, as before
    assert one(url, """SELECT r.old_row->>'source_title_he' FROM row_revision r JOIN vote v ON v.id = r.row_id
                       WHERE v.knesset_vote_id = 37689""") == (SLICE_TITLE,)


def test_correction_dropped_from_the_file_is_undone(new_database, titles):
    url = new_database()
    titles({"id": 37689, "source": SLICE_TITLE, "title": "הצבעה על כינון הממשלה"})
    ingest(url, SLICE)
    titles()
    with psycopg.connect(url) as conn:
        assert kinds.derive(conn, lambda *a, **k: None) == {"titles": 1, "motions": 0}
    assert title(url, 37689) == (SLICE_TITLE, SLICE_TITLE, None) and open_issues(url) == []


def test_correction_needs_evidence(titles):
    titles({"id": 1, "source": "a", "title": "b", "evidence": " "})
    with pytest.raises(ValueError, match="evidence"):
        kinds.curated_titles()


def test_curated_titles_file_is_valid():
    entries = kinds.curated_titles(Path(kinds.__file__).with_name("vote_titles.toml"))
    assert {e["id"] for e in entries} == {37888, 37889}


def test_api_confidence_vote(new_database):
    url = new_database()
    ingest(url, slice_with(v37689={"VoteTitle": "כינון הממשלה", **STATEMENT}))
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO government (number, valid) VALUES (37, '[2022-12-13,)')")
    with TestClient(create_app(url)) as client:
        ids = lambda **p: [v["id"] for v in client.get("/api/v1/votes", params=p).json()["data"]]  # noqa: E731
        assert ids(motion_type="confidence") == [37689]
        assert ids(motion_type=["adopt_bill", "no_confidence", "confidence"]) == [46699, 37689]
        v = client.get("/api/v1/votes/37689").json()["data"]
        assert (v["motion_type"], v["stage"], v["title_basis"], v["source_title_he"]) == ("confidence", "not_applicable", None, None)
        assert client.get("/api/v1/governments").json()["data"][0]["confidence_vote"] == 37689


SLICE_TITLE = next(r["VoteTitle"] for r in SLICE["KNS_PlenumVote"] if r["Id"] == 37689).strip()
