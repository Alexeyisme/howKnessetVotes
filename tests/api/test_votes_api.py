"""API over the recorded slice (see tests/ingest/test_loader.py)."""

from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from hkv.api.app import create_app
from hkv.api.common import mentioned_bills
from tests.ingest.test_loader import BEN_GVIR, SLICE, ingest


@pytest.fixture(scope="module")
def url(new_database):
    url = new_database()
    ingest(url, SLICE)
    return url


@pytest.fixture(scope="module")
def client(url):
    with TestClient(create_app(url)) as c:
        yield c


def test_list_is_newest_first_with_cursor(client):
    page1 = client.get("/api/v1/votes", params={"limit": 2}).json()
    assert [v["id"] for v in page1["data"]] == [46700, 46699]
    assert page1["meta"]["date_basis"] == "vote_date"
    page2 = client.get("/api/v1/votes", params={"limit": 2, "cursor": page1["next_cursor"]}).json()
    assert [v["id"] for v in page2["data"]] == [37689] and page2["next_cursor"] is None


def test_filters(client):
    ids = lambda **p: [v["id"] for v in client.get("/api/v1/votes", params=p).json()["data"]]  # noqa: E731
    assert ids(stage="third") == [46699]
    assert ids(stage=["second", "third"]) == [46700, 46699]
    assert ids(date_from="2022-12-13", date_to="2022-12-13") == [37689]
    assert ids(bill=2229019) == [46700, 46699]
    assert ids(person=BEN_GVIR) == [37689]
    assert client.get("/api/v1/votes", params={"stage": "fourth"}).status_code == 422
    assert client.get("/api/v1/votes", params={"cursor": "garbage"}).status_code == 400


def test_vote_detail_counts_and_factions(client):
    v = client.get("/api/v1/votes/37689").json()["data"]
    rc = v["roll_call"]
    assert rc["total_records"] == 114 and rc["for"] + rc["against"] + rc["abstain"] + rc["present_not_voting"] + rc["other"] == 114
    assert sum(f["counts"]["total_records"] for f in v["by_faction"]) == 114 and v["unresolved_faction_records"] == 0
    assert v["official_totals"] is None and v["totals_match"] is None  # no official totals after 2021
    assert v["occurred_at"] is None and v["occurred_on"] == "2022-12-13"
    assert v["source_url"].endswith("voteId=37689")
    assert all(f["majority"] in {"for", "against", "abstain", "mixed", "none"} for f in v["by_faction"])


def test_ballots(client):
    rows = client.get("/api/v1/votes/46699/ballots").json()["data"]
    assert len(rows) == 5 and all(r["faction_id"] for r in rows)
    assert client.get("/api/v1/votes/1/ballots").status_code == 404


def test_bills_named_in_a_title(client, url):
    """A vote not on a bill whose title quotes a voted bill's name (a committee set up to discuss it, a decision to
    split it): the bill is found by its name without "הצעת" and the year. A title that names no bill finds none, and
    a vote on a bill lists its bills, not mentions."""
    bill = client.get("/api/v1/bills/2229019").json()["data"]
    quoted = bill["title_he"].split(", התש")[0].removeprefix("הצעת ")   # the source names a passed bill "חוק …"
    assert quoted.startswith("חוק") and len(quoted) > 25
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as conn:
        found = mentioned_bills(conn, f"הצעת הוועדה המסדרת בעניין הקמת הוועדה המיוחדת לדיון בהצעת {quoted} (תיקון – ביטול החוק), התשפ\"ז-2026")
        assert [b.id for b in found] == [2229019]
        assert mentioned_bills(conn, "בחירת יושב ראש הכנסת ה-26") == []
        assert mentioned_bills(conn, quoted[5:25]) == []           # a part of the name is not the name
    assert client.get("/api/v1/votes/37689").json()["data"]["mentioned_bills"] == []
    assert client.get("/api/v1/votes/46699").json()["data"]["mentioned_bills"] == []


def test_term_and_total_before_paging(client):
    params = {"term": 25, "include_total": True, "limit": 1, "min_cast": 1}
    first = client.get("/api/v1/votes", params=params).json()
    assert first["total"] == 3 and first["meta"]["filters"]["term"] == 25
    second = client.get("/api/v1/votes", params={**params, "cursor": first["next_cursor"]}).json()
    assert second["total"] == 3 and first["data"] != second["data"]
    empty = client.get("/api/v1/votes?term=24&include_total=true").json()
    assert empty["total"] == 0 and not empty["data"]


def test_roster_excludes_every_record_and_uses_vote_date(new_database):
    url = new_database()
    ingest(url, SLICE)
    with TestClient(create_app(url)) as api:
        def detail():
            return api.get("/api/v1/votes/37689").json()["data"]

        original = detail()
        voters = api.get("/api/v1/votes/37689/ballots").json()["data"]
        likud = [b["person_id"] for b in voters if b["faction_id"] == 1096]
        assert len(likud) == 32
        assert next(f["seats"] for f in original["by_faction"] if f["faction_id"] == 1096) == 32
        with psycopg.connect(url) as conn:
            for person, choice, participation in [(likud[0], None, "present_not_voting"), (likud[1], "abstain", "cast")]:
                conn.execute("""UPDATE ballot SET choice=%s, participation=%s FROM vote v, person p
                                WHERE vote_id=v.id AND v.knesset_vote_id=37689 AND person_id=p.id AND p.knesset_person_id=%s""",
                             (choice, participation, person))
            conn.execute("""DELETE FROM ballot USING vote v, person p WHERE vote_id=v.id AND v.knesset_vote_id=37689
                            AND person_id=p.id AND p.knesset_person_id=%s""", (likud[2],))
        changed = detail()
        missing = {m["person_id"] for m in changed["members_without_records"]}
        assert missing == {m["person_id"] for m in original["members_without_records"]} | {likud[2]}
        assert not missing.intersection(likud[:2])
        faction = next(f for f in changed["by_faction"] if f["faction_id"] == 1096)
        assert faction["seats"] == 32 and faction["counts"]["total_records"] == 31
        with psycopg.connect(url) as conn:
            conn.execute("""DELETE FROM ballot USING vote v, faction f WHERE vote_id=v.id AND v.knesset_vote_id=37689
                            AND faction_id=f.id AND f.knesset_faction_id=1096""")
        assert any(f["faction_id"] == 1096 and f["members"] == 32 for f in detail()["factions_without_records"])
        with psycopg.connect(url) as conn:
            conn.execute("DELETE FROM ballot USING vote v WHERE vote_id=v.id AND v.knesset_vote_id=37689")
        empty = detail()
        assert empty["members_without_records"] == empty["factions_without_records"] == []


def test_vote_title_translations_with_term_and_dates(new_database):
    url = new_database()
    ingest(url, SLICE)
    titles = {"en": "Government eligibility", "ru": "Полномочия министров", "ar": "صلاحيات الوزراء"}
    with psycopg.connect(url) as conn:
        for lang, title in titles.items():
            conn.execute("""INSERT INTO text_translation (source_sha256, language, text)
                            SELECT title_sha(title_he), %s, %s FROM vote WHERE knesset_vote_id=37689""", (lang, title))
    with TestClient(create_app(url)) as api:
        for q in [*titles.values(), "הממשלה"]:
            params = {"q": q, "term": 25, "date_to": "2022-12-13", "include_total": True}
            result = api.get("/api/v1/votes", params=params).json()
            assert result["total"] == 1 and result["data"][0]["id"] == 37689
            assert not api.get("/api/v1/votes", params={**params, "term": 24}).json()["data"]


def test_quiz_same_bloc_on_vote_date_and_ambiguous_records(new_database):
    url = new_database()
    ingest(url, SLICE)
    with TestClient(create_app(url)) as api, psycopg.connect(url, autocommit=True) as conn:
        path = "/api/v1/match-candidates"
        assert not api.get(path).json()["data"]
        # Give the large roll call the final-reading motion. The real final has only five records.
        conn.execute("""UPDATE vote SET for_option_id=NULL, stage='third', motion_type='adopt_bill'
                        WHERE knesset_vote_id=37689""")
        rows = api.get("/api/v1/votes/37689").json()["data"]["by_faction"]
        pair = sorted(next(f["faction_id"] for f in rows if f["majority"] == side) for side in ("for", "against"))
        conn.execute("INSERT INTO government(number, term_number, valid) VALUES (37, 25, '[2022-12-01,)')")
        conn.execute("""INSERT INTO faction_alignment(faction_id, government_number, valid, role, evidence)
                        SELECT id, 37, '[2022-12-13,2022-12-14)', 'opposition', 'test' FROM faction
                        WHERE knesset_faction_id = ANY(%s)""", (pair,))
        assert not api.get(path + "?term=24").json()["data"]
        [v] = api.get(path + "?term=25").json()["data"]
        assert v["id"] == 37689 and v["pairs"] == [pair] and not v["contested"]
        conn.execute("UPDATE faction_alignment SET valid='[2022-12-14,)'")
        assert not api.get(path).json()["data"]
        conn.execute("UPDATE faction_alignment SET valid='[2022-12-13,)'")
        conn.execute("""UPDATE ballot SET faction_ambiguous=true FROM faction f
                        WHERE faction_id=f.id AND f.knesset_faction_id=%s""", (pair[0],))
        assert not api.get(path).json()["data"]
        conn.execute("INSERT INTO vote_bloc SELECT id,62,0,0,0,52,0,true FROM vote")
        [v] = api.get(path).json()["data"]
        assert v["id"] == 37689 and v["pairs"] == [] and v["contested"]
