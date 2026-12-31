"""Members, factions, bills, terms (architecture.md §13). Formulas follow §10; every rate carries
its numerator and denominator."""

from __future__ import annotations

import base64
import datetime as dt
import json
from typing import Annotated, ClassVar, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from hkv.api.common import (FOR_AGAINST, LISTED_FACTION, LISTED_PERSON, MAIN_MOTIONS, VOTE_DECISION, VOTE_SELECT, BillRef, Conn, DebateSides,
                            Meta, MotionType, Stage, VoteSummary, attach_about, attach_sides, debate_sides, translated_title_match, vote_summary)
from hkv.api.names import (BallotFactionNames, ExplanationTranslations, FactionNames, PersonNames, ProseText, SummaryTranslations,
                           TitleTranslations, TopicLabels, with_names)
from hkv.debate import FINAL_VOTE
from hkv.names import load_bill_statuses

router = APIRouter(prefix="/api/v1")
BILL_URL = "https://main.knesset.gov.il/APPS/legislation/main/bills/{}"
MIN_COLLEAGUES = 2  # a faction "majority" needs at least this many other members casting a vote

Choice = Literal["for", "against", "abstain"]


# -- models ------------------------------------------------------------------------------------------

class Rate(BaseModel):
    numerator: int
    denominator: int
    value: float | None  # numerator / denominator, None when the denominator is 0


def rate(n: int, d: int) -> Rate:
    return Rate(numerator=n, denominator=d, value=round(n / d, 4) if d else None)


class FactionRef(FactionNames):
    id: int
    name_he: str
    term: int


class Interval(BaseModel):
    valid_from: dt.date
    valid_to: dt.date | None  # exclusive; None = still current


class MandateOut(Interval):
    term: int


class MembershipOut(Interval):
    faction: FactionRef


class MemberSummary(PersonNames):
    id: int
    name_he: str
    gender: str | None
    terms: list[int]
    last_faction: FactionRef | None
    term_faction: FactionRef | None = None   # in a list filtered by term: the member's last faction in that Knesset
    roll_call_records: int
    photo_url: str | None = None   # official Knesset portrait: our copy (/api/v1/members/{id}/photo.jpg), else the fs.knesset.gov.il URL
    # smaller copies for the page (migration 0016): 240 px wide for a portrait, 96 px for a chip; None until they exist
    photo_medium_url: str | None = None
    photo_thumb_url: str | None = None


class MemberStats(BaseModel):
    participation: Rate          # cast (for/against/abstain) / roll-call votes held during the member's mandates
    choices: dict[str, int]      # for / against / abstain / present_not_voting / other
    deviation_from_faction: Rate  # cast against the strict majority of other faction members / comparable votes
    with_coalition: Rate         # cast like the coalition's strict majority / cast votes where the coalition had one (U11)
    bills_initiated: int
    bills_joined: int


class GovernmentPost(Interval):
    """A post in a government (gov_position): the official Hebrew title, and what kind of post it is."""
    government: int
    kind: Literal["prime_minister", "minister", "deputy_minister", "other"]
    duty_he: str | None
    ministry_he: str | None


class MemberDetail(MemberSummary):
    mandates: list[MandateOut]
    factions: list[MembershipOut]
    stats: MemberStats
    # with ?term=: the member's government posts during that Knesset (a minister's missing roll-call records need the
    # context); the same title held without a break is one entry
    posts: list[GovernmentPost] = []
    stats_term: int | None = None   # the Knesset `stats` are counted for (?term=); None: every Knesset the member sat in


class MemberVote(BaseModel):
    vote: VoteSummary
    choice: Choice | None
    participation: str   # the ballot's; "no_record" (key votes only) when the roll call has no record of the member
    faction: FactionRef | None
    faction_majority: Literal["for", "against", "abstain", "mixed", "none"]
    deviates: bool | None  # None when there is no comparable faction majority
    speeches: int | None = None  # final votes on a bill with a debate summary: the member's speeches in that debate


class MemberKeyVotes(BaseModel):
    """A member on the contested final votes of one Knesset held during their mandate: all of them counted, the latest listed."""
    term: int
    total: int
    counts: dict[str, int]   # for / against / abstain / present_not_voting / other / no_record; they add up to `total`
    votes: list[MemberVote]


class PartyRef(BaseModel):
    slug: str
    name_he: str
    name_ru: str
    name_en: str
    name_ar: str | None = None


class AlignmentOut(Interval):
    government: int
    role: Literal["coalition", "opposition", "external_support", "unknown"]
    origin: Literal["derived", "curated"]
    evidence: str


class FactionMove(FactionRef):
    """Another faction of the same Knesset that members moved to or came from on a boundary day (a split or rename)."""
    members: int   # members who moved on that day
    on: dt.date
    # the same group under a new name: the old faction ended that day, everyone who stayed in the Knesset continued in
    # this one faction, which started that day, and nobody joined it from another faction (a new MK may)
    renamed: bool


class FactionSummary(FactionNames):
    id: int
    name_he: str
    term: int
    valid: Interval
    members_ever: int
    roll_call_records: int
    parties: list[PartyRef] = []
    # role on the faction's last day (today for a current faction); None before a government was formed
    alignment_last: Literal["coalition", "opposition", "external_support", "unknown"] | None = None
    # its votes stop or start on that day: a comparison or statistic of this faction alone misses the rest
    continued_as: list[FactionMove] = []    # where members went on its last day
    continued_from: list[FactionMove] = []  # where members came from on its first day


class FactionStats(BaseModel):
    votes_with_members: int
    cohesion: Rate               # members voting with their faction's plurality choice / members casting, over all votes
    unanimous_votes: Rate        # votes where all casting members chose the same / votes with >= 2 casting members


class FactionMember(MembershipOut, PersonNames):
    _person_key: ClassVar[str] = "person_id"
    person_id: int
    name_he: str


class FactionDetail(FactionSummary):
    members: list[FactionMember]
    stats: FactionStats
    alignment: list[AlignmentOut]


class PartySummary(PartyRef):
    terms: list[int]
    factions: list[FactionSummary]   # per Knesset, oldest first (joint lists included)


class Government(BaseModel):
    number: int
    term: int | None
    valid: Interval
    prime_minister: "GovernmentPerson | None"
    confidence_vote: int | None = None  # the vote that installed it (motion_type 'confidence'), when the source has it


class GovernmentPerson(PersonNames):
    id: int
    name_he: str


class FactionVote(BaseModel):
    vote: VoteSummary
    faction_counts: dict[str, int]
    majority: Literal["for", "against", "abstain", "mixed", "none"]


class Initiator(PersonNames):
    _person_key: ClassVar[str] = "person_id"
    person_id: int
    name_he: str
    role: Literal["initiator", "joined", "withdrew"]


class BillSummary(TitleTranslations):
    id: int
    title_he: str
    term: int
    origin: str | None
    status_he: str | None
    status_en: str | None = None   # ours (names/curated/bill_status.toml); None for a status without a translation
    status_ru: str | None = None
    status_ar: str | None = None
    votes: int
    last_vote_on: dt.date | None
    reached_third_reading: bool
    third_reading_accepted: bool | None  # last valid adoption vote, independent of the bill status
    passed_third_reading: bool
    passage_source: Literal["official", "derived", "bill_status"] | None
    source_url: str
    sides: DebateSides | None = None  # in lists (attach_bill_sides)


class BillTopic(TopicLabels):
    slug: str
    label_ru: str
    label_he: str
    origin: str
    review_state: str
    evidence: str | None


Alignment = Literal["coalition", "opposition", "external_support", "unknown"]


class DebateSpeaker(PersonNames, BallotFactionNames):
    """A speaker in the plenum debate, as the transcript prints them, resolved to a member where possible."""
    _person_key: ClassVar[str] = "person_id"
    person_id: int | None
    name_he: str
    label_he: str
    affiliation_he: str | None       # faction or role as printed ("בשם ועדת …")
    faction_id: int | None           # on the day of their first speech
    faction_name_he: str | None
    alignment: Alignment | None      # of that faction on the date of the final vote
    stages: list[Stage]              # readings they spoke at
    speeches: int
    chars: int
    final_choice: Choice | None      # their ballot in the final vote
    final_participation: str | None  # None: no roll-call record


class DebateArgument(ProseText):
    side: Literal["for", "against"]
    speakers: list[int]              # indexes into BillDebate.speakers


class BillDebate(BaseModel):
    """The plenum debate on the bill (hkv.debate): who spoke, and a machine summary of the arguments."""
    final_vote_id: int
    summary: ProseText
    arguments: list[DebateArgument]
    speakers: list[DebateSpeaker]
    agenda_titles: list[str]
    truncated: bool                  # long debate: every speech was shortened before summarising
    sources: list[str]               # transcript files
    model: str | None


class ReservationMember(PersonNames, BallotFactionNames):
    _person_key: ClassVar[str] = "person_id"
    person_id: int | None
    name_he: str
    faction_id: int | None
    faction_name_he: str | None


class ReservationGroup(BaseModel):
    label_he: str
    reservations: int
    sections: list[str]
    gist: ProseText | None
    members: list[ReservationMember]


class ReservationFaction(FactionNames):
    _faction_key: ClassVar[str] = "faction_id"
    faction_id: int
    name_he: str
    alignment: Alignment | None
    reservations: int                # distinct reservations (co-)proposed by its members; joint ones count for each
    members: int


class BillReservations(BaseModel):
    """The reservations filed for the second reading (hkv.reservations)."""
    total: int
    numbers_checked: bool            # false: the counts were read from the PDF pages, not checked against its text
    summary: ProseText | None
    groups: list[ReservationGroup]
    by_faction: list[ReservationFaction]
    unresolved_proposers: int        # proposers not matched to a member (counted in groups, not in by_faction)
    speak_requests: list[ReservationMember]
    source_url: str
    model: str | None


class BillDetail(BillSummary, SummaryTranslations, ExplanationTranslations):
    topics: list[BillTopic]
    summary_he: str | None
    # where there is no official summary: a machine description from the sponsors' explanatory notes (hkv.notes)
    explanation_he: str | None = None
    explanation_source_url: str | None = None   # the proposal file the notes were read from
    published_on: dt.date | None
    initiators: list[Initiator]
    related: list[BillRef]
    timeline: list[VoteSummary]
    debate: BillDebate | None = None
    reservations: BillReservations | None = None


class Term(BaseModel):
    number: int
    name_he: str | None
    started_on: dt.date
    ended_on: dt.date | None


class Page[T](BaseModel):
    data: list[T]
    meta: Meta
    next_cursor: str | None = None


class One[T](BaseModel):
    data: T
    meta: Meta


# -- helpers -----------------------------------------------------------------------------------------

def encode_cursor(*values) -> str:
    return base64.urlsafe_b64encode(json.dumps([v.isoformat() if isinstance(v, dt.date) else v for v in values]).encode()).decode()


def decode_cursor(cursor: str) -> list:
    try:
        return json.loads(base64.urlsafe_b64decode(cursor))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "invalid cursor") from e


def faction_ref(fid: int | None, name: str | None, term: int | None) -> FactionRef | None:
    return FactionRef(id=fid, name_he=name.strip(), term=term) if fid is not None else None


def majority_of(f: int, a: int, ab: int, cast_min: int = 1) -> str:
    cast = f + a + ab
    if cast < cast_min:
        return "none"
    for name, n in (("for", f), ("against", a), ("abstain", ab)):
        if 2 * n > cast:
            return name
    return "mixed"


def person_id(conn, knesset_id: int):
    row = conn.execute("SELECT id FROM person WHERE knesset_person_id = %s", (knesset_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "member not found")
    return row["id"]


# -- terms -------------------------------------------------------------------------------------------

@router.get("/terms", response_model=Page[Term])
@with_names
def list_terms(conn: Conn):
    rows = conn.execute("SELECT number, name_he, started_on, ended_on FROM knesset_term WHERE number > 0 ORDER BY number DESC").fetchall()
    return {"data": rows, "meta": Meta(filters={})}


# -- members -----------------------------------------------------------------------------------------

MEMBER_SELECT = """
    SELECT p.id AS pk, p.knesset_person_id AS id, p.first_name_he || ' ' || p.last_name_he AS name_he, p.gender,
           (SELECT array_agg(DISTINCT m.term_number ORDER BY m.term_number) FROM mandate m WHERE m.person_id = p.id) AS terms,
           lf.knesset_faction_id AS lf_id, lf.name_he AS lf_name, lf.term_number AS lf_term,
           (SELECT count(*) FROM ballot b WHERE b.person_id = p.id) AS records,
           ph.photo_url, ph.sizes AS photo_sizes, ph.v AS photo_v
    FROM person p
    LEFT JOIN LATERAL (SELECT f.knesset_faction_id, f.name_he, f.term_number FROM faction_membership fm JOIN faction f ON f.id = fm.faction_id
                       WHERE fm.person_id = p.id ORDER BY lower(fm.valid) DESC LIMIT 1) lf ON true
    LEFT JOIN LATERAL (SELECT CASE WHEN ph.image_sha256 IS NOT NULL
                                   THEN '/api/v1/members/' || p.knesset_person_id || '/photo.jpg?v=' || left(ph.image_sha256, 12) ELSE ph.url END AS photo_url,
                              left(ph.image_sha256, 12) AS v,
                              (SELECT array_agg(s.width) FROM person_photo_size s WHERE s.person_id = ph.person_id
                                 AND s.source_sha256 = ph.image_sha256) AS sizes
                       FROM person_photo ph WHERE ph.person_id = p.id) ph ON true"""


def photo_size_url(r: dict, width: int) -> str | None:
    return f"/api/v1/members/{r['id']}/photo-{width}.jpg?v={r['photo_v']}" if width in (r["photo_sizes"] or []) else None


def member_summary(r: dict) -> MemberSummary:
    return MemberSummary(id=r["id"], name_he=r["name_he"], gender=r["gender"], terms=r["terms"] or [],
                         last_faction=faction_ref(r["lf_id"], r["lf_name"], r["lf_term"]), roll_call_records=r["records"],
                         photo_url=r["photo_url"], photo_medium_url=photo_size_url(r, 240), photo_thumb_url=photo_size_url(r, 96))


@router.get("/members", response_model=Page[MemberSummary])
@with_names
def list_members(conn: Conn, term: int | None = None, q: Annotated[str | None, Query(min_length=2)] = None,
                 faction: int | None = None):
    """MKs with at least one roll-call record, and the newest Knesset's MKs before its first vote; filter by term (held a
    mandate), name substring (any language), or faction membership."""
    where, params = [LISTED_PERSON], {}
    if term:
        where.append("EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = p.id AND m.term_number = %(term)s)"); params["term"] = term
    if q:
        # Hebrew name, or any English/Russian/Arabic name or variant (person_alias); Arabic without hamza/ta marbuta distinctions
        where.append("""((p.first_name_he || ' ' || p.last_name_he) ILIKE %(q)s
                        OR EXISTS (SELECT 1 FROM person_alias a WHERE a.person_id = p.id AND (a.full_name ILIKE %(q)s
                                     OR (a.language = 'ar' AND ar_norm(a.full_name) LIKE '%%' || ar_norm(%(raw)s) || '%%'))))""")
        params["q"], params["raw"] = f"%{q}%", q
    if faction:
        where.append("""EXISTS (SELECT 1 FROM faction_membership fm JOIN faction f ON f.id = fm.faction_id
                               WHERE fm.person_id = p.id AND f.knesset_faction_id = %(faction)s)"""); params["faction"] = faction
    rows = conn.execute(f"{MEMBER_SELECT} WHERE {' AND '.join(where)} ORDER BY p.last_name_he, p.first_name_he", params).fetchall()
    data = [member_summary(r) for r in rows]
    if term:
        # the last faction is the one of the member's latest Knesset: a list of the 16th would name parties founded later
        in_term = {r["person_id"]: r for r in conn.execute(
            """SELECT DISTINCT ON (fm.person_id) fm.person_id, f.knesset_faction_id, f.name_he, f.term_number
               FROM faction_membership fm JOIN faction f ON f.id = fm.faction_id
               WHERE f.term_number = %s AND fm.person_id = ANY(%s) ORDER BY fm.person_id, lower(fm.valid) DESC""",
            (term, [r["pk"] for r in rows])).fetchall()}
        for m, r in zip(data, rows):
            if f := in_term.get(r["pk"]):
                m.term_faction = faction_ref(f["knesset_faction_id"], f["name_he"], f["term_number"])
    return {"data": data, "meta": Meta(filters={"term": term, "q": q, "faction": faction})}


def member_votes_cte(vote_where: str = "true") -> str:
    """Strict majority of the OTHER members of the member's faction who cast a vote (architecture.md §10).

    `vote_where` filters the votes first (columns of `v` vote and `k` vote_option_kind), so the majority is counted only
    for them. Filtering afterwards made "final votes" take 3–16 s (2026-10-09): the planner cannot estimate the
    coalesce(k.stage, v.stage) filters, expects one row and recounted the majority of every ballot per vote."""
    return f"""
    WITH mine AS MATERIALIZED (
        SELECT b.vote_id, b.faction_id, b.choice, b.participation FROM ballot b
        JOIN vote v ON v.id = b.vote_id LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
        WHERE b.person_id = %(pid)s AND {vote_where}
    ), maj AS MATERIALIZED (
        SELECT m.vote_id, o.f, o.a, o.ab FROM mine m CROSS JOIN LATERAL (
            SELECT count(*) FILTER (WHERE x.choice = 'for') f, count(*) FILTER (WHERE x.choice = 'against') a,
                   count(*) FILTER (WHERE x.choice = 'abstain') ab
            FROM ballot x WHERE x.vote_id = m.vote_id AND x.faction_id = m.faction_id AND x.person_id <> %(pid)s) o
        WHERE m.faction_id IS NOT NULL
    ), cmp AS (
        SELECT m.*, maj.f, maj.a, maj.ab,
               CASE WHEN coalesce(maj.f + maj.a + maj.ab, 0) < {MIN_COLLEAGUES} THEN NULL
                    WHEN 2 * maj.f > maj.f + maj.a + maj.ab THEN 'for'
                    WHEN 2 * maj.a > maj.f + maj.a + maj.ab THEN 'against'
                    WHEN 2 * maj.ab > maj.f + maj.a + maj.ab THEN 'abstain' END AS majority
        FROM mine m LEFT JOIN maj USING (vote_id)
    )"""


MEMBER_VOTES_CTE = member_votes_cte()


PHOTO_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}


@router.get("/members/{member_id}/photo-{width}.jpg", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
def member_photo_size(member_id: int, width: int, conn: Conn):
    """A smaller copy of the portrait (photo_medium_url, photo_thumb_url; migration 0016)."""
    r = conn.execute("""SELECT s.image FROM person_photo_size s JOIN person_photo ph ON ph.person_id = s.person_id
                        JOIN person p ON p.id = s.person_id
                        WHERE p.knesset_person_id = %s AND s.width = %s AND s.source_sha256 = ph.image_sha256""", (member_id, width)).fetchone()
    if r is None:
        raise HTTPException(404, "no photo of this size")
    return Response(content=bytes(r["image"]), media_type="image/jpeg", headers=PHOTO_HEADERS)


@router.get("/members/{member_id}/photo.jpg", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
@router.get("/members/{member_id}/photo", response_class=Response, include_in_schema=False)   # URLs before 2026-10-07
def member_photo(member_id: int, conn: Conn):
    """The official portrait from the Knesset website, served from here: the Knesset file server blocks visitors
    outside Israel (migration 0014). `?v=` in photo_url changes with the image, so it may be cached for good; the .jpg
    extension lets Cloudflare cache it."""
    r = conn.execute("""SELECT ph.image, ph.content_type FROM person_photo ph JOIN person p ON p.id = ph.person_id
                        WHERE p.knesset_person_id = %s AND ph.image IS NOT NULL""", (member_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "no stored photo")
    return Response(content=bytes(r["image"]), media_type=r["content_type"], headers=PHOTO_HEADERS)


@router.get("/members/{member_id}", response_model=One[MemberDetail])
@with_names
def get_member(member_id: int, conn: Conn,
               term: Annotated[int | None, Query(description="count `stats` for this Knesset only (R2); default: every Knesset the member sat in")] = None):
    pid = person_id(conn, member_id)
    r = conn.execute(f"{MEMBER_SELECT} WHERE p.id = %s", (pid,)).fetchone()
    mandates = conn.execute("SELECT term_number AS term, lower(valid) AS valid_from, upper(valid) AS valid_to FROM mandate WHERE person_id = %s ORDER BY lower(valid)",
                            (pid,)).fetchall()
    factions = conn.execute(
        """SELECT f.knesset_faction_id, f.name_he, f.term_number, lower(fm.valid) AS valid_from, upper(fm.valid) AS valid_to
           FROM faction_membership fm JOIN faction f ON f.id = fm.faction_id WHERE fm.person_id = %s ORDER BY lower(fm.valid)""", (pid,)).fetchall()
    # one Knesset: its votes only (a vote belongs to the Knesset it was held in)
    q = {"pid": pid, "term": term}
    in_term = "AND v.term_number = %(term)s" if term else ""
    choices = {x["k"]: x["v"] for x in conn.execute(
        f"""SELECT CASE WHEN b.choice IS NOT NULL THEN b.choice WHEN b.participation = 'present_not_voting' THEN b.participation ELSE 'other' END AS k,
                   count(*) AS v FROM ballot b JOIN vote v ON v.id = b.vote_id WHERE b.person_id = %(pid)s {in_term} GROUP BY 1""", q)}
    # denominator: votes that have a roll call and fall inside one of the member's mandates
    available = conn.execute(
        f"""SELECT count(*) AS n FROM vote v WHERE EXISTS (SELECT 1 FROM ballot b WHERE b.vote_id = v.id)
              AND EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = %(pid)s AND m.valid @> v.occurred_on) {in_term}""", q).fetchone()["n"]
    cast = conn.execute(
        f"""SELECT count(*) AS n FROM ballot b JOIN vote v ON v.id = b.vote_id WHERE b.person_id = %(pid)s AND b.choice IS NOT NULL
              AND EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = b.person_id AND m.valid @> v.occurred_on) {in_term}""", q).fetchone()["n"]
    dev = conn.execute(f"""{member_votes_cte("v.term_number = %(term)s") if term else MEMBER_VOTES_CTE}
        SELECT count(*) FILTER (WHERE choice IS NOT NULL AND majority IS NOT NULL) AS comparable,
               count(*) FILTER (WHERE choice IS NOT NULL AND majority IS NOT NULL AND choice <> majority) AS deviated FROM cmp""", q).fetchone()
    # "voted with the coalition": the member's choice equals the coalition members' strict majority choice on that vote
    # (vote_bloc, from the coalition derivation); counted whatever bloc the member's own faction was in
    coal = conn.execute(
        f"""SELECT count(*) FILTER (WHERE m.cm IS NOT NULL) AS comparable, count(*) FILTER (WHERE m.cm IS NOT NULL AND b.choice = m.cm) AS with_c
            FROM ballot b JOIN vote v ON v.id = b.vote_id JOIN vote_bloc vb ON vb.vote_id = b.vote_id
            CROSS JOIN LATERAL (SELECT CASE WHEN 2 * vb.coalition_for > s THEN 'for' WHEN 2 * vb.coalition_against > s THEN 'against'
                                            WHEN 2 * vb.coalition_abstain > s THEN 'abstain' END AS cm
                                FROM (SELECT vb.coalition_for + vb.coalition_against + vb.coalition_abstain AS s) x) m
            WHERE b.person_id = %(pid)s AND b.choice IS NOT NULL {in_term}""", q).fetchone()
    bills = dict((x["role"], x["n"]) for x in conn.execute(
        f"""SELECT i.role, count(*) AS n FROM bill_initiator i JOIN bill b ON b.id = i.bill_id
            WHERE i.person_id = %(pid)s {"AND b.term_number = %(term)s" if term else ""} GROUP BY 1""", q))
    base = member_summary(r)
    return {
        "data": MemberDetail(
            **base.model_dump(),
            posts=member_posts(conn, pid, term) if term else [],
            mandates=mandates,
            factions=[MembershipOut(faction=faction_ref(f["knesset_faction_id"], f["name_he"], f["term_number"]),
                                    valid_from=f["valid_from"], valid_to=f["valid_to"]) for f in factions],
            stats=MemberStats(participation=rate(cast, available), choices=choices,
                              deviation_from_faction=rate(dev["deviated"], dev["comparable"]),
                              with_coalition=rate(coal["with_c"], coal["comparable"]),
                              bills_initiated=bills.get("initiator", 0), bills_joined=bills.get("joined", 0)),
            stats_term=term,
        ),
        "meta": Meta(filters={"id": member_id, "term": term}, note=(
            "participation = votes cast (for/against/abstain) / roll-call votes held while the member had a mandate; "
            "it is not attendance. deviation = cast votes differing from the strict majority of the other faction members "
            f"who voted (at least {MIN_COLLEAGUES}); it is not evidence of breaking discipline.")),
    }


# KNS_Position IDs of government posts; 59 is the feminine form of both a minister and a deputy (told apart by the title)
_POST_KIND = {45: "prime_minister", 39: "minister", 57: "minister", 40: "deputy_minister"}


def member_posts(conn, pid, term: int) -> list[GovernmentPost]:
    """The member's government posts that overlap the Knesset's dates, oldest first; rows with the same title that
    touch or overlap (the source repeats a post per government and per position code) are merged into one."""
    rows = conn.execute(
        """SELECT gp.government_number, gp.position_id, gp.duty_he, gp.ministry_he, lower(gp.valid) AS valid_from, upper(gp.valid) AS valid_to
           FROM gov_position gp JOIN knesset_term kt ON kt.number = %(term)s
           WHERE gp.person_id = %(pid)s AND gp.valid && daterange(kt.started_on, kt.ended_on)
           ORDER BY lower(gp.valid), gp.government_number""", {"pid": pid, "term": term}).fetchall()
    posts: list[GovernmentPost] = []
    for r in rows:
        duty = (r["duty_he"] or "").strip() or None
        # the title decides first: a prime minister is also listed under the minister code with the same title
        kind = ("prime_minister" if duty == "ראש הממשלה" else _POST_KIND.get(r["position_id"])
                or ("deputy_minister" if r["position_id"] == 59 and (duty or "").startswith("סג") else "minister" if r["position_id"] == 59 else "other"))
        same = next((p for p in posts if (p.duty_he, p.ministry_he) == (duty, r["ministry_he"])
                     and (p.valid_to is None or p.valid_to >= r["valid_from"])), None)
        if same:
            if same.valid_to is not None and (r["valid_to"] is None or r["valid_to"] > same.valid_to):
                same.valid_to = r["valid_to"]
        else:
            posts.append(GovernmentPost(government=r["government_number"], kind=kind, duty_he=duty, ministry_he=r["ministry_he"],
                                        valid_from=r["valid_from"], valid_to=r["valid_to"]))
    return posts


# The votes of a Knesset a reader asks about first: final votes on a bill where the coalition and the opposition
# majorities differed, or - held with no government (a new Knesset) - where factions were on opposite sides.
KEY_VOTE = """coalesce(k.stage, v.stage) = 'third' AND coalesce(v.derived_motion, k.motion_type, v.motion_type) = 'adopt_bill'
              AND (vb.contested OR (vb.vote_id IS NULL AND vf.opposed))"""


@router.get("/members/{member_id}/key-votes", response_model=One[MemberKeyVotes])
@with_names
def member_key_votes(member_id: int, conn: Conn, term: Annotated[int | None, Query(description="the Knesset; default: the member's latest")] = None,
                     limit: Annotated[int, Query(ge=1, le=30)] = 6):
    """How the member voted in the contested final votes of a Knesset held during their mandate: counts over all of
    them and the latest ones. Unlike /votes, a vote with no record of the member is counted and listed too, as
    participation "no_record": on the votes that decided a law, not having voted is part of the answer. No record is
    not an abstention and not an absence (the roll call lists only those who voted or were present). The faction is
    the one on the vote date."""
    pid = person_id(conn, member_id)
    if term is None:
        term = conn.execute("SELECT max(term_number) AS t FROM mandate WHERE person_id = %s", (pid,)).fetchone()["t"]
    if term is None:
        raise HTTPException(404, "the member has no mandate")
    counts = {x["k"]: x["n"] for x in conn.execute(
        f"""SELECT CASE WHEN b.vote_id IS NULL THEN 'no_record' WHEN b.choice IS NOT NULL THEN b.choice
                        WHEN b.participation = 'present_not_voting' THEN b.participation ELSE 'other' END AS k, count(*) AS n
            FROM vote v LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
            LEFT JOIN vote_bloc vb ON vb.vote_id = v.id LEFT JOIN vote_factions vf ON vf.vote_id = v.id
            LEFT JOIN ballot b ON b.vote_id = v.id AND b.person_id = %(pid)s
            WHERE v.term_number = %(term)s AND {KEY_VOTE}
              AND EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = %(pid)s AND m.valid @> v.occurred_on)
            GROUP BY 1""", {"pid": pid, "term": term})}
    rows = conn.execute(
        f"""SELECT v.knesset_vote_id AS vid, b.choice, coalesce(b.participation, 'no_record') AS participation, o.f, o.a, o.ab,
                   f.knesset_faction_id, f.name_he AS faction_name, f.term_number AS faction_term
            FROM vote v LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
            LEFT JOIN vote_bloc vb ON vb.vote_id = v.id LEFT JOIN vote_factions vf ON vf.vote_id = v.id
            LEFT JOIN ballot b ON b.vote_id = v.id AND b.person_id = %(pid)s
            LEFT JOIN faction f ON f.id = coalesce(b.faction_id, (SELECT fm.faction_id FROM faction_membership fm
                                                                    WHERE fm.person_id = %(pid)s AND fm.valid @> v.occurred_on LIMIT 1))
            LEFT JOIN LATERAL (SELECT count(*) FILTER (WHERE x.choice = 'for') f, count(*) FILTER (WHERE x.choice = 'against') a,
                                      count(*) FILTER (WHERE x.choice = 'abstain') ab
                               FROM ballot x WHERE x.vote_id = v.id AND x.faction_id = f.id AND x.person_id <> %(pid)s) o ON true
            WHERE v.term_number = %(term)s AND {KEY_VOTE}
              AND EXISTS (SELECT 1 FROM mandate m WHERE m.person_id = %(pid)s AND m.valid @> v.occurred_on)
            ORDER BY v.occurred_on DESC, v.knesset_vote_id DESC LIMIT %(limit)s""", {"pid": pid, "term": term, "limit": limit}).fetchall()
    summaries = {s["id"]: vote_summary(s) for s in conn.execute(f"{VOTE_SELECT} WHERE v.knesset_vote_id = ANY(%s)", ([r["vid"] for r in rows],))}
    data = []
    for r in rows:
        cast = (r["f"] or 0) + (r["a"] or 0) + (r["ab"] or 0)
        maj = None if cast < MIN_COLLEAGUES else majority_of(r["f"], r["a"], r["ab"])
        data.append(MemberVote(
            vote=summaries[r["vid"]], choice=r["choice"], participation=r["participation"],
            faction=faction_ref(r["knesset_faction_id"], r["faction_name"], r["faction_term"]),
            faction_majority="none" if maj is None else maj,
            deviates=None if r["choice"] is None or maj in (None, "mixed", "none") else r["choice"] != maj))
    return {"data": MemberKeyVotes(term=term, total=sum(counts.values()), counts=counts, votes=data),
            "meta": Meta(filters={"id": member_id, "term": term}, note=(
                "Final votes on a bill where the coalition and opposition majorities differed (with no government on the vote date: where "
                "factions were on opposite sides), held during the member's mandate. 'no_record': the roll call has no record of the member."))}


@router.get("/members/{member_id}/votes", response_model=Page[MemberVote])
@with_names
def member_votes(member_id: int, conn: Conn, date_from: dt.date | None = None, date_to: dt.date | None = None,
                 stage: Annotated[list[Stage] | None, Query()] = None, motion_type: Annotated[list[MotionType] | None, Query()] = None,
                 deviated: bool = False, topic: Annotated[str | None, Query(description="topic slug of a bill the vote is about")] = None,
                 term: Annotated[int | None, Query(description="votes of this Knesset only")] = None,
                 limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None):
    pid = person_id(conn, member_id)
    where, params = ["true"], {"pid": pid, "limit": limit + 1}   # vote filters, applied inside the CTE
    if term:
        where.append("v.term_number = %(term)s"); params["term"] = term
    if topic:
        where.append("""EXISTS (SELECT 1 FROM vote_subject s JOIN bill_topic bt ON bt.bill_id = s.bill_id JOIN topic t ON t.id = bt.topic_id
                                WHERE s.vote_id = v.id AND t.slug = %(topic)s AND bt.review_state <> 'rejected')"""); params["topic"] = topic
    if date_from:
        where.append("v.occurred_on >= %(date_from)s"); params["date_from"] = date_from
    if date_to:
        where.append("v.occurred_on <= %(date_to)s"); params["date_to"] = date_to
    if stage:
        where.append("coalesce(k.stage, v.stage) = ANY(%(stage)s)"); params["stage"] = stage
    if motion_type:
        where.append("coalesce(v.derived_motion, k.motion_type, v.motion_type) = ANY(%(motion)s)"); params["motion"] = motion_type
    if cursor:
        c_on, c_id = decode_cursor(cursor)
        where.append("(v.occurred_on, v.knesset_vote_id) < (%(c_on)s::date, %(c_id)s)"); params.update(c_on=c_on, c_id=c_id)
    after = "cmp.choice IS NOT NULL AND cmp.majority IS NOT NULL AND cmp.choice <> cmp.majority" if deviated else "true"
    rows = conn.execute(f"""{member_votes_cte(' AND '.join(where))}
        SELECT v.knesset_vote_id AS vid, v.occurred_on, cmp.choice, cmp.participation, cmp.f, cmp.a, cmp.ab, cmp.majority,
               f.knesset_faction_id, f.name_he AS faction_name, f.term_number AS faction_term
        FROM cmp JOIN vote v ON v.id = cmp.vote_id
        LEFT JOIN faction f ON f.id = cmp.faction_id
        WHERE {after} ORDER BY v.occurred_on DESC, v.knesset_vote_id DESC LIMIT %(limit)s""", params).fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    summaries = {s["id"]: vote_summary(s) for s in conn.execute(f"{VOTE_SELECT} WHERE v.knesset_vote_id = ANY(%s)", ([r["vid"] for r in rows],))}
    attach_sides(conn, list(summaries.values()))
    speeches = member_speeches(conn, pid, list(summaries.values()))
    data = [MemberVote(
        vote=summaries[r["vid"]], choice=r["choice"], participation=r["participation"],
        faction=faction_ref(r["knesset_faction_id"], r["faction_name"], r["faction_term"]),
        faction_majority=r["majority"] or ("none" if r["f"] is None or (r["f"] + r["a"] + r["ab"]) < MIN_COLLEAGUES else "mixed"),
        deviates=None if r["choice"] is None or r["majority"] is None else r["choice"] != r["majority"],
        speeches=speeches.get(r["vid"]),
    ) for r in rows]
    return {"data": data, "meta": Meta(filters={"id": member_id, "deviated": deviated, "stage": stage, "motion_type": motion_type, "topic": topic, "term": term}),
            "next_cursor": encode_cursor(rows[-1]["occurred_on"], rows[-1]["vid"]) if more else None}


def member_speeches(conn, pid, votes: list[VoteSummary]) -> dict[int, int]:
    """Vote id -> the member's speeches in the plenum debate on the vote's bill (0: did not speak), for final votes on
    bills with a debate summary."""
    bills = {b.id: v.id for v in votes for b in v.bills if b.sides is not None and b.sides.speakers is not None}
    if not bills:
        return {}
    out: dict[int, int] = {}
    for r in conn.execute(
        """SELECT b.knesset_bill_id AS id, coalesce(sum(s.speeches), 0) AS n FROM bill b
           LEFT JOIN bill_debate_speaker s ON s.bill_id = b.id AND s.person_id = %s
           WHERE b.knesset_bill_id = ANY(%s) GROUP BY 1""", (pid, list(bills))):
        out[bills[r["id"]]] = max(out.get(bills[r["id"]], 0), r["n"])
    return out


# -- compare (U7) -------------------------------------------------------------------------------------

class CompareSide(BaseModel):
    """What one side did on a vote where the two differed: a member's choice, or a faction's majority."""
    choice: str


class CompareDiff(BaseModel):
    vote: VoteSummary
    a: CompareSide
    b: CompareSide


class Comparison(BaseModel):
    agreement: Rate              # same choice (members) or same strict majority (factions) / votes where both took a side
    differences: list[CompareDiff]   # most recent first, paginated independently of the agreement rate
    differences_total: int
    differences_offset: int
    next_cursor: str | None
    stage: list[str]
    motion_type: list[str]


DIFF_LIMIT = 100
# The /votes "contested" view on comparisons too: the coalition and opposition majorities differed, at least min_cast cast.
COMPARE_FILTERS = """
             AND (%(term)s::int IS NULL OR v.term_number = %(term)s::int)
             AND (NOT %(contested)s OR EXISTS (SELECT 1 FROM vote_bloc vb WHERE vb.vote_id = v.id AND vb.contested))
             AND (%(min_cast)s::int IS NULL OR (SELECT count(*) FROM ballot z WHERE z.vote_id = v.id
                                                AND z.choice IN ('for', 'against', 'abstain')) >= %(min_cast)s::int)"""
Contested = Annotated[bool, Query(description="only votes where the coalition and opposition majorities differed")]
MinCast = Annotated[int | None, Query(ge=0, le=120, description="at least this many for/against/abstain records")]


def _compare(conn, rows: list[dict], stage: list[str], motion: list[str], limit: int = DIFF_LIMIT,
             cursor: str | None = None) -> Comparison:
    """rows: vote id, occurred_on, a, b (choices, None when that side took no side)."""
    both = [r for r in rows if r["a"] and r["b"]]
    all_diffs = [r for r in both if r["a"] != r["b"]]
    remaining = all_diffs
    if cursor:
        try:
            on, vid = decode_cursor(cursor)
            if not isinstance(on, str) or type(vid) is not int or vid <= 0:
                raise ValueError
            key = (dt.date.fromisoformat(on), vid)
        except (ValueError, TypeError):
            raise HTTPException(400, "invalid comparison cursor") from None
        remaining = [r for r in all_diffs if (r["occurred_on"], r["vid"]) < key]
    diffs = remaining[:limit]
    summaries = {s["id"]: vote_summary(s) for s in conn.execute(f"{VOTE_SELECT} WHERE v.knesset_vote_id = ANY(%s)", ([r["vid"] for r in diffs],))} if diffs else {}
    attach_sides(conn, list(summaries.values()))  # final votes: the debate in brief, as on vote cards
    attach_about(conn, list(summaries.values()))  # what each law does, at every reading listed
    return Comparison(agreement=rate(len(both) - len(all_diffs), len(both)),
                      differences=[CompareDiff(vote=summaries[r["vid"]], a=CompareSide(choice=r["a"]), b=CompareSide(choice=r["b"])) for r in diffs],
                      differences_total=len(all_diffs), differences_offset=len(all_diffs) - len(remaining),
                      next_cursor=encode_cursor(diffs[-1]["occurred_on"], diffs[-1]["vid"]) if len(remaining) > limit else None,
                      stage=stage, motion_type=motion)


@router.get("/compare/members", response_model=One[Comparison])
@with_names
def compare_members(conn: Conn, a: int, b: int, stage: Annotated[list[Stage] | None, Query()] = None,
                    motion_type: Annotated[list[MotionType] | None, Query()] = None,
                    contested: Contested = False, min_cast: MinCast = None, term: int | None = None,
                    limit: Annotated[int, Query(ge=1, le=100)] = DIFF_LIMIT, cursor: str | None = None):
    """Two MKs on the votes both cast: agreement rate and the votes where they chose differently.
    Default scope: votes on bills as a whole, no-confidence motions and votes installing a government, any stage."""
    pa, pb = person_id(conn, a), person_id(conn, b)
    stages, motions = stage or [], motion_type or MAIN_MOTIONS
    rows = conn.execute(
        f"""SELECT v.knesset_vote_id AS vid, v.occurred_on, x.choice AS a, y.choice AS b
           FROM ballot x JOIN ballot y ON y.vote_id = x.vote_id AND y.person_id = %(pb)s JOIN vote v ON v.id = x.vote_id
           LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
           WHERE x.person_id = %(pa)s AND x.choice IS NOT NULL AND y.choice IS NOT NULL
             AND (%(nostage)s OR coalesce(k.stage, v.stage) = ANY(%(stages)s)) AND coalesce(v.derived_motion, k.motion_type, v.motion_type) = ANY(%(motions)s)
             {COMPARE_FILTERS}
           ORDER BY v.occurred_on DESC, v.knesset_vote_id DESC""",
        {"pa": pa, "pb": pb, "stages": stages, "nostage": not stages, "motions": motions, "contested": contested, "min_cast": min_cast, "term": term}).fetchall()
    filters = {"a": a, "b": b, "stage": stages, "motion_type": motions, "contested": contested, "min_cast": min_cast, "term": term}
    return {"data": _compare(conn, rows, stages, motions, limit, cursor), "meta": Meta(filters=filters, note=(
        "agreement = votes where both chose the same of for/against/abstain / votes where both cast a vote."))}


@router.get("/compare/factions", response_model=One[Comparison])
@with_names
def compare_factions(conn: Conn, a: int, b: int, stage: Annotated[list[Stage] | None, Query()] = None,
                     motion_type: Annotated[list[MotionType] | None, Query()] = None,
                     contested: Contested = False, min_cast: MinCast = None, term: int | None = None,
                     limit: Annotated[int, Query(ge=1, le=100)] = DIFF_LIMIT, cursor: str | None = None):
    """Two factions on the votes where each had a strict majority among its casting members: agreement rate and the
    votes where the majorities differed. Default scope: votes on bills as a whole, no-confidence motions and votes
    installing a government."""
    fa, fb = faction_pk(conn, a)["pk"], faction_pk(conn, b)["pk"]
    stages, motions = stage or [], motion_type or MAIN_MOTIONS
    rows = conn.execute(
        f"""WITH per AS (
               SELECT vote_id, faction_id, count(*) FILTER (WHERE choice = 'for') f, count(*) FILTER (WHERE choice = 'against') a,
                      count(*) FILTER (WHERE choice = 'abstain') ab
               FROM ballot WHERE faction_id IN (%(fa)s, %(fb)s) AND choice IS NOT NULL GROUP BY 1, 2),
           maj AS (
               SELECT vote_id, faction_id, CASE WHEN f + a + ab < {MIN_COLLEAGUES} THEN NULL WHEN 2 * f > f + a + ab THEN 'for'
                                               WHEN 2 * a > f + a + ab THEN 'against' WHEN 2 * ab > f + a + ab THEN 'abstain' END AS m
               FROM per)
           SELECT v.knesset_vote_id AS vid, v.occurred_on, x.m AS a, y.m AS b
           FROM maj x JOIN maj y ON y.vote_id = x.vote_id AND y.faction_id = %(fb)s JOIN vote v ON v.id = x.vote_id
           LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
           WHERE x.faction_id = %(fa)s AND x.m IS NOT NULL AND y.m IS NOT NULL
             AND (%(nostage)s OR coalesce(k.stage, v.stage) = ANY(%(stages)s)) AND coalesce(v.derived_motion, k.motion_type, v.motion_type) = ANY(%(motions)s)
             {COMPARE_FILTERS}
           ORDER BY v.occurred_on DESC, v.knesset_vote_id DESC""",
        {"fa": fa, "fb": fb, "stages": stages, "nostage": not stages, "motions": motions, "contested": contested, "min_cast": min_cast, "term": term}).fetchall()
    filters = {"a": a, "b": b, "stage": stages, "motion_type": motions, "contested": contested, "min_cast": min_cast, "term": term}
    return {"data": _compare(conn, rows, stages, motions, limit, cursor), "meta": Meta(filters=filters, note=(
        f"agreement = votes where both factions' casting members (at least {MIN_COLLEAGUES}) had the same strict majority / "
        "votes where both had one."))}


# -- factions ----------------------------------------------------------------------------------------

FACTION_SELECT = """
    SELECT f.id AS pk, f.knesset_faction_id AS id, f.name_he, f.term_number AS term, lower(f.valid) AS valid_from, upper(f.valid) AS valid_to,
           (SELECT fl.name FROM faction_label fl WHERE fl.faction_id = f.id AND fl.language = 'ru') AS name_ru,
           (SELECT count(DISTINCT fm.person_id) FROM faction_membership fm WHERE fm.faction_id = f.id) AS members_ever,
           (SELECT count(*) FROM ballot b WHERE b.faction_id = f.id) AS records,
           (SELECT coalesce(json_agg(json_build_object('slug', p.slug, 'name_he', p.name_he, 'name_ru', p.name_ru, 'name_en', p.name_en, 'name_ar', p.name_ar) ORDER BY p.sort), '[]')
              FROM party_faction pf JOIN party p ON p.slug = pf.party_slug WHERE pf.faction_id = f.id) AS parties,
           (SELECT a.role FROM faction_alignment a WHERE a.faction_id = f.id
              AND a.valid @> least(coalesce(upper(f.valid) - 1, current_date), current_date)) AS alignment_last
    FROM faction f"""


def faction_summary(r: dict, moves: dict | None = None) -> FactionSummary:
    m = (moves or {}).get(r["pk"], {})
    return FactionSummary(id=r["id"], name_he=r["name_he"].strip(), term=r["term"], valid=Interval(valid_from=r["valid_from"], valid_to=r["valid_to"]),
                          members_ever=r["members_ever"], roll_call_records=r["records"],
                          parties=[PartyRef(**p) for p in r["parties"]], alignment_last=r["alignment_last"],
                          continued_as=m.get("as", []), continued_from=m.get("from", []))


def faction_moves(conn, pks: list) -> dict:
    """{pk: {"as": [FactionMove], "from": [FactionMove]}}: members whose membership ended on the faction's last day and
    who started in another faction of the same Knesset that day, and the reverse for its first day. From
    faction_membership only (KNS_PersonToPosition), so a split or rename shows without any curated list."""
    out: dict = {}
    for r in conn.execute(
        """WITH moves AS (
               SELECT a.faction_id AS old, b.faction_id AS new, upper(a.valid) AS d, count(DISTINCT a.person_id) AS members
               FROM faction_membership a JOIN faction_membership b ON b.person_id = a.person_id AND lower(b.valid) = upper(a.valid)
               JOIN faction fo ON fo.id = a.faction_id JOIN faction fn ON fn.id = b.faction_id
               WHERE fn.term_number = fo.term_number AND fn.id <> fo.id GROUP BY 1, 2, 3),
           edges AS (
               SELECT m.*, fo.knesset_faction_id AS old_id, fo.name_he AS old_name, fn.knesset_faction_id AS new_id,
                      fn.name_he AS new_name, fo.term_number AS term, upper(fo.valid) = m.d AS old_ended, lower(fn.valid) = m.d AS new_started,
                      coalesce(upper(fo.valid) = m.d AND lower(fn.valid) = m.d, false)  -- a still-open faction: not renamed
                      AND NOT EXISTS (SELECT 1 FROM moves x WHERE x.old = m.old AND x.d = m.d AND x.new <> m.new)
                      AND NOT EXISTS (SELECT 1 FROM moves x WHERE x.new = m.new AND x.d = m.d AND x.old <> m.old) AS renamed
               FROM moves m JOIN faction fo ON fo.id = m.old JOIN faction fn ON fn.id = m.new)
           SELECT old AS pk, 'as' AS dir, new_id AS id, new_name AS name_he, term, d AS on, members, renamed
           FROM edges WHERE old = ANY(%(pks)s) AND old_ended
           UNION ALL
           SELECT new, 'from', old_id, old_name, term, d, members, renamed
           FROM edges WHERE new = ANY(%(pks)s) AND new_started
           ORDER BY members DESC""", {"pks": pks}):
        out.setdefault(r["pk"], {}).setdefault(r["dir"], []).append(
            FactionMove(id=r["id"], name_he=r["name_he"].strip(), term=r["term"], members=r["members"], on=r["on"], renamed=r["renamed"]))
    return out


@router.get("/factions", response_model=Page[FactionSummary])
@with_names
def list_factions(conn: Conn, term: int | None = None):
    """Factions with at least one roll-call record, and the newest Knesset's factions before its first vote; by default
    of the newest term that has any of these."""
    if term is None:
        term = conn.execute(f"SELECT max(f.term_number) AS t FROM faction f WHERE {LISTED_FACTION}").fetchone()["t"]
    rows = conn.execute(f"{FACTION_SELECT} WHERE f.term_number = %s AND {LISTED_FACTION} ORDER BY records DESC, members_ever DESC",
                        (term,)).fetchall()
    moves = faction_moves(conn, [r["pk"] for r in rows])
    return {"data": [faction_summary(r, moves) for r in rows], "meta": Meta(filters={"term": term})}


def faction_pk(conn, knesset_id: int):
    row = conn.execute(f"{FACTION_SELECT} WHERE f.knesset_faction_id = %s", (knesset_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "faction not found")
    return row


@router.get("/factions/{faction_id}", response_model=One[FactionDetail])
@with_names
def get_faction(faction_id: int, conn: Conn):
    r = faction_pk(conn, faction_id)
    members = conn.execute(
        """SELECT p.knesset_person_id, p.first_name_he || ' ' || p.last_name_he AS name_he, lower(fm.valid) AS valid_from, upper(fm.valid) AS valid_to
           FROM faction_membership fm JOIN person p ON p.id = fm.person_id WHERE fm.faction_id = %s
           ORDER BY upper(fm.valid) IS NOT NULL, p.last_name_he, lower(fm.valid)""", (r["pk"],)).fetchall()
    s = conn.execute(
        """WITH per_vote AS (
               SELECT vote_id, count(*) FILTER (WHERE choice = 'for') f, count(*) FILTER (WHERE choice = 'against') a,
                      count(*) FILTER (WHERE choice = 'abstain') ab
               FROM ballot WHERE faction_id = %s GROUP BY vote_id)
           SELECT count(*) AS votes, coalesce(sum(greatest(f, a, ab)), 0) AS with_plurality, coalesce(sum(f + a + ab), 0) AS cast_total,
                  count(*) FILTER (WHERE f + a + ab >= 2) AS multi, count(*) FILTER (WHERE f + a + ab >= 2 AND greatest(f, a, ab) = f + a + ab) AS unanimous
           FROM per_vote""", (r["pk"],)).fetchone()
    fref = FactionRef(id=r["id"], name_he=r["name_he"].strip(), term=r["term"])
    return {
        "data": FactionDetail(
            **faction_summary(r, faction_moves(conn, [r["pk"]])).model_dump(),
            members=[FactionMember(person_id=m["knesset_person_id"], name_he=m["name_he"], faction=fref,
                                   valid_from=m["valid_from"], valid_to=m["valid_to"]) for m in members],
            stats=FactionStats(votes_with_members=s["votes"], cohesion=rate(s["with_plurality"], s["cast_total"]),
                               unanimous_votes=rate(s["unanimous"], s["multi"])),
            alignment=[AlignmentOut(**a) for a in conn.execute(
                """SELECT government_number AS government, role, origin, evidence, lower(valid) AS valid_from, upper(valid) AS valid_to
                   FROM faction_alignment WHERE faction_id = %s ORDER BY lower(valid)""", (r["pk"],))],
        ),
        "meta": Meta(filters={"id": faction_id}, note=(
            "cohesion = members casting the faction's most common choice / members casting, summed over votes. "
            "unanimous = votes where every casting member chose the same / votes with at least two casting members.")),
    }


@router.get("/factions/{faction_id}/votes", response_model=Page[FactionVote])
@with_names
def faction_votes(faction_id: int, conn: Conn, stage: Annotated[list[Stage] | None, Query()] = None,
                  motion_type: Annotated[list[MotionType] | None, Query()] = None, split_only: bool = False,
                  contested: Annotated[bool, Query(description="only votes where the coalition and opposition majorities differed")] = False,
                  factions_opposed: Annotated[bool, Query(description="only votes where some factions' majorities voted for and others' against")] = False,
                  min_cast: Annotated[int | None, Query(ge=0, le=120, description="at least this many for/against/abstain records in the plenum")] = None,
                  limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None):
    r = faction_pk(conn, faction_id)
    where, params = ["true"], {"fid": r["pk"], "limit": limit + 1}   # vote filters, applied inside the CTE (see member_votes_cte)
    if stage:
        where.append("coalesce(k.stage, v.stage) = ANY(%(stage)s)"); params["stage"] = stage
    if motion_type:
        where.append("coalesce(v.derived_motion, k.motion_type, v.motion_type) = ANY(%(motion)s)"); params["motion"] = motion_type
    if cursor:
        c_on, c_id = decode_cursor(cursor)
        where.append("(v.occurred_on, v.knesset_vote_id) < (%(c_on)s::date, %(c_id)s)"); params.update(c_on=c_on, c_id=c_id)
    # per vote, not per ballot: checked on the faction's votes after grouping
    after = ["greatest(c.f, c.a, c.ab) < c.f + c.a + c.ab"] if split_only else ["true"]
    if contested:
        after.append("EXISTS (SELECT 1 FROM vote_bloc vb WHERE vb.vote_id = v.id AND vb.contested)")
    if factions_opposed:
        after.append("EXISTS (SELECT 1 FROM vote_factions vf WHERE vf.vote_id = v.id AND vf.opposed)")
    if min_cast is not None:
        after.append("(SELECT count(*) FROM ballot x WHERE x.vote_id = v.id AND x.choice IS NOT NULL) >= %(min_cast)s"); params["min_cast"] = min_cast
    rows = conn.execute(f"""
        WITH c AS MATERIALIZED (
            SELECT b.vote_id, count(*) FILTER (WHERE b.choice = 'for') f, count(*) FILTER (WHERE b.choice = 'against') a,
                   count(*) FILTER (WHERE b.choice = 'abstain') ab, count(*) FILTER (WHERE b.participation = 'present_not_voting') p,
                   count(*) n
            FROM ballot b JOIN vote v ON v.id = b.vote_id LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
            WHERE b.faction_id = %(fid)s AND {' AND '.join(where)} GROUP BY b.vote_id)
        SELECT v.knesset_vote_id AS vid, v.occurred_on, c.f, c.a, c.ab, c.p, c.n FROM c JOIN vote v ON v.id = c.vote_id
        WHERE {' AND '.join(after)} ORDER BY v.occurred_on DESC, v.knesset_vote_id DESC LIMIT %(limit)s""", params).fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    summaries = {s["id"]: vote_summary(s) for s in conn.execute(f"{VOTE_SELECT} WHERE v.knesset_vote_id = ANY(%s)", ([x["vid"] for x in rows],))}
    data = [FactionVote(vote=summaries[x["vid"]], majority=majority_of(x["f"], x["a"], x["ab"]),
                        faction_counts={"for": x["f"], "against": x["a"], "abstain": x["ab"], "present_not_voting": x["p"], "total_records": x["n"]})
            for x in rows]
    attach_sides(conn, [x.vote for x in data])
    return {"data": data, "meta": Meta(filters={"id": faction_id, "split_only": split_only, "contested": contested,
                                             "factions_opposed": factions_opposed, "min_cast": min_cast}),
            "next_cursor": encode_cursor(rows[-1]["occurred_on"], rows[-1]["vid"]) if more else None}


# -- bills -------------------------------------------------------------------------------------------

BILL_STATUS: dict[str, dict[str, str]] = load_bill_statuses()   # Hebrew label → {en, ru, ar}


def bill_select(where: str) -> str:
    """Compute histories only for matching bills. Rank valid final adoption motions first
    in reverse timeline order. Other third readings establish the stage alone.
    """
    return f"""
    WITH matching AS MATERIALIZED (
        SELECT b.id AS pk, b.knesset_bill_id AS id, b.title_he, b.term_number AS term, b.origin_type AS origin,
               b.status_id, b.summary_he, b.published_on
        FROM bill b WHERE {where}
    ), history AS (
        SELECT vs.bill_id, count(*) AS votes, max(v.occurred_on) AS last_vote_on
        FROM matching m JOIN vote_subject vs ON vs.bill_id = m.pk JOIN vote v ON v.id = vs.vote_id
        GROUP BY vs.bill_id
    ), third_reading AS (
        SELECT DISTINCT ON (vs.bill_id) vs.bill_id, v.status = 'valid' AND {FINAL_VOTE} AS adoption,
               o.is_accepted AS official,
               (SELECT {VOTE_DECISION} FROM (
                    SELECT {FOR_AGAINST} FROM ballot b WHERE b.vote_id = v.id AND o.vote_id IS NULL
                ) c) AS accepted
        FROM matching m JOIN vote_subject vs ON vs.bill_id = m.pk JOIN vote v ON v.id = vs.vote_id
        LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
        LEFT JOIN vote_result_official o ON o.vote_id = v.id
        WHERE coalesce(k.stage, v.stage) = 'third'
        ORDER BY vs.bill_id, adoption DESC NULLS LAST, v.occurred_on DESC,
                 (v.occurred_basis IS NOT DISTINCT FROM 'sitting_order') DESC, v.ordinal DESC NULLS FIRST, v.knesset_vote_id DESC
    )
    SELECT b.*, s.label_he AS status_he, coalesce(h.votes, 0) AS votes, h.last_vote_on, t.bill_id IS NOT NULL AS third,
           CASE WHEN t.adoption THEN t.accepted END AS third_reading_accepted,
           CASE WHEN t.adoption AND t.official THEN 'official'
                WHEN t.adoption AND t.accepted THEN 'derived'
                -- Status 118 confirms passage on a show of hands. With a contrary inferred vote,
                -- require publication as law as well (2019559, 2024342). Never override an official decision.
                WHEN t.adoption AND t.official IS NULL AND b.status_id = 118
                     AND (t.accepted IS NULL OR b.published_on IS NOT NULL) THEN 'bill_status'
           END AS passage_source
    FROM matching b LEFT JOIN bill_status s ON s.knesset_status_id = b.status_id
    LEFT JOIN history h ON h.bill_id = b.pk LEFT JOIN third_reading t ON t.bill_id = b.pk"""


def attach_bill_sides(conn, bills: list[BillSummary]) -> None:
    found = debate_sides(conn, [b.id for b in bills]) if bills else {}
    for b in bills:
        b.sides = found.get(b.id)


def bill_summary(r: dict) -> BillSummary:
    status = BILL_STATUS.get((r["status_he"] or "").strip(), {})
    return BillSummary(id=r["id"], title_he=r["title_he"], term=r["term"], origin=r["origin"], status_he=r["status_he"],
                       status_en=status.get("en"), status_ru=status.get("ru"), status_ar=status.get("ar"),
                       votes=r["votes"], last_vote_on=r["last_vote_on"], reached_third_reading=r["third"], third_reading_accepted=r["third_reading_accepted"],
                       passed_third_reading=r["passage_source"] is not None, passage_source=r["passage_source"], source_url=BILL_URL.format(r["id"]))


@router.get("/bills", response_model=Page[BillSummary])
@with_names
def list_bills(conn: Conn, q: Annotated[str | None, Query(min_length=2)] = None, term: int | None = None,
               third_reading: Annotated[bool | None, Query(description="Reached a third reading, regardless of outcome")] = None,
               passed: Annotated[bool | None, Query(description="Passed third reading by vote or confirmed bill status. False includes unknown and earlier stages.")] = None,
               topic: str | None = None,
               limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None):
    """Bills that were voted on in the plenum; newest vote first."""
    where, params = ["EXISTS (SELECT 1 FROM vote_subject vs WHERE vs.bill_id = b.id)"], {"limit": limit + 1}
    qraw = (q or "").strip().lstrip("פP/-")   # a bill number, with or without the private-bill prefix
    if q and not qraw.isdigit() and (translated := translated_title_match(conn, q)):   # Russian, English, Arabic: the translated titles
        where.append(translated[0])
        params.update(translated[1])
    elif q:
        where.append("(b.title_he ILIKE %(q)s OR b.knesset_bill_id::text = %(qraw)s OR b.private_number::text = %(qraw)s)")
        params.update(q=f"%{q}%", qraw=qraw)
    if term:
        where.append("b.term_number = %(term)s"); params["term"] = term
    if topic:
        where.append("""EXISTS (SELECT 1 FROM bill_topic bt JOIN topic t ON t.id = bt.topic_id
                                WHERE bt.bill_id = b.id AND t.slug = %(topic)s AND bt.review_state <> 'rejected')"""); params["topic"] = topic
    inner = bill_select(" AND ".join(where))
    outer = ["true"]
    if third_reading is not None:
        outer.append("third = %(third)s"); params["third"] = third_reading
    if passed is not None:
        outer.append("(passage_source IS NOT NULL) = %(passed)s"); params["passed"] = passed
    if cursor:
        c_on, c_id = decode_cursor(cursor)
        outer.append("(last_vote_on, id) < (%(c_on)s::date, %(c_id)s)"); params.update(c_on=c_on, c_id=c_id)
    rows = conn.execute(f"SELECT * FROM ({inner}) x WHERE {' AND '.join(outer)} ORDER BY last_vote_on DESC, id DESC LIMIT %(limit)s", params).fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    data = [bill_summary(r) for r in rows]
    attach_bill_sides(conn, data)
    return {"data": data, "meta": Meta(filters={"q": q, "term": term, "third_reading": third_reading, "passed": passed, "topic": topic}),
            "next_cursor": encode_cursor(rows[-1]["last_vote_on"], rows[-1]["id"]) if more else None}


@router.get("/bills/{bill_id}", response_model=One[BillDetail])
@with_names
def get_bill(bill_id: int, conn: Conn):
    r = conn.execute(bill_select("b.knesset_bill_id = %s"), (bill_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "bill not found")
    initiators = conn.execute(
        """SELECT p.knesset_person_id AS person_id, p.first_name_he || ' ' || p.last_name_he AS name_he, i.role
           FROM bill_initiator i JOIN person p ON p.id = i.person_id WHERE i.bill_id = %s ORDER BY i.role, i.ordinal NULLS LAST""", (r["pk"],)).fetchall()
    related = conn.execute(
        """SELECT b2.knesset_bill_id AS id, b2.title_he FROM bill_relation br
           JOIN bill b2 ON b2.id = CASE WHEN br.from_bill_id = %(b)s THEN br.to_bill_id ELSE br.from_bill_id END
           WHERE %(b)s IN (br.from_bill_id, br.to_bill_id)""", {"b": r["pk"]}).fetchall()
    # a final reading moved to the day of its second reading (hkv.ingest.dates) comes after it, whatever its ordinal
    timeline = conn.execute(
        f"""{VOTE_SELECT} WHERE EXISTS (SELECT 1 FROM vote_subject vs WHERE vs.vote_id = v.id AND vs.bill_id = %s)
            ORDER BY v.occurred_on, v.occurred_basis IS NOT DISTINCT FROM 'sitting_order', v.ordinal NULLS LAST, v.knesset_vote_id""",
        (r["pk"],)).fetchall()
    topics = conn.execute(
        """SELECT t.slug, l.label AS label_ru, he.label AS label_he, bt.origin, bt.review_state, bt.evidence FROM bill_topic bt JOIN topic t ON t.id = bt.topic_id
           JOIN topic_label l ON l.topic_id = t.id AND l.language = 'ru' JOIN topic_label he ON he.topic_id = t.id AND he.language = 'he' WHERE bt.bill_id = %s AND bt.review_state <> 'rejected' ORDER BY t.sort""",
        (r["pk"],)).fetchall()
    explanation = None if r["summary_he"] else conn.execute(
        """SELECT e.summary_he, d.url FROM bill_explanation e JOIN bill_document d ON d.knesset_document_id = e.document_id
           WHERE e.bill_id = %s""", (r["pk"],)).fetchone()
    return {"data": BillDetail(**bill_summary(r).model_dump(), topics=topics, summary_he=r["summary_he"], published_on=r["published_on"],
                               explanation_he=explanation and explanation["summary_he"], explanation_source_url=explanation and explanation["url"],
                               initiators=initiators, related=related, timeline=[vote_summary(t) for t in timeline],
                               debate=bill_debate(conn, r["pk"]), reservations=bill_reservations(conn, r["pk"])),
            "meta": Meta(filters={"id": bill_id})}


def bill_debate(conn, pk) -> BillDebate | None:
    d = conn.execute(
        """SELECT d.*, v.knesset_vote_id, v.occurred_on,
                  (SELECT array_agg(p.url ORDER BY p.knesset_document_id) FROM plenum_document p
                   WHERE p.knesset_document_id = ANY(d.document_ids)) AS urls
           FROM bill_debate d JOIN vote v ON v.id = d.vote_id WHERE d.bill_id = %s""", (pk,)).fetchone()
    if d is None:
        return None
    speakers = conn.execute(
        """SELECT p.knesset_person_id AS person_id, s.name_he, s.label_he, s.affiliation_he, f.knesset_faction_id AS faction_id,
                  f.name_he AS faction_name_he, a.role AS alignment, s.stages, s.speeches, s.chars,
                  b.choice AS final_choice, b.participation AS final_participation
           FROM bill_debate_speaker s LEFT JOIN person p ON p.id = s.person_id LEFT JOIN faction f ON f.id = s.faction_id
           LEFT JOIN faction_alignment a ON a.faction_id = s.faction_id AND a.valid @> %(on)s::date
           LEFT JOIN ballot b ON b.vote_id = %(vote)s AND b.person_id = s.person_id
           WHERE s.bill_id = %(bill)s ORDER BY s.ordinal""", {"bill": pk, "vote": d["vote_id"], "on": d["occurred_on"]}).fetchall()
    return BillDebate(final_vote_id=d["knesset_vote_id"], summary=ProseText(text_he=d["summary_he"]),
                      arguments=[DebateArgument(side=a["side"], text_he=a["text_he"], speakers=a["speakers"]) for a in d["arguments"]],
                      speakers=[DebateSpeaker(**{**s, "stages": list(dict.fromkeys("third" if x == "second" else x for x in s["stages"]))})
                                for s in speakers],
                      agenda_titles=d["segment_titles"], truncated=d["truncated"], sources=d["urls"] or [], model=d["model"])


def bill_reservations(conn, pk) -> BillReservations | None:
    r = conn.execute(
        f"""SELECT r.*, d.url,
                   (SELECT max(v.occurred_on) FROM vote v JOIN vote_subject vs ON vs.vote_id = v.id
                    LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
                    WHERE vs.bill_id = r.bill_id AND {FINAL_VOTE}) AS final_on
            FROM bill_reservations r JOIN bill_document d ON d.knesset_document_id = r.document_id WHERE r.bill_id = %s""", (pk,)).fetchone()
    if r is None:
        return None
    people = conn.execute(
        """SELECT p.role, p.group_ordinal, pe.knesset_person_id AS person_id, p.name_he, f.knesset_faction_id AS faction_id,
                  f.name_he AS faction_name_he
           FROM bill_reservation_person p LEFT JOIN person pe ON pe.id = p.person_id LEFT JOIN faction f ON f.id = p.faction_id
           WHERE p.bill_id = %s ORDER BY p.role, p.ordinal""", (pk,)).fetchall()
    member = lambda x: ReservationMember(person_id=x["person_id"], name_he=x["name_he"], faction_id=x["faction_id"],  # noqa: E731
                                         faction_name_he=x["faction_name_he"])
    groups = [ReservationGroup(label_he=g["label_he"], reservations=len(g["numbers"]), sections=g["sections"],
                               gist=ProseText(text_he=g["gist_he"]) if g["gist_he"] else None,
                               members=[member(x) for x in people if x["role"] == "proposer" and x["group_ordinal"] == g["ordinal"]])
              for g in conn.execute("SELECT * FROM bill_reservation_group WHERE bill_id = %s ORDER BY cardinality(numbers) DESC, ordinal", (pk,))
              if g["numbers"]]
    by_faction = conn.execute(
        """SELECT f.knesset_faction_id AS faction_id, f.name_he, a.role AS alignment,
                  count(DISTINCT n) AS reservations, count(DISTINCT p.person_id) AS members
           FROM bill_reservation_person p
           JOIN bill_reservation_group g ON g.bill_id = p.bill_id AND g.ordinal = p.group_ordinal
           CROSS JOIN LATERAL unnest(g.numbers) n
           JOIN faction f ON f.id = p.faction_id
           LEFT JOIN faction_alignment a ON a.faction_id = f.id AND a.valid @> %(on)s::date
           WHERE p.bill_id = %(bill)s AND p.role = 'proposer'
           GROUP BY 1, 2, 3 ORDER BY 4 DESC, 2""", {"bill": pk, "on": r["final_on"]}).fetchall()
    return BillReservations(total=r["total"], numbers_checked=r["numbers_checked"],
                            summary=ProseText(text_he=r["summary_he"]) if r["summary_he"] else None,
                            groups=groups, by_faction=[ReservationFaction(**f) for f in by_faction],
                            unresolved_proposers=sum(x["role"] == "proposer" and x["faction_id"] is None for x in people),
                            speak_requests=[member(x) for x in people if x["role"] == "speaker"],
                            source_url=r["url"], model=r["model"])


# -- parties and governments --------------------------------------------------------------------------

@router.get("/parties", response_model=Page[PartySummary])
@with_names
def list_parties(conn: Conn):
    """Parties across Knessets (curated): each with its per-term factions, joint lists included."""
    return {"data": [party_summary(conn, p) for p in conn.execute("SELECT * FROM party ORDER BY sort")],
            "meta": Meta(filters={}, note=PARTY_NOTE)}


@router.get("/parties/{slug}", response_model=One[PartySummary])
@with_names
def get_party(slug: str, conn: Conn):
    p = conn.execute("SELECT * FROM party WHERE slug = %s", (slug,)).fetchone()
    if p is None:
        raise HTTPException(404, "party not found")
    return {"data": party_summary(conn, p), "meta": Meta(filters={"slug": slug}, note=PARTY_NOTE)}


PARTY_NOTE = ("A party links the factions it sat as in each Knesset (curated). A joint list belongs to every member party, "
              "so its votes appear under each of them. All dated lists are included, even those without roll-call records.")


def party_summary(conn, p: dict) -> PartySummary:
    rows = conn.execute(
        f"""{FACTION_SELECT} WHERE EXISTS (SELECT 1 FROM party_faction pf WHERE pf.faction_id = f.id AND pf.party_slug = %s)
              ORDER BY lower(f.valid), f.knesset_faction_id""", (p["slug"],)).fetchall()
    factions = [faction_summary(r) for r in rows]
    return PartySummary(slug=p["slug"], name_he=p["name_he"], name_ru=p["name_ru"], name_en=p["name_en"], name_ar=p["name_ar"],
                        terms=sorted({f.term for f in factions}), factions=factions)


@router.get("/governments", response_model=Page[Government])
@with_names
def list_governments(conn: Conn):
    """Governments (derived from official government posts), newest first."""
    rows = conn.execute(
        # the vote that installed it: a government's first posts start on the day of that vote (a few days of slack)
        """SELECT g.number, g.term_number, lower(g.valid) AS valid_from, upper(g.valid) AS valid_to, p.knesset_person_id,
                  p.first_name_he || ' ' || p.last_name_he AS pm_he,
                  (SELECT v.knesset_vote_id FROM vote v WHERE v.derived_motion = 'confidence' AND v.status = 'valid'
                     AND v.occurred_on BETWEEN lower(g.valid) - 3 AND lower(g.valid) + 3
                   ORDER BY abs(v.occurred_on - lower(g.valid)), v.knesset_vote_id DESC LIMIT 1) AS confidence_vote
           FROM government g LEFT JOIN person p ON p.id = g.prime_minister_person_id ORDER BY g.number DESC""").fetchall()
    return {"data": [Government(number=r["number"], term=r["term_number"], valid=Interval(valid_from=r["valid_from"], valid_to=r["valid_to"]),
                                prime_minister=GovernmentPerson(id=r["knesset_person_id"], name_he=r["pm_he"]) if r["knesset_person_id"] else None,
                                confidence_vote=r["confidence_vote"])
                     for r in rows],
            "meta": Meta(filters={}, note="Derived from KNS_PersonToPosition: a government runs from its first post to the next government's first post.")}
