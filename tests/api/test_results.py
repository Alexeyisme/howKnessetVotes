"""One decision across vote summaries, bill timelines and the passed-only filter."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from hkv.api.app import create_app


@pytest.fixture(scope="module")
def client(new_database):
    url = new_database()
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO knesset_term (number, started_on) VALUES (25, '2022-11-15')")
        conn.execute("""INSERT INTO person (knesset_person_id, first_name_he, last_name_he)
                        SELECT n, 'חבר', n::text FROM generate_series(1, 120) n""")
        conn.execute("""INSERT INTO bill_status (knesset_status_id, label_he)
                        VALUES (118, 'התקבלה בקריאה שלישית'), (177, 'נעצרה')""")

        def vote(vid, bill, raw, official=None, *, excluded=0, stage="third", motion="adopt_bill",
                 status="valid", bill_status=None, title="הצבעה", method="electronic"):
            pk = conn.execute(
                """INSERT INTO vote (knesset_vote_id, term_number, occurred_on, title_he, stage, motion_type, status, method, present_in)
                   VALUES (%s, 25, '2026-07-28', %s, %s, %s, %s, %s, '{knesset_odata_v4}') RETURNING id""",
                (vid, title, stage, motion, status, method)).fetchone()[0]
            if bill:
                conn.execute("""INSERT INTO bill (knesset_bill_id, term_number, title_he, status_id)
                                VALUES (%s, 25, 'הצעת חוק', %s) ON CONFLICT DO NOTHING""", (bill, bill_status))
                conn.execute("""INSERT INTO vote_subject (vote_id, bill_id, link_method)
                                SELECT %s, id, 'item_id' FROM bill WHERE knesset_bill_id = %s""", (pk, bill))
            conn.execute(
                """INSERT INTO ballot (vote_id, person_id, choice, participation, source_result_code, counted_in_official_total)
                   SELECT %s, id, CASE WHEN knesset_person_id <= %s THEN 'for' ELSE 'against' END, 'cast',
                          CASE WHEN knesset_person_id <= %s THEN 7 ELSE 8 END, CASE WHEN knesset_person_id <= %s THEN false END
                   FROM person WHERE knesset_person_id <= %s""", (pk, raw[0], raw[0], excluded, sum(raw)))
            if official:
                conn.execute(
                    """INSERT INTO vote_result_official (vote_id, for_count, against_count, abstain_count, is_accepted, source)
                       VALUES (%s, %s, %s, 0, %s, 'knesset_votes_legacy')""", (pk, *official))

        # Model the for/against counts and decisions from the review on synthetic ballots.
        vote(29068, 2016568, (33, 16), (33, 16, False), stage="first")
        vote(23582, 562497, (40, 44), (32, 0, True), stage="preliminary")
        vote(29345, None, (63, 54), (62, 54, True), excluded=1)
        vote(31479, 2016679, (37, 44), (37, 44, False), bill_status=177)
        vote(21329, 483813, (27, 0), (27, 0, True), bill_status=177)
        vote(44232, 2223990, (0, 0), bill_status=118, method="show_of_hands")
        vote(1, 101, (4, 1), (4, 1, False), bill_status=118)
        vote(2, 102, (0, 0))
        vote(3, 103, (4, 1), status="cancelled")
        vote(4, 104, (4, 1), motion="adopt_section")
        vote(5, 105, (1, 4), (3, 2, None))
        vote(6, 106, (4, 1))
        vote(7, 106, (2, 2))  # repeat the vote, this time it fails
        vote(8, 107, (4, 1))
        vote(9, 107, (1, 4), status="superseded")
        vote(10, None, (60, 2), stage="not_applicable", motion="no_confidence")
        vote(11, None, (61, 2), stage="not_applicable", motion="no_confidence")
        vote(12, None, (0, 0), (3, 2, True))
        vote(15, 108, (46, 62), bill_status=118)
        conn.execute("UPDATE bill SET published_on = '2026-08-02' WHERE knesset_bill_id IN (101, 108)")
        for vid in [13, 14]:
            vote(vid, None, (4, 0), (4, 0, True), stage="not_applicable", motion="other", title="בחירת יושב-ראש הכנסת")
    with TestClient(create_app(url)) as c:
        yield c


def test_official_results_preserve_raw_counts_and_exclusions(client):
    votes = {v["id"]: v for v in client.get("/api/v1/votes").json()["data"]}
    for vid in (29068, 23582, 29345):
        detail = client.get(f"/api/v1/votes/{vid}").json()["data"]
        for key in ("is_accepted", "official_totals", "roll_call", "totals_match", "excluded_from_official_total"):
            assert votes[vid][key] == detail[key]
    timeline = client.get("/api/v1/bills/2016568").json()["data"]["timeline"]
    assert timeline[0]["is_accepted"] is votes[29068]["is_accepted"] is False
    assert votes[29068]["totals_match"] is True
    assert votes[23582]["is_accepted"] is True and votes[23582]["totals_match"] is False
    assert [votes[23582]["official_totals"][k] for k in ("for", "against")] == [32, 0]
    assert [votes[23582]["roll_call"][k] for k in ("for", "against")] == [40, 44]
    assert votes[29345]["official_totals"]["for"] == 62 and votes[29345]["roll_call"]["for"] == 63
    assert votes[29345]["totals_match"] is True and votes[29345]["excluded_from_official_total"] == 1
    assert votes[12]["is_accepted"] is True and votes[12]["totals_match"] is None


def test_derived_and_inapplicable_results(client):
    votes = {v["id"]: v for v in client.get("/api/v1/votes").json()["data"]}
    assert votes[5]["official_totals"]["is_accepted"] is None and votes[5]["is_accepted"] is True
    assert votes[7]["is_accepted"] is False
    assert votes[10]["is_accepted"] is False and votes[11]["is_accepted"] is True
    assert all(votes[vid]["is_accepted"] is None for vid in (2, 3, 9, 13, 14, 44232))
    assert votes[13]["official_totals"]["is_accepted"] is True


def test_third_reading_distinct_from_passage(client):
    def bills(**params):
        return {b["id"]: b for b in client.get("/api/v1/bills", params=params).json()["data"]}

    assert not bills(q="2016679", passed=1)
    rejected = bills(q="2016679")[2016679]
    assert rejected["reached_third_reading"] and not rejected["passed_third_reading"]
    assert rejected["passage_source"] is None
    assert set(bills(third_reading=False)) == {2016568, 562497}
    assert set(bills(third_reading=True, passed=False)) == {2016679, 101, 102, 103, 104, 106}
    passed = bills(passed=True)
    assert {i: b["passage_source"] for i, b in passed.items()} == {
        483813: "official", 2223990: "bill_status", 105: "derived", 107: "derived", 108: "bill_status"}
    assert all(b["passed_third_reading"] and b["reached_third_reading"] for b in passed.values())
    assert passed[483813]["status_he"] == "נעצרה"
    assert client.get("/api/v1/bills/2223990").json()["data"]["passage_source"] == "bill_status"
    assert client.get("/api/v1/search?q=2016679").json()["data"]["bills"][0]["passed_third_reading"] is False


def test_publication_and_status_confirm_passage_without_changing_the_vote(client):
    bill = client.get("/api/v1/bills/108").json()["data"]
    assert bill["passage_source"] == "bill_status" and bill["passed_third_reading"]
    vote = bill["timeline"][0]
    assert bill["third_reading_accepted"] is vote["is_accepted"] is False
    assert vote["bills"][0]["published_on"] == "2026-08-02"
    # An explicit official rejection is still decisive, even with contradictory bill metadata.
    assert client.get("/api/v1/bills/101").json()["data"]["passed_third_reading"] is False


def test_passed_filter_before_cursor_and_limit(client):
    page = client.get("/api/v1/bills?passed=true&limit=2").json()
    assert page["meta"]["filters"]["passed"] is True
    more = client.get("/api/v1/bills", params={"passed": True, "limit": 2, "cursor": page["next_cursor"]}).json()
    assert [b["id"] for b in page["data"] + more["data"]] == [2223990, 483813, 108, 107]
    last = client.get("/api/v1/bills", params={"passed": True, "limit": 2, "cursor": more["next_cursor"]}).json()
    assert [b["id"] for b in last["data"]] == [105]
    assert last["next_cursor"] is None
