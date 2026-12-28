"""The quiz needs the full candidate pool, including less recent votes in a term."""

from __future__ import annotations

import datetime as dt
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from hkv.api.common import COUNT_COLUMNS, VOTE_CARD, Conn, Meta, counts, majority
from hkv.api.entities import Page

router = APIRouter(prefix="/api/v1")


class Candidate(BaseModel):
    id: int
    term: int
    occurred_on: dt.date
    turnout: int
    topics: list[str]
    contested: bool
    # Unordered pairs of official faction IDs voting on opposite sides within one bloc.
    pairs: list[tuple[int, int]]
    source_url: str


@router.get("/match-candidates", response_model=Page[Candidate])
def match_candidates(conn: Conn, term: Annotated[int | None, Query(ge=1)] = None):
    """Final votes with 60+ cast and opposing majorities between or within the two blocs."""
    rows = conn.execute(
        f"""WITH eligible AS MATERIALIZED (
            SELECT v.id, v.knesset_vote_id, v.term_number, v.occurred_on, vb.contested,
                   (SELECT count(b.choice) FROM ballot b WHERE b.vote_id = v.id) AS turnout
            FROM vote v LEFT JOIN vote_option_kind k ON k.knesset_option_id = v.for_option_id
            LEFT JOIN vote_bloc vb ON vb.vote_id = v.id
            WHERE (%(term)s::int IS NULL OR v.term_number = %(term)s)
              AND coalesce(k.stage, v.stage) = 'third'
              AND coalesce(v.derived_motion, k.motion_type, v.motion_type) = 'adopt_bill'
              AND v.status = 'valid'
        )
        SELECT e.*, ARRAY(
            SELECT DISTINCT t.slug FROM vote_subject s JOIN bill_topic bt ON bt.bill_id = s.bill_id
            JOIN topic t ON t.id = bt.topic_id WHERE s.vote_id = e.id AND bt.review_state <> 'rejected'
            ORDER BY t.slug
        ) AS topics, tallies.*
        FROM eligible e CROSS JOIN LATERAL (
            SELECT f.knesset_faction_id AS fid, a.role, {COUNT_COLUMNS}, bool_or(b.faction_ambiguous) AS ambiguous
            FROM ballot b JOIN faction f ON f.id = b.faction_id
            LEFT JOIN faction_alignment a ON a.faction_id = f.id AND a.valid @> e.occurred_on
            WHERE b.vote_id = e.id GROUP BY 1, 2
        ) tallies
        WHERE e.turnout >= 60
        ORDER BY e.occurred_on DESC, e.knesset_vote_id DESC, fid""", {"term": term})
    data = []
    for vid, group in groupby(rows, key=lambda row: row["knesset_vote_id"]):
        factions = list(group)
        vote = factions[0]
        sides = [(r["fid"], r["role"], majority(counts(r))) for r in factions
                 if not r["ambiguous"] and r["role"] in ("coalition", "opposition")]
        pairs = [(a, b) for a, bloc, x in sides for b, other, y in sides
                 if a < b and bloc == other and {x, y} == {"for", "against"}]
        if pairs or vote["contested"]:
            data.append(Candidate(id=vid, term=vote["term_number"], occurred_on=vote["occurred_on"],
                                  turnout=vote["turnout"], topics=vote["topics"], contested=bool(vote["contested"]),
                                  pairs=pairs, source_url=VOTE_CARD.format(vid)))
    return {"data": data, "meta": Meta(filters={"term": term, "min_cast": 60},
            note="Pairs are factions of the same bloc on the vote date with opposite strict for/against majorities. "
                 "Ambiguous affiliations are excluded from pairs.")}
