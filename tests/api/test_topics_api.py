"""Topics and search over the recorded slice. Bills in it:
2196976 'חוק-יסוד: הממשלה (תיקון - כשירותם של שרים)' -> governance;
2229019 'נוכחות עורך דין בחקירת קטינים ואנשים עם מוגבלות' -> family + welfare (third reading = vote 46699)."""

from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from hkv.api.app import create_app
from hkv.topics import sync
from tests.ingest.test_loader import SLICE, ingest


@pytest.fixture(scope="module")
def client(new_database):
    url = new_database()
    ingest(url, SLICE)
    with psycopg.connect(url, autocommit=True) as conn:
        sync(conn)
    with TestClient(create_app(url)) as c:
        yield c


def search(client, q):
    return client.get("/api/v1/search", params={"q": q}).json()["data"]


def test_bill_topics_are_marked_automatic(client):
    b = client.get("/api/v1/bills/2229019").json()["data"]
    assert {t["slug"] for t in b["topics"]} >= {"family", "welfare"}
    assert all(t["origin"] == "rule" and t["review_state"] == "unreviewed" and t["evidence"] for t in b["topics"])


def test_topic_detail(client):
    t = client.get("/api/v1/topics/family").json()
    assert [b["id"] for b in t["data"]["recent_bills"]] == [2229019] and "factions" not in t["data"]
    assert "official classification" in t["meta"]["note"] and "been reviewed" in t["meta"]["note"]
    assert t["data"]["label_en"] == "Family, children and equality" and t["data"]["label"] == t["data"]["label_he"] and t["data"]["aliases_en"]
    en = client.get("/api/v1/topics", params={"lang": "en"}).json()["data"]
    assert all(x["label"] == x["label_en"] for x in en)


def test_votes_and_bills_filter_by_topic(client):
    votes = client.get("/api/v1/votes", params={"topic": "governance"}).json()["data"]
    assert [v["id"] for v in votes] == [37689] and "governance" in votes[0]["bills"][0]["topics"]  # topics on bill refs too
    assert [b["id"] for b in client.get("/api/v1/bills", params={"topic": "welfare"}).json()["data"]] == [2229019]


def test_search_russian_topics_and_factions(client):
    assert [t["slug"] for t in search(client, "выборы")["topics"]] == ["governance"]
    assert "Ликуд" in {f["short_ru"] for f in search(client, "ликуд")["factions"]}
    assert search(client, "выборы")["script"] == "cyrillic"


def test_search_hebrew_normalised_and_numbers(client):
    assert [b["id"] for b in search(client, "קטינים")["bills"]] == [2229019]
    assert [b["id"] for b in search(client, "חוק־יסוד")["bills"]] == [2196976]  # maqaf in the query
    assert [b["id"] for b in search(client, "2229019")["bills"]] == [2229019]
    assert search(client, "בן גביר")["members"][0]["id"] == 30811


def test_topic_counts_and_recent_bills_follow_term(client):
    for term, expected in [(24, 0), (25, 1)]:
        topics = client.get("/api/v1/topics", params={"term": term}).json()["data"]
        topic = client.get("/api/v1/topics/family", params={"term": term}).json()["data"]
        assert next(t["bills"] for t in topics if t["slug"] == "family") == topic["bills"] == expected
        assert len(topic["recent_bills"]) == expected
        assert all(b["term"] == term for b in topic["recent_bills"])


def test_search_scopes_numbers_titles_and_names(client):
    for q, key in [("37689", "votes"), ("2229019", "bills"), ("כשירותם", "bills"), ("ликуд", "factions")]:
        hits = client.get("/api/v1/search", params={"q": q, "term": 25}).json()["data"][key]
        assert hits and all(r["term"] == 25 for r in hits)
        assert not client.get("/api/v1/search", params={"q": q, "term": 23}).json()["data"][key]
    assert not client.get("/api/v1/search?q=אוחנה&term=23").json()["data"]["members"]
