// Language-independent display logic; the words are in src/i18n/dict.

import type { BillSummary, MotionType, VoteSummary } from "./api";
import type { T } from "@/i18n/server";

/** In RTL text an en dash / maqaf between digits is bidi-neutral and flips the range ("15–16" shows as "16–15");
 *  a hyphen-minus between digits is a European separator and keeps the order. */
export function bidiSafe(s: string): string {
  return s.replace(/(\d)\s*[–—־]\s*(\d)/g, "$1-$2");
}

/** Lower case, and Arabic without harakat, tatweel or the hamza / ta marbuta / alef maqsura distinctions (same rules
 *  as the API's ar_norm), so "احمد" finds "أحمد". For client-side name filters. */
export function fold(s: string): string {
  return s.toLowerCase().replace(/[\u064B-\u065F\u0670\u0640]/g, "").replace(/[أإآٱ]/g, "ا").replace(/ة/g, "ه")
    .replace(/ى/g, "ي").replace(/ؤ/g, "و").replace(/ئ/g, "ي");
}

// Only votes on a bill as a whole, no-confidence motions and the vote that installs a government: what most readers
// mean by "how did they vote" (the API's MAIN_MOTIONS, the default scope of comparisons).
export const MAIN_MOTIONS: MotionType[] = ["adopt_bill", "no_confidence", "confidence"];
// a record so that a new motion type fails the build until it is listed here
const MOTIONS: Record<MotionType, true> = { adopt_bill: true, reject_bill: true, adopt_section: true, reservation: true, no_confidence: true, confidence: true,
  agenda: true, secondary_legislation: true, procedural: true, other: true, unknown: true };
export const ALL_MOTIONS = Object.keys(MOTIONS) as MotionType[];

// Methods that never produce a roll-call list; for any other method zero records means "not loaded (yet)".
const NO_ROLL_CALL = new Set(["show_of_hands", "show_of_hands_counted", "secret"]);

export function missingRollCallText(method: string, t: T): string {
  return NO_ROLL_CALL.has(method) ? t.d.rc.noList(t.d.method[method] ?? method) : t.d.rc.notLoaded;
}

// Below this many votes cast the vote page explains that the plenum has no quorum (a common "how can 11 votes pass
// a law?"), and the card's bar already reads as a low turnout.
export const FEW_VOTES = 40;

/** Whole factions cast no vote in a vote that otherwise reads as agreement ("44 for, 0 against" with 5 of 11
 *  factions voting): how many voted of how many there were. Null for a low-turnout vote, where it is the rule. */
export function partialTurnout(v: Pick<VoteSummary, "roll_call" | "faction_sides">): { voted: number; total: number } | null {
  const fs = v.faction_sides, rc = v.roll_call;
  if (fs?.voted == null || fs.total == null || fs.voted >= fs.total) return null;
  return rc.for + rc.against + rc.abstain >= FEW_VOTES ? { voted: fs.voted, total: fs.total } : null;
}

// A recorded majority against a final motion is not proof that the bill never became law.
function publishedDespiteVote(v: VoteSummary) {
  return v.stage === "third" && v.motion_type === "adopt_bill" && v.is_accepted === false
    && v.bills.some(b => b.published_on);
}

/** Summaries and detail pages share the API decision, including explicit rejections and unknowns. */
export function verdict(v: VoteSummary, t: T) {
  const accepted = v.is_accepted;
  if (accepted == null) return null;
  const derived = v.official_totals?.is_accepted == null;
  const text = derived && publishedDespiteVote(v) ? t.d.vote.noMajority : t.d.verdict(v.motion_type, v.stage, accepted);
  return { text, accepted, derived };
}

/** Keep the headline, turnout and bar on the same basis. totals_match compares the
 *  reconciled counts, so an excluded ballot may matter even when it is true. */
export function voteTally(v: VoteSummary, t: T) {
  const raw = v.roll_call;
  const official = v.official_totals;
  const counts = official ?? raw;
  const cast = counts.for + counts.against + counts.abstain;
  const d = t.d.vote;
  const source = !official ? (v.is_accepted == null ? d.rollCallLabel : d.fromRollCall)
    : official.is_accepted == null && v.is_accepted != null ? d.fromOfficialCounts : d.officialLabel;
  const line = t.d.rc.line(counts.for, counts.against, counts.abstain);
  const differs = official && raw.total_records > 0 && (official.for !== raw.for ||
    official.against !== raw.against || official.abstain !== raw.abstain || v.totals_match === false);
  const rawLine = differs ? t.d.rc.line(raw.for, raw.against, raw.abstain) : null;
  const notes = [];
  if (v.excluded_from_official_total) notes.push(d.exclusionCount(v.excluded_from_official_total));
  if (v.totals_match === false && raw.total_records > 0) notes.push(d.conflict);
  // An official rejection with more votes for than against can be surprising (e.g. 29068).
  if (official?.is_accepted != null && v.motion_type === "adopt_bill" &&
      cast > 0 && official.is_accepted !== (official.for > official.against)) notes.push(d.decisionNote);
  if (publishedDespiteVote(v)) notes.push(d.publishedNote);
  const note = notes.join(" · ");
  const summary = [line, source, rawLine && d.rollCallLabel, rawLine, note].filter(Boolean).join(" · ");
  return { counts, cast, line, source, rawLine, note, summary };
}

/** A bill can pass by a show of hands. The bill status can confirm passage without a recorded count. */
export function billPassage(b: BillSummary, t: T) {
  if (!b.passed_third_reading) return null;
  const d = t.d.vote;
  const basis = b.passage_source === "bill_status" ? d.billStatus : b.passage_source === "official" ? d.officialLabel : d.inferred;
  return `${t.d.common.passedThird} (${basis})`;
}

export const statusSaysPassed = (b: BillSummary) => b.status_he?.trim() === "התקבלה בקריאה שלישית";

/** Preserve the independent bill status when it disagrees with the recorded vote. */
export function passageConflict(b: BillSummary, t: T) {
  if (!b.status_he) return null;
  if (statusSaysPassed(b)) {
    return !b.passed_third_reading || b.third_reading_accepted === false ? t.d.vote.unconfirmedPassage : null;
  }
  return b.passed_third_reading ? `${t.d.vote.voteOutcome} · ${billPassage(b, t)}` : null;
}
