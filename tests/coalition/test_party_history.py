"""The party timeline includes every curated list, even when a split left no roll calls."""

import psycopg
from fastapi.testclient import TestClient

from hkv.api.app import create_app
from hkv.names import sync_parties


def test_party_keeps_joint_and_successor_lists_without_ballots(new_database):
    url = new_database()
    with psycopg.connect(url) as conn:
        conn.execute("""INSERT INTO knesset_term (number, started_on, ended_on) VALUES
                        (19, '2013-02-05', '2015-03-31'), (20, '2015-03-31', '2019-04-30')""")
        conn.execute("""INSERT INTO faction (knesset_faction_id, term_number, name_he, valid) VALUES
                        (842, 19, 'הליכוד', '[2014-07-09,2015-03-31)'),
                        (804, 19, 'הליכוד ישראל ביתנו', '[2013-02-05,2014-07-09)')""")
        sync_parties(conn)

    with TestClient(create_app(url)) as client:
        party = client.get("/api/v1/parties/likud").json()["data"]
        assert party["terms"] == [19]
        assert [(f["id"], f["roll_call_records"]) for f in party["factions"]] == [(804, 0), (842, 0)]
        partner = client.get("/api/v1/parties/yisrael-beytenu").json()["data"]
        assert [f["id"] for f in partner["factions"]] == [804]
        for faction in party["factions"]:
            path = f"/api/v1/factions/{faction['id']}"
            assert client.get(path).status_code == 200
            assert client.get(path + "/votes").json()["data"] == []
