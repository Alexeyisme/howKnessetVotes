import test from "node:test";
import assert from "node:assert/strict";
import { joinPartyVotes } from "../src/lib/partyVotes.ts";

const vote = id => ({ id });
const list = (id, ids, next_cursor, majority = "for") => ({
  faction: { id },
  page: { data: ids.map(n => ({ vote: vote(n), majority })), next_cursor },
});

test("a single-list term keeps the faction page and cursor", () => {
  const { rows, next } = joinPartyVotes([list(842, [47, 46], "next")], null);
  assert.deepEqual(rows.map(row => row.vote.id), [47, 46]);
  assert.equal(rows[0].positions[0].faction.id, 842);
  assert.equal(next, "next");
});

test("a page can cross the split without skipping votes from the earlier list", () => {
  const { rows, next } = joinPartyVotes([
    list(804, [21091, 21089], "earlier-list-cursor"),
    list(842, [21093], null),
  ], { data: [vote(21093), vote(21091)], next_cursor: "union-cursor" });
  assert.deepEqual(rows.map(row => [row.vote.id, row.positions[0].faction.id]), [[21093, 842], [21091, 804]]);
  assert.equal(next, "union-cursor");
});

test("overlapping lists keep separate majorities on a single vote", () => {
  const { rows, next } = joinPartyVotes([
    list(966, [37564], null), list(1091, [37564], null, "against"),
  ], { data: [vote(37564)], next_cursor: null });
  assert.equal(rows.length, 1);
  assert.deepEqual(rows[0].positions.map(x => [x.faction.id, x.majority]), [[966, "for"], [1091, "against"]]);
  assert.equal(next, null);
});
