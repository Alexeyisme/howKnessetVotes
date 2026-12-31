import assert from "node:assert/strict";
import { test } from "node:test";
import { billPassage, passageConflict, verdict, voteTally } from "../src/lib/labels.ts";

const t = { d: {
  verdict: (_, stage, accepted) => `${stage} ${accepted ? "yes" : "no"}`,
  rc: { line: (f, a, ab) => [f, a, ab].join("/") },
  vote: {
    officialLabel: "official", rollCallLabel: "raw", fromRollCall: "inferred from raw", fromOfficialCounts: "inferred from totals",
    exclusionCount: n => `excluded ${n}`, conflict: "mismatch", decisionNote: "decision differs",
    noMajority: "no majority", publishedNote: "published", voteOutcome: "vote", billStatus: "status", inferred: "inferred", unconfirmedPassage: "unconfirmed",
  },
  common: { passedThird: "passed" },
} };
const counts = (f, a, ab = 0) => ({ for: f, against: a, abstain: ab, total_records: f + a + ab });

test("an explicit rejection beats a numerical majority on the timeline and on the vote page", () => {
  const vote = { stage: "first", motion_type: "adopt_bill", is_accepted: false, roll_call: counts(33, 16),
    official_totals: { ...counts(33, 16), is_accepted: false }, totals_match: true };
  assert.deepEqual(verdict(vote, t), { text: "first no", accepted: false, derived: false });
  assert.equal(voteTally(vote, t).summary, "33/16/0 · official · decision differs");
});

test("official turnout, unreconciled raw counts and explained exclusions stay distinct", () => {
  const vote = { is_accepted: true, official_totals: { ...counts(32, 0), is_accepted: true },
    roll_call: counts(40, 44), totals_match: false };
  const tally = voteTally(vote, t);
  assert.equal(tally.cast, 32);
  assert.equal(tally.summary, "32/0/0 · official · raw · 40/44/0 · mismatch");
  const corrected = voteTally({ ...vote, official_totals: { ...counts(62, 54), is_accepted: true },
    roll_call: counts(63, 54), totals_match: true, excluded_from_official_total: 1 }, t);
  assert.equal(corrected.summary, "62/54/0 · official · raw · 63/54/0 · excluded 1");
});

test("derived results count abstentions separately and never infer a verdict from an unknown", () => {
  const vote = { is_accepted: true, roll_call: { ...counts(7, 1, 1), present_not_voting: 1, total_records: 10 } };
  assert.equal(voteTally(vote, t).cast, 9);
  assert.equal(voteTally(vote, t).summary, "7/1/1 · inferred from raw");
  assert.equal(voteTally({ ...vote, official_totals: { ...counts(7, 1, 1), is_accepted: null } }, t).source, "inferred from totals");
  assert.equal(verdict({ ...vote, is_accepted: null }, t), null);
});

test("distinguish a status-only passage from contradictory bill and voting records", () => {
  const bill = { passed_third_reading: true, passage_source: "bill_status", status_he: "התקבלה בקריאה שלישית" };
  assert.equal(billPassage(bill, t), "passed (status)");
  assert.equal(passageConflict(bill, t), null);
  assert.equal(passageConflict({ ...bill, third_reading_accepted: false }, t), "unconfirmed");
  const vote = { motion_type: "adopt_bill", stage: "third", roll_call: counts(46, 62), is_accepted: false,
    bills: [{ published_on: "2018-07-26" }] };
  assert.equal(verdict(vote, t).text, "no majority");
  assert.equal(voteTally(vote, t).note, "published");
  assert.equal(passageConflict({ ...bill, passed_third_reading: false, passage_source: null }, t), "unconfirmed");
  assert.equal(passageConflict({ ...bill, passage_source: "official", status_he: "נעצרה" }, t), "vote · passed (official)");
});
