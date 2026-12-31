import test from "node:test";
import assert from "node:assert/strict";
import { sectionPath, switchTerm, voteFilters } from "../src/lib/termScope.ts";

test("switching terms drops obsolete pairs, day links and cursors", () => {
  assert.equal(switchTerm("/compare", "kind=members&a=1&b=2&view=all&cursor=x&term=25", "24"), "/compare?kind=members&view=all&term=24");
  assert.equal(switchTerm("/votes", "on=2022-12-13&cursor=x&term=25", ""), "/votes");
  assert.equal(switchTerm("/votes/123", "", "23"), "/votes?term=23");
  assert.equal(switchTerm("/bills", "q=law&passed=1", "24"), "/bills?q=law&passed=1&term=24");
  assert.equal(sectionPath("parties", "25"), "/factions?term=25");
  assert.equal(switchTerm("/factions", "term=25", ""), "/parties");
});

test("a party stays selected across terms while its vote cursor resets", () => {
  assert.equal(switchTerm("/parties/likud", "term=19&view=all&cursor=x", "20"), "/parties/likud?view=all&term=20");
  assert.equal(switchTerm("/parties/yesh-atid", "term=25", "16"), "/parties/yesh-atid?term=16");
  assert.equal(switchTerm("/parties/likud", "term=19&cursor=x", ""), "/parties/likud");
});

test("vote filters validate calendar dates and preserve Hebrew titles", () => {
  assert.deepEqual(voteFilters({ term: "25", q: "  חוק ", date_from: "2024-02-29", date_to: "2024-02-30" }),
    { term: "25", q: "חוק", date_from: "2024-02-29" });
  assert.deepEqual(voteFilters({ term: "all", q: "א", date_from: ["x"], date_to: "2024-13-01" }), {});
});

test("a term change clears disjoint dates but retains overlapping ranges and the title", () => {
  const range = { start: "2022-11-15", end: "2026-11-10" };
  for (const date of ["date_to=2022-11-14", "date_from=2026-11-10"]) {
    assert.equal(switchTerm("/votes", "q=law&" + date, "25", range), "/votes?q=law&term=25");
  }
  assert.equal(switchTerm("/votes", "date_to=2022-11-15", "25", range), "/votes?date_to=2022-11-15&term=25");
  assert.equal(switchTerm("/topics/family", "term=25&view=all&cursor=X", "24"), "/topics/family?view=all&term=24");
});
