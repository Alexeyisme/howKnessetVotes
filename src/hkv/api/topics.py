"""Topics and search (architecture.md §9, §10).

Topic assignments are rule-based and unreviewed; responses say so. A vote inherits the topics of its bill; the votes
of a topic are listed by /api/v1/votes?topic=.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from hkv.api.common import (COUNT_COLUMNS, Counts, LISTED_FACTION, LISTED_PERSON, SCRIPT_LANG, VOTE_SELECT, VOTED_BILL, Conn, Meta, TitleQuery, VoteSummary,
                            counts, detect_script, majority, title_query, vote_summary)
from hkv.api.entities import BillSummary, FactionRef, attach_bill_sides, bill_select, bill_summary
from hkv.api.names import PersonNames, TitleTranslations, TopicLabels, with_names
from hkv.names import popular_laws
from hkv.topics import RULES_VERSION, ar_norm, he_norm

router = APIRouter(prefix="/api/v1")

TOPIC_NOTE = ("Topics come from the Knesset's official classification of the law a bill creates or amends (origin 'official'), "
              f"and from keyword rules on the bill title (origin 'rule', version {RULES_VERSION}). Neither has been reviewed by an "
              "editor; a vote inherits the topics of its bill.")


class TopicSummary(TopicLabels):
    slug: str
    label_ru: str
    label_he: str
    bills: int


class MatrixCell(BaseModel):
    faction: FactionRef
    counts: Counts | None
    position: Literal["for", "against", "abstain", "mixed", "none", "missing", "uncertain"]


class MatrixVote(TitleTranslations):
    id: int
    term: int
    occurred_on: dt.date
    title_he: str
    contested: bool
    cells: list[MatrixCell]


def topic_matrix(conn: Conn, topic_id, term: int | None, all_final: bool) -> list[MatrixVote]:
    """One term at a time. A cell describes a specific roll call, never a topic as a whole."""
    rows = conn.execute(
        f"""WITH candidates AS (
            SELECT v.id, v.knesset_vote_id, v.term_number, v.occurred_on, v.title_he,
                   coalesce(vb.contested, false) AND
                   (SELECT count(*) FROM ballot c WHERE c.vote_id = v.id AND c.choice IS NOT NULL) >= 60 AS contested
            FROM vote v LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
            LEFT JOIN vote_bloc vb ON vb.vote_id = v.id
            WHERE (%(term)s::int IS NULL OR v.term_number = %(term)s)
              AND coalesce(k.stage,v.stage) = 'third'
              AND coalesce(v.derived_motion,k.motion_type,v.motion_type) = 'adopt_bill'
              AND v.status = 'valid'
              AND EXISTS (SELECT 1 FROM vote_subject vs JOIN bill_topic bt ON bt.bill_id = vs.bill_id
                          WHERE vs.vote_id = v.id AND bt.topic_id = %(topic)s AND bt.review_state <> 'rejected')
              AND EXISTS (SELECT 1 FROM ballot b WHERE b.vote_id = v.id AND b.choice IS NOT NULL)
        ), in_term AS (
            SELECT * FROM candidates WHERE term_number = (SELECT max(term_number) FROM candidates)
        ), selected AS (
            SELECT * FROM in_term WHERE %(all)s OR contested OR NOT EXISTS (SELECT 1 FROM in_term WHERE contested)
            ORDER BY occurred_on DESC, knesset_vote_id DESC LIMIT 6
        ), tallies AS (
            SELECT b.vote_id, b.faction_id, {COUNT_COLUMNS}, bool_or(b.faction_ambiguous) AS ambiguous
            FROM selected s JOIN ballot b ON b.vote_id = s.id GROUP BY 1,2
        )
        SELECT s.*, f.knesset_faction_id AS fid, f.name_he, t.*
        FROM selected s JOIN faction f ON f.term_number = s.term_number
        LEFT JOIN tallies t ON t.vote_id = s.id AND t.faction_id = f.id
        WHERE t.vote_id IS NOT NULL OR EXISTS (
            SELECT 1 FROM faction_membership fm WHERE fm.faction_id = f.id AND fm.valid @> s.occurred_on)
        ORDER BY s.occurred_on DESC, s.knesset_vote_id DESC, t.n_total DESC NULLS LAST, f.knesset_faction_id""",
        {"topic": topic_id, "term": term, "all": all_final})
    votes: dict[int, MatrixVote] = {}
    for row in rows:
        vid = row["knesset_vote_id"]
        if vid not in votes:
            votes[vid] = MatrixVote(id=vid, title_he=row["title_he"], term=row["term_number"],
                                    occurred_on=row["occurred_on"], contested=row["contested"], cells=[])
        tally = counts(row) if row["n_total"] else None
        position = "uncertain" if row["ambiguous"] else majority(tally) if tally else "missing"
        faction = FactionRef(id=row["fid"], term=row["term_number"], name_he=row["name_he"].strip())
        votes[vid].cells.append(MatrixCell(faction=faction, counts=tally, position=position))
    return list(votes.values())


class TopicDetail(TopicSummary):
    matrix: list[MatrixVote] = []
    aliases_ru: list[str]
    aliases_en: list[str]
    aliases_ar: list[str]
    recent_bills: list[BillSummary]


class SearchMember(PersonNames):
    id: int
    name_he: str


BILL_LIMIT, VOTE_LIMIT, SECTION_LIMIT = 20, 10, 50   # the first page of everything; a page of one section

Section = Literal["bills", "votes"]


class KnownLaw(BaseModel):
    """Bills known by a popular name that their official titles do not have (names/curated/popular_laws.toml)."""
    name: str            # the popular name the query matched, in the query's language
    evidence: str        # where the name is used for these bills
    source_url: str | None = None   # the first link of the evidence
    bills: list[BillSummary]


class SearchResult(BaseModel):
    topics: list[TopicSummary]
    laws: list[KnownLaw] = []
    bills: list[BillSummary]
    bills_total: int | None = None   # all matching bills (`bills` is one page of them)
    votes: list[VoteSummary] = []    # votes found by their own title: agenda motions, no-confidence votes, announcements
    votes_total: int | None = None
    # how the titles of `bills` and `votes` match the query: every word; only some of the words (no title has them
    # all); or a similar spelling (Hebrew). None when there are neither
    match: Literal["all", "some", "similar"] | None = None
    members: list[SearchMember]
    factions: list[FactionRef]
    script: Literal["hebrew", "cyrillic", "latin", "arabic", "number", "other"]


def topic_select(scoped: bool = False) -> str:
    term_filter = "AND EXISTS (SELECT 1 FROM bill b WHERE b.id = bt.bill_id AND b.term_number = %(term)s)" if scoped else ""
    return f"""
    SELECT t.id, t.slug, ru.label AS label_ru, he.label AS label_he,
           (SELECT count(*) FROM bill_topic bt WHERE bt.topic_id = t.id AND bt.review_state <> 'rejected' {term_filter}
              AND EXISTS (SELECT 1 FROM vote_subject vs WHERE vs.bill_id = bt.bill_id)) AS bills
    FROM topic t JOIN topic_label ru ON ru.topic_id = t.id AND ru.language = 'ru' JOIN topic_label he ON he.topic_id = t.id AND he.language = 'he'"""


def topic_summary(r: dict) -> TopicSummary:
    return TopicSummary(slug=r["slug"], label_ru=r["label_ru"], label_he=r["label_he"], bills=r["bills"])


@router.get("/topics", response_model=dict)
@with_names
def list_topics(conn: Conn, term: int | None = None):
    rows = conn.execute(f"{topic_select(term is not None)} ORDER BY t.sort", {"term": term}).fetchall()
    return {"data": [topic_summary(r) for r in rows], "meta": Meta(filters={"term": term} if term else {}, note=TOPIC_NOTE)}


@router.get("/topics/{slug}", response_model=dict)
@with_names
def get_topic(slug: str, conn: Conn, term: int | None = None, matrix: Literal["contested", "final"] | None = None):
    t = conn.execute(f"{topic_select(term is not None)} WHERE t.slug = %(slug)s", {"slug": slug, "term": term}).fetchone()
    if t is None:
        raise HTTPException(404, "topic not found")
    recent = bill_select("""EXISTS (SELECT 1 FROM bill_topic bt WHERE bt.bill_id = b.id AND bt.topic_id = %s AND bt.review_state <> 'rejected')
                            AND (%s::int IS NULL OR b.term_number = %s)
                            AND EXISTS (SELECT 1 FROM vote_subject vs WHERE vs.bill_id = b.id)""")
    bills = conn.execute(f"{recent} ORDER BY last_vote_on DESC NULLS LAST LIMIT 20", (t["id"], term, term)).fetchall()
    aliases = {"ru": [], "en": [], "ar": []}
    for r in conn.execute("SELECT language, alias FROM topic_alias WHERE topic_id = %s AND language IN ('ru', 'en', 'ar') ORDER BY alias", (t["id"],)):
        aliases[r["language"]].append(r["alias"])
    detail = TopicDetail(
        **topic_summary(t).model_dump(), aliases_ru=aliases["ru"], aliases_en=aliases["en"], aliases_ar=aliases["ar"],
        matrix=topic_matrix(conn, t["id"], term, matrix == "final") if matrix else [],
        recent_bills=[bill_summary(b) for b in bills])
    attach_bill_sides(conn, detail.recent_bills)
    return {"data": detail, "meta": Meta(filters={"slug": slug, "term": term}, note=TOPIC_NOTE)}


# A vote is found by its own title only when no bill of the vote is found by the same words: those votes are reached
# through the bill, and a law with 148 votes would otherwise fill the list with its reservations.
def _vote_scope(cond) -> str:
    return f"""{cond('v')} AND NOT EXISTS (SELECT 1 FROM vote_subject s JOIN bill b ON b.id = s.bill_id WHERE s.vote_id = v.id AND {cond('b')})"""


LAST_VOTE = "(SELECT max(v.occurred_on) FROM vote_subject vs JOIN vote v ON v.id = vs.vote_id WHERE vs.bill_id = b.id)"


def _bills(conn, ids: list[int]) -> list[BillSummary]:
    rows = {r["id"]: r for r in conn.execute(bill_select("b.knesset_bill_id = ANY(%s)"), (ids,))} if ids else {}
    return [bill_summary(rows[i]) for i in ids if i in rows]


def _votes(conn, ids: list[int]) -> list[VoteSummary]:
    rows = {r["id"]: r for r in conn.execute(f"{VOTE_SELECT} WHERE v.knesset_vote_id = ANY(%s)", (ids,))} if ids else {}
    return [vote_summary(rows[i]) for i in ids if i in rows]


def _titles(conn, tq: TitleQuery, similar: bool, section: Section | None, offset: int, term: int | None):
    """Bills and votes whose titles match, at the first level of the query that finds either: (bills, bills_total,
    votes, votes_total, level name). One level for both lists, so the page can say once how they matched."""
    params = tq.params | {"term": term}
    bill_scope = "b.term_number = %(term)s AND " if term else ""
    vote_scope = "v.term_number = %(term)s AND " if term else ""
    for level in tq.levels:
        if level.name == "similar" and not similar:
            continue
        found = conn.execute(f"""SELECT EXISTS (SELECT 1 FROM bill b WHERE {bill_scope}{level.cond('b')} AND {VOTED_BILL})
                                     OR EXISTS (SELECT 1 FROM vote v WHERE {vote_scope}{level.cond('v')}) AS found""", params).fetchone()["found"]
        if not found:
            continue
        bills, bills_total, votes, votes_total = [], None, [], None
        if section != "votes":
            page = {"limit": SECTION_LIMIT if section else BILL_LIMIT, "offset": offset}
            rows = conn.execute(
                f"""SELECT b.knesset_bill_id AS id, count(*) OVER () AS total FROM bill b WHERE {bill_scope}{level.cond('b')} AND {VOTED_BILL}
                    ORDER BY {level.hits('b')} DESC, {LAST_VOTE} DESC NULLS LAST, b.knesset_bill_id DESC
                    LIMIT %(limit)s OFFSET %(offset)s""", params | page).fetchall()
            bills, bills_total = _bills(conn, [r["id"] for r in rows]), rows[0]["total"] if rows else None
        if section != "bills":
            page = {"limit": SECTION_LIMIT if section else VOTE_LIMIT, "offset": offset}
            rows = conn.execute(
                f"""SELECT v.knesset_vote_id AS id, count(*) OVER () AS total FROM vote v WHERE {vote_scope}{_vote_scope(level.cond)}
                    ORDER BY {level.hits('v')} DESC, v.occurred_on DESC, v.knesset_vote_id DESC
                    LIMIT %(limit)s OFFSET %(offset)s""", params | page).fetchall()
            votes, votes_total = _votes(conn, [r["id"] for r in rows]), rows[0]["total"] if rows else None
        return bills, bills_total, votes, votes_total, level.name
    return [], None, [], None, None


def _known_laws(conn, q: str, lang: str, term: int | None) -> list[KnownLaw]:
    laws = []
    for law in popular_laws():
        name = law.matching(q, lang)
        if not name:
            continue
        ids = [r["id"] for r in conn.execute(
            f"""SELECT b.knesset_bill_id AS id FROM bill b
                WHERE (%(term)s::int IS NULL OR b.term_number = %(term)s) AND (b.knesset_bill_id = ANY(%(ids)s) OR he_norm(b.title_he) LIKE ANY(%(titles)s)) AND {VOTED_BILL}
                ORDER BY (SELECT count(*) FROM vote_subject vs WHERE vs.bill_id = b.id) DESC, b.knesset_bill_id DESC LIMIT 12""",
            {"term": term, "ids": law.bills, "titles": [f"%{he_norm(t)}%" for t in law.titles]})]
        if ids:
            link = re.search(r"https?://\S+", law.evidence)
            laws.append(KnownLaw(name=name, evidence=law.evidence, source_url=link.group() if link else None, bills=_bills(conn, ids)))
    return laws


@router.get("/search", response_model=dict)
@with_names
def search(conn: Conn, q: Annotated[str, Query(min_length=2, max_length=200)],
           section: Annotated[Section | None, Query(description="only this list, 50 per page from `offset`: every result is reachable")] = None,
           offset: Annotated[int, Query(ge=0, le=10000)] = 0, term: int | None = None):
    """One box for everything, in Hebrew, Russian, English or Arabic. Members, factions and topics by their names in
    the query's language (typo-tolerant). Bills by the words of their title, in any order and any word form; votes
    that are not about a bill (agenda motions, no-confidence votes, announcements, elections) by the words of their
    own title. Laws known by a popular name ("reasonableness", "חוק הגיוס") come first as `laws`. `match` says whether
    the titles have every word or only some of them. A number: the bill, private bill or vote with that number."""
    script = detect_script(q)
    topics: list[TopicSummary] = []
    laws: list[KnownLaw] = []
    bills: list = []
    votes: list = []
    bills_total = votes_total = match = None
    members: list = []
    factions: list[FactionRef] = []
    member_scope = "AND EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = p.id AND m.term_number = %(term)s)" if term else ""
    faction_scope = "AND f.term_number = %(term)s" if term else ""
    names = section is None   # a page of one list repeats nothing else
    if names and script in SCRIPT_LANG:
        lang = SCRIPT_LANG[script]
        norm = "ar_norm" if lang == "ar" else "lower"       # Arabic: hamza forms, ta marbuta and harakat do not matter
        ql = ar_norm(q) if lang == "ar" else q.strip().lower()
        topics = [topic_summary(r) for r in conn.execute(
            f"""{topic_select(term is not None)} WHERE EXISTS (SELECT 1 FROM topic_alias a WHERE a.topic_id = t.id AND a.language = %(lang)s
                   AND ({norm}(a.alias) LIKE %(like)s OR %(q)s LIKE '%%' || {norm}(a.alias) || '%%' OR similarity({norm}(a.alias), %(q)s) > 0.35))
                ORDER BY t.sort""", {"term": term, "q": ql, "like": f"%{ql}%", "lang": lang})]
        factions = [FactionRef(**r) for r in conn.execute(
            f"""SELECT DISTINCT ON (f.term_number, f.knesset_faction_id) f.knesset_faction_id AS id, f.name_he, f.term_number AS term
               FROM faction_label fl JOIN faction f ON f.id = fl.faction_id
               WHERE fl.language = %(lang)s AND ({norm}(fl.name) LIKE %(like)s OR {norm}(fl.short_name) LIKE %(like)s OR similarity({norm}(coalesce(fl.short_name, fl.name)), %(q)s) > 0.4)
                 AND {LISTED_FACTION} {faction_scope}
               ORDER BY f.term_number DESC, f.knesset_faction_id LIMIT 20""", {"term": term, "q": ql, "like": f"%{ql}%", "lang": lang})]
        # members by their names in that language and variants (Wikidata alternative labels), typo-tolerant
        members = [dict(r) for r in conn.execute(
            f"""SELECT p.knesset_person_id AS id, p.first_name_he || ' ' || p.last_name_he AS name_he, max(word_similarity(%(q)s, {norm}(a.full_name))) AS score
               FROM person_alias a JOIN person p ON p.id = a.person_id
               WHERE a.language = %(lang)s AND ({norm}(a.full_name) LIKE %(like)s OR %(q)s <%% {norm}(a.full_name))
                 AND {LISTED_PERSON} {member_scope}
               GROUP BY 1, 2 ORDER BY score DESC, 2 LIMIT 10""", {"term": term, "q": ql, "like": f"%{ql}%", "lang": lang})]
        for m in members:
            m.pop("score")
    elif names and script == "hebrew":
        n = he_norm(q)
        members = [dict(r) for r in conn.execute(
            f"""SELECT p.knesset_person_id AS id, p.first_name_he || ' ' || p.last_name_he AS name_he FROM person p
               WHERE (he_norm(p.first_name_he || ' ' || p.last_name_he) LIKE %(like)s OR %(n)s <%% he_norm(p.first_name_he || ' ' || p.last_name_he))
                 AND {LISTED_PERSON} {member_scope}
               ORDER BY word_similarity(%(n)s, he_norm(p.first_name_he || ' ' || p.last_name_he)) DESC LIMIT 10""", {"term": term, "n": n, "like": f"%{n}%"})]
        factions = [FactionRef(**r) for r in conn.execute(
            f"""SELECT f.knesset_faction_id AS id, f.name_he, f.term_number AS term FROM faction f
               WHERE (he_norm(f.name_he) LIKE %(like)s OR EXISTS (SELECT 1 FROM faction_label l WHERE l.faction_id = f.id
                                                                     AND l.language = 'he' AND he_norm(l.short_name) LIKE %(like)s))
                 AND {LISTED_FACTION} {faction_scope}
               ORDER BY f.term_number DESC LIMIT 10""", {"term": term, "like": f"%{n}%"})]
        topics = [topic_summary(r) for r in conn.execute(
            f"""{topic_select(term is not None)} WHERE EXISTS (SELECT 1 FROM topic_alias a WHERE a.topic_id = t.id AND a.language = 'he' AND he_norm(a.alias) = %(n)s)
                ORDER BY t.sort""", {"term": term, "n": n})]
    if script == "number":
        num = int(q.strip())
        if section != "votes":
            numbered = bill_select("""(%(term)s::int IS NULL OR b.term_number = %(term)s) AND
                                      (b.knesset_bill_id = %(n)s OR b.private_number = %(n)s OR b.bill_number = %(n)s)""")
            bills = [bill_summary(r) for r in conn.execute(f"{numbered} LIMIT 20", {"n": num, "term": term})]
        if section != "bills":
            votes = [v for v in _votes(conn, [num]) if term is None or v.term == term]
    elif tq := title_query(q):
        if names:
            laws = _known_laws(conn, q, SCRIPT_LANG.get(script, "he"), term)
        # a similar spelling of a title only when the query is no one's name: "ביבי" must not list bills
        bills, bills_total, votes, votes_total, match = _titles(conn, tq, similar=not (members or factions), section=section, offset=offset, term=term)
        if laws and match != "all":   # the law known by this name is the answer; titles with one of its words are noise
            bills, bills_total, votes, votes_total, match = [], None, [], None, None
    return {"data": SearchResult(topics=topics, laws=laws, bills=bills, bills_total=bills_total, votes=votes, votes_total=votes_total, match=match,
                                 members=[SearchMember(**m) for m in members], factions=factions, script=script),
            "meta": Meta(filters={"q": q, "section": section, "offset": offset, "term": term})}
