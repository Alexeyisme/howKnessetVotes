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

test("vote filters validate calendar dates and preserve Hebrew titles", () => {
  assert.deepEqual(voteFilters({ term: "25", q: "  חוק ", date_from: "2024-02-29", date_to: "2024-02-30" }),
    { term: "25", q: "חוק", date_from: "2024-02-29" });
  assert.deepEqual(voteFilters({ term: "all", q: "א", date_from: ["x"], date_to: "2024-13-01" }), {});
});
