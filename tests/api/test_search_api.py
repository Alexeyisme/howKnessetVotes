"""Search over titles (roadmap R8): votes found by their own title, words in any order, a level for "some of the
words", every result reachable, popular names of laws. The slice has two bills (2196976, 2229019) and three votes, all
on a bill; here vote 46700 becomes a no-confidence vote with no bill."""

from __future__ import annotations

import hashlib

import psycopg
import pytest
from fastapi.testclient import TestClient

from hkv.api.app import create_app
from hkv.names import PopularLaw, popular_laws
from tests.ingest.test_loader import SLICE, ingest

MOTION = "הצעה להביע אי אמון בממשלה בנושא: יוקר המחיה"
MOTION_RU = "Предложение выразить недоверие правительству по вопросу: дороговизна жизни"


@pytest.fixture(scope="module")
def client(new_database):
    url = new_database()
    ingest(url, SLICE)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DELETE FROM vote_subject WHERE vote_id = (SELECT id FROM vote WHERE knesset_vote_id = 46700)")
        conn.execute("UPDATE vote SET title_he = %s WHERE knesset_vote_id = 46700", (MOTION,))
        conn.execute("INSERT INTO text_translation (source_sha256, language, text) VALUES (%s, 'ru', %s)",
                     (hashlib.sha256(MOTION.encode()).hexdigest(), MOTION_RU))
    with TestClient(create_app(url)) as c:
        yield c


def found(client, q, **params):
    d = client.get("/api/v1/search", params={"q": q, **params}).json()["data"]
    return [b["id"] for b in d["bills"]], [v["id"] for v in d["votes"]], d["match"]


def test_votes_by_their_own_title(client):
    assert found(client, "אי אמון") == ([], [46700], "all")
    assert found(client, "недоверие", lang="ru") == ([], [46700], "all")
    # a vote on a bill the same words find is reached through the bill, not listed again
    assert found(client, "קטינים") == ([2229019], [], "all")
    d = client.get("/api/v1/search", params={"q": "недоверие", "lang": "ru"}).json()["data"]
    assert d["votes"][0]["title"] == MOTION_RU and d["votes_total"] == 1 and d["bills_total"] is None


def test_words_in_any_order_then_some_of_them(client):
    assert found(client, "יוקר אמון") == ([], [46700], "all")              # not next to each other in the title
    assert found(client, "קטינים פנסיה") == ([2229019], [], "some")          # no title has both
    assert found(client, "жизни недоверие", lang="ru") == ([], [46700], "all")
    assert found(client, "недоверие пенсии", lang="ru") == ([], [46700], "some")
    # words that say nothing alone ("law", a number) do not carry the fallback
    assert found(client, "חוק פנסיה 2031") == ([], [], None)
    assert found(client, "закон 2031", lang="ru") == ([], [], None)


def test_a_number_is_a_bill_or_a_vote(client):
    assert found(client, "46700") == ([], [46700], None)
    assert found(client, "2229019") == ([2229019], [], None)


def test_one_list_page_by_page(client):
    d = client.get("/api/v1/search", params={"q": "חוק", "section": "bills"}).json()["data"]
    assert sorted(b["id"] for b in d["bills"]) == [2196976, 2229019] and d["bills_total"] == 2
    assert d["votes"] == [] and d["members"] == [] and d["topics"] == []
    assert found(client, "חוק", section="bills", offset=2)[0] == []
    assert found(client, "אי אמון", section="votes") == ([], [46700], "all")
    assert found(client, "אי אמון", section="bills") == ([], [], "all")


def test_popular_name_of_a_law(client, monkeypatch):
    law = PopularLaw(names={"he": ["חוק החקירות הגדול"], "ru": ["закон о допросах"], "en": ["interrogations law"], "ar": ["قانون التحقيقات"]},
                     bills=[2229019], titles=[], evidence="a test")
    monkeypatch.setattr("hkv.api.topics.popular_laws", lambda: [law])

    def laws(q, lang="he"):
        return [(x["name"], [b["id"] for b in x["bills"]]) for x in client.get("/api/v1/search", params={"q": q, "lang": lang}).json()["data"]["laws"]]
    assert laws("חוק החקירות הגדול 2026") == [("חוק החקירות הגדול", [2229019])]
    assert laws("חקירות גדול") == [("חוק החקירות הגדול", [2229019])]        # prefix letters do not matter
    assert laws("закон о допросе", "ru") == [("закон о допросах", [2229019])]   # nor does the word form
    assert laws("interrogation", "en") == [("interrogations law", [2229019])]
    assert laws("חקירות") == [] and laws("закон", "ru") == []                  # every telling word of the name is needed
    by_title = PopularLaw(names=law.names, bills=[], titles=['חוק-יסוד: הממשלה'], evidence="a test")
    monkeypatch.setattr("hkv.api.topics.popular_laws", lambda: [by_title])
    assert laws("חוק החקירות הגדול") == [("חוק החקירות הגדול", [2196976])]


def test_word_forms_of_a_popular_name():
    law = PopularLaw(names={"he": ["חוק הלאום"], "ru": ["закон о призыве"], "en": ["nation-state law"], "ar": ["قانون القومية"]},
                     bills=[1], titles=[], evidence="-")
    assert law.matching("הלאום", "he") and law.matching("חוק לאום", "he")
    assert law.matching("הביטוח הלאומי", "he") is None                          # "הלאומי" is another word
    assert law.matching("призыв", "ru") and law.matching("Закон о призыве 2021", "ru") and law.matching("признание", "ru") is None
    assert law.matching("nation state", "en") and law.matching("national insurance", "en") is None
    assert law.matching("القومية", "ar") and law.matching("قومية", "ar")


def test_curated_popular_laws_are_complete():
    """Every entry has a name in each language, bills to show and a source for the name."""
    for law in popular_laws():
        assert all(law.names[lang] and all(n.strip() for n in law.names[lang]) for lang in ("he", "ru", "en", "ar")), law
        assert (law.bills or law.titles) and "http" in law.evidence, law
