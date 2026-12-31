// Typed client for the hkv REST API (src/hkv/api/app.py). Server-side only.

import { notFound } from "next/navigation";
import { connection } from "next/server";
import type { MatchCandidate } from "./match";
import { getLocale } from "@/i18n/server";

const API_URL = process.env.HKV_API_URL ?? "http://127.0.0.1:8000";

export type Stage = "preliminary" | "first" | "second" | "third" | "not_applicable" | "unknown";
export type MotionType =
  | "adopt_bill" | "reject_bill" | "adopt_section" | "reservation" | "no_confidence" | "confidence"
  | "agenda" | "secondary_legislation" | "procedural" | "other" | "unknown";
export type Choice = "for" | "against" | "abstain";
export type Majority = Choice | "mixed" | "none";

export interface Counts {
  for: number;
  against: number;
  abstain: number;
  present_not_voting: number;
  other: number;
  total_records: number;
}

export type Alignment = "coalition" | "opposition" | "external_support" | "unknown";
export interface BlocCounts { for: number; against: number; abstain: number }
/** cast votes by coalition / opposition members on the vote date; contested = the two majorities differed */
export interface Blocs { coalition: BlocCounts; opposition: BlocCounts; contested: boolean }
/** factions whose majority (of its members who voted) voted for / against; opposed = factions on both sides. Needs no coalition. */
export interface FactionSides {
  for: number; against: number; opposed: boolean;
  /** factions with a cast vote / factions the Knesset had that day: voted < total = whole factions did not vote */
  voted?: number | null; total?: number | null;
  /** who they were, the faction with the most votes cast first (empty until the server has rebuilt them) */
  for_factions?: (FactionNames & { id: number })[]; against_factions?: (FactionNames & { id: number })[];
}

/** R4: machine or editor translation of a Hebrew title; `title` is in the ?lang= language (null when none) */
export interface Titled { title?: string | null; title_origin?: "machine" | "editor" | null; title_en?: string | null; title_ru?: string | null; title_ar?: string | null }

export interface VoteSummary extends Titled {
  id: number;
  occurred_on: string;
  occurred_at: string | null;
  term: number;
  title_he: string;
  subject_he: string | null;
  question_he: string | null;
  motion_type: MotionType | null;
  stage: Stage | null;
  method: string;
  status: string;
  bills: ({ id: number; title_he: string; published_on: string | null; topics: string[]; sides?: DebateSides | null; about?: BillAbout | null } & Titled)[];
  roll_call: Counts;
  is_accepted: boolean | null;
  official_totals: { for: number; against: number; abstain: number; is_accepted: boolean | null; source: string } | null;
  totals_match: boolean | null;
  excluded_from_official_total: number;
  blocs?: Blocs | null;
  faction_sides?: FactionSides | null;
  source_url: string;
}

/** en/ru names of a member (official Knesset website, Wikidata or curated); null when unknown */
export interface PersonNames { name_he: string; name_ru?: string | null; name_en?: string | null; name_ar?: string | null }
/** name_* = full name, short_* = for tables and charts */
export interface FactionNames {
  name_he: string; name_ru?: string | null; short_ru?: string | null; name_en?: string | null; short_en?: string | null;
  name_ar?: string | null; short_ar?: string | null; short_he?: string | null;
}

export interface FactionBreakdown extends FactionNames {
  seats?: number | null;
  faction_id: number;
  counts: Counts;
  majority: Majority;
  ambiguous_records: number;
  alignment?: Alignment | null;
}

export interface VoteDetail extends VoteSummary {
  by_faction: FactionBreakdown[];
  members_without_records?: (PersonNames & { person_id: number; faction_id: number | null })[];
  /** factions that had members on the vote date and have no record in this vote (no record is not a choice) */
  factions_without_records?: (FactionNames & { faction_id: number; members: number })[];
  /** a vote not on a bill: voted bills whose name its title contains (text containment, so "named in the title") */
  mentioned_bills?: (Titled & { id: number; title_he: string })[];
  unresolved_faction_records: number;
  /** the source dates this vote by its sitting; occurred_on/at are the day it was held (hkv.ingest.dates) */
  occurred_basis?: "ballot_times" | "sitting_order" | null;
  source_occurred_on?: string | null;
  source_occurred_at?: string | null;
  /** the source gives this vote another vote's title; title_he is corrected by hand (hkv.ingest.kinds) */
  title_basis?: "curated" | null;
  source_title_he?: string | null;
}

export interface Ballot extends PersonNames {
  person_id: number;
  faction_id: number | null;
  faction_name_he: string | null;
  faction_name_ru?: string | null;
  faction_short_ru?: string | null;
  faction_name_en?: string | null;
  faction_short_en?: string | null;
  faction_name_ar?: string | null;
  faction_short_ar?: string | null;
  faction_short_he?: string | null;
  faction_ambiguous: boolean;
  choice: Choice | null;
  participation: string;
  source_result_code: number;
  source: "knesset_odata_v4" | "knesset_votes_legacy";
  counted_in_official_total: boolean | null;
}

export interface Meta {
  date_basis: string;
  timezone: string;
  filters: Record<string, unknown>;
  note: string | null;
}

export class NotFound extends Error {}

async function get<T>(path: string): Promise<T> {
  await connection(); // render at request time, never at build time (the API is not reachable during the image build)
  // ?lang= fills the display fields (`title`, `name`, `label`) in the page's language; names are also computed here
  // from the per-language fields, titles are not (R4)
  const locale = await getLocale().catch(() => "he");
  const url = `${API_URL}${path}${path.includes("?") ? "&" : "?"}lang=${locale}`;
  // data changes a few times a day (scheduled update); a short cache keeps page views off the database
  const res = await fetch(url, { headers: { Accept: "application/json" }, next: { revalidate: 600 } });
  if (res.status === 404) throw new NotFound(path);
  // the API answers 400 only to a malformed request from the URL (a broken paging cursor): a missing page, not a crash
  if (res.status === 400) notFound();
  if (!res.ok) throw new Error(`API ${res.status} for ${path}`);
  return (await res.json()) as T;
}

export const matchCandidates = (term?: string) =>
  get<{ data: MatchCandidate[]; meta: Meta }>(`/api/v1/match-candidates${qs({ term })}`);

export const getVote = (id: number) => get<{ data: VoteDetail; meta: Meta }>(`/api/v1/votes/${id}`);
export const getBallots = (id: number) => get<{ data: Ballot[]; meta: Meta }>(`/api/v1/votes/${id}/ballots`);

export function listVotes(params: Record<string, string | string[] | undefined>) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    for (const item of Array.isArray(v) ? v : v ? [v] : []) qs.append(k, item);
  }
  return get<{ data: VoteSummary[]; total?: number | null; meta: Meta; next_cursor: string | null }>(`/api/v1/votes?${qs}`);
}

// -- members, factions, bills -------------------------------------------------------------------

export interface Rate { numerator: number; denominator: number; value: number | null }
export interface FactionRef extends FactionNames { id: number; term: number }
export interface Interval { valid_from: string; valid_to: string | null }

export interface MemberSummary extends PersonNames {
  id: number;
  gender: string | null;
  terms: number[];
  last_faction: FactionRef | null;
  /** with ?term=: the member's last faction in that Knesset (a per-Knesset list must not show a later faction) */
  term_faction?: FactionRef | null;
  roll_call_records: number;
  photo_url: string | null;
  photo_medium_url?: string | null;
  photo_thumb_url?: string | null;
}

export interface MemberDetail extends MemberSummary {
  mandates: (Interval & { term: number })[];
  factions: (Interval & { faction: FactionRef })[];
  stats: {
    participation: Rate;
    choices: Record<string, number>;
    deviation_from_faction: Rate;
    with_coalition: Rate;
    bills_initiated: number;
    bills_joined: number;
  };
  /** the Knesset `stats` are counted for; null: every Knesset the member sat in */
  stats_term?: number | null;
  /** with ?term=: government posts held during that Knesset (official Hebrew title; the same title without a break is one entry) */
  posts?: (Interval & { government: number; kind: string; duty_he: string | null; ministry_he: string | null })[];
}

/** A member on the contested final votes of one Knesset held during their mandate: all of them counted (`counts` adds
 *  up to `total`; "no_record" is its own key), the latest listed. */
export interface MemberKeyVotes { term: number; total: number; counts: Record<string, number>; votes: MemberVote[] }

export interface MemberVote {
  vote: VoteSummary;
  choice: Choice | null;
  /** the ballot's; "no_record" (key votes only): the roll call has no record of the member */
  participation: string;
  faction: FactionRef | null;
  faction_majority: Majority;
  deviates: boolean | null;
  speeches?: number | null;  // final votes on a bill with a debate summary: this member's speeches in it (0: did not speak)
}

export interface PartyRef { slug: string; name_he: string; name_ru: string; name_en: string; name_ar?: string | null }

export interface FactionSummary extends FactionNames {
  id: number;
  term: number;
  valid: Interval;
  members_ever: number;
  roll_call_records: number;
  parties: PartyRef[];
  alignment_last: Alignment | null;
  /** another faction of the same Knesset that members moved to on its last day / came from on its first (a split) */
  continued_as: FactionMove[];
  continued_from: FactionMove[];
}
/** `renamed`: the same group under a new name, which the Knesset records as a new faction */
export interface FactionMove extends FactionNames { id: number; term: number; members: number; on: string; renamed: boolean }

export interface FactionDetail extends FactionSummary {
  members: (Interval & PersonNames & { person_id: number; faction: FactionRef })[];
  stats: { votes_with_members: number; cohesion: Rate; unanimous_votes: Rate };
  alignment: (Interval & { government: number; role: Alignment; origin: "derived" | "curated"; evidence: string })[];
}

export interface PartySummary extends PartyRef { terms: number[]; factions: FactionSummary[] }
export interface Government {
  number: number; term: number | null; valid: Interval; prime_minister: (PersonNames & { id: number }) | null;
  /** the vote that installed it, when the source has it */
  confidence_vote?: number | null;
}

export interface FactionVote {
  vote: VoteSummary;
  faction_counts: { for: number; against: number; abstain: number; present_not_voting: number; total_records: number };
  majority: Majority;
}

export interface BillSummary extends Titled {
  id: number;
  title_he: string;
  term: number;
  origin: string | null;
  status_he: string | null;
  /** our translation of the status; null where there is none (the page then shows the Hebrew) */
  status_en?: string | null;
  status_ru?: string | null;
  status_ar?: string | null;
  votes: number;
  last_vote_on: string | null;
  reached_third_reading: boolean;
  third_reading_accepted: boolean | null;
  passed_third_reading: boolean;
  passage_source: "official" | "derived" | "bill_status" | null;
  source_url: string;
  sides?: DebateSides | null;
}

export interface BillDetail extends BillSummary {
  topics: { slug: string; label_ru: string; label_he: string; label_en?: string | null; label_ar?: string | null; origin: string; review_state: string; evidence: string | null }[];
  summary_he: string | null;
  summary?: string | null;
  summary_origin?: "machine" | "editor" | null;
  explanation_he?: string | null;
  explanation?: string | null;
  explanation_origin?: "machine" | "editor" | null;
  explanation_source_url?: string | null;
  published_on: string | null;
  initiators: (PersonNames & { person_id: number; role: "initiator" | "joined" | "withdrew" })[];
  related: ({ id: number; title_he: string } & Titled)[];
  timeline: VoteSummary[];
  debate?: BillDebate | null;
  reservations?: BillReservations | null;
}

/** A machine-written Hebrew text of ours with its translation in the requested language (L7 steps 2–3). */
export interface ProseText { text_he: string; text?: string | null; text_origin?: "machine" | "editor" | null }

/** L7 cards: each side's argument made by the most speakers (both or neither), members who spoke, reservations filed. */
/** What a bill does, on final votes: the official summary, or where there is none our description of the sponsors'
 *  explanatory notes. Exactly one of the two Hebrew texts is set; the plain field is the page language's translation. */
export interface BillAbout {
  summary_he: string | null; summary?: string | null; summary_origin?: "machine" | "editor" | null;
  explanation_he: string | null; explanation?: string | null; explanation_origin?: "machine" | "editor" | null;
}

export interface DebateSides {
  argument_for: (ProseText & { speakers: number }) | null;
  argument_against: (ProseText & { speakers: number }) | null;
  speakers: number | null;
  reservations: number | null;
}

/** A member as a document prints them, resolved to a member and their faction where possible (faction_name: short
 *  name in the requested language). */
export interface PrintedMember extends PersonNames {
  person_id: number | null;
  faction_id: number | null;
  faction_name_he: string | null;
  faction_name?: string | null;
}

export interface DebateSpeaker extends PrintedMember {
  label_he: string;
  affiliation_he: string | null;
  alignment: Alignment | null;
  stages: Stage[];
  speeches: number;
  chars: number;
  final_choice: Choice | null;
  final_participation: string | null;
}

export interface BillDebate {
  final_vote_id: number;
  summary: ProseText;
  arguments: (ProseText & { side: "for" | "against"; speakers: number[] })[];
  speakers: DebateSpeaker[];
  agenda_titles: string[];
  truncated: boolean;
  sources: string[];
  model: string | null;
}

export interface BillReservations {
  total: number;
  numbers_checked: boolean;
  summary: ProseText | null;
  groups: { label_he: string; reservations: number; sections: string[]; gist: ProseText | null; members: PrintedMember[] }[];
  by_faction: (FactionNames & { faction_id: number; alignment: Alignment | null; reservations: number; members: number })[];
  unresolved_proposers: number;
  speak_requests: PrintedMember[];
  source_url: string;
  model: string | null;
}

export interface Term { number: number; name_he: string | null; started_on: string; ended_on: string | null }

type Params = Record<string, string | string[] | undefined>;
type PageOf<T> = { data: T[]; meta: Meta; next_cursor: string | null };

function qs(params: Params): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) for (const item of Array.isArray(v) ? v : v ? [v] : []) q.append(k, item);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const getTerms = () => get<PageOf<Term>>(`/api/v1/terms`);
export const listMembers = (p: Params) => get<PageOf<MemberSummary>>(`/api/v1/members${qs(p)}`);
export const getMember = (id: number, p: Params = {}) => get<{ data: MemberDetail; meta: Meta }>(`/api/v1/members/${id}${qs(p)}`);
export const getMemberKeyVotes = (id: number, p: Params = {}) => get<{ data: MemberKeyVotes; meta: Meta }>(`/api/v1/members/${id}/key-votes${qs(p)}`);
export const getMemberVotes = (id: number, p: Params) => get<PageOf<MemberVote>>(`/api/v1/members/${id}/votes${qs(p)}`);
export const listFactions = (p: Params) => get<PageOf<FactionSummary>>(`/api/v1/factions${qs(p)}`);
export const getFaction = (id: number) => get<{ data: FactionDetail; meta: Meta }>(`/api/v1/factions/${id}`);
export const getFactionVotes = (id: number, p: Params) => get<PageOf<FactionVote>>(`/api/v1/factions/${id}/votes${qs(p)}`);
export const listParties = () => get<PageOf<PartySummary>>(`/api/v1/parties`);
export const getParty = (slug: string) => get<{ data: PartySummary; meta: Meta }>(`/api/v1/parties/${encodeURIComponent(slug)}`);
export const listGovernments = () => get<PageOf<Government>>(`/api/v1/governments`);
export const listBills = (p: Params) => get<PageOf<BillSummary>>(`/api/v1/bills${qs(p)}`);
export const getBill = (id: number) => get<{ data: BillDetail; meta: Meta }>(`/api/v1/bills/${id}`);
export const getStatus = () => get<{ data: { published_at: string; coverage: { first_vote_on?: string; last_vote_on: string; votes: number; ballots: number } } | null }>(`/api/v1/status`);

/** The newest term that has started: the default for member lists, which show a new Knesset's MKs before its first vote. */
export async function currentTerm(): Promise<string> {
  const today = new Date().toISOString().slice(0, 10);
  const terms = (await getTerms()).data;
  return String((terms.find((x) => x.number > 0 && x.started_on <= today) ?? terms[0])?.number ?? "");
}

/** A new Knesset whose votes have no coalition yet (its government is still being formed): its number and first day,
 *  else null. Read from the latest vote that has a roll call: with a government every such vote carries bloc counts. */
export async function termBeforeGovernment(): Promise<{ term: number; started_on: string } | null> {
  const latest = (await listVotes({ limit: "10" })).data.find((v) => v.faction_sides);
  if (!latest || latest.blocs) return null;
  const term = (await getTerms()).data.find((x) => x.number === latest.term);
  return term ? { term: term.number, started_on: term.started_on } : null;
}

/** The first government of a term, once sworn in: a new Knesset's votes can all predate it (the votes after the
 *  swearing-in carry blocs), and then the pages that list them must not say there is no government. */
export async function termGovernment(term: number): Promise<Government | null> {
  const govs = await listGovernments().then((r) => r.data, () => []);
  return govs.filter((g) => g.term === term).sort((a, b) => a.number - b.number)[0] ?? null;
}

/** A term that has started but has no votes yet (by the latest data release): a new Knesset before its first vote.
 *  Its MKs may have records from earlier terms, so counting their records does not tell. */
export async function termWithoutVotes(term: string): Promise<boolean> {
  const [terms, status] = await Promise.all([getTerms(), getStatus().then((r) => r.data, () => null)]);
  const x = terms.data.find((t) => String(t.number) === term);
  return !!x && !!status && status.coverage.last_vote_on < x.started_on;
}

/** The term of the latest vote: the default where only votes matter (comparisons). A new Knesset has no roll-call
 *  records until its first vote, so its MKs and factions have nothing to compare yet. */
export async function latestVotedTerm(): Promise<string> {
  const [terms, status] = await Promise.all([getTerms(), getStatus().then((r) => r.data, () => null)]);
  const last = status?.coverage.last_vote_on;
  const term = terms.data.find((x) => x.number > 0 && (!last || x.started_on <= last));  // newest first
  return String(term?.number ?? terms.data[0]?.number ?? "");
}

export interface TopicSummary { slug: string; label_ru: string; label_he: string; label_en?: string | null; label_ar?: string | null; bills: number }
export interface MatrixVote extends Titled {
  id: number;
  term: number;
  title_he: string;
  occurred_on: string;
  contested: boolean;
  cells: {
    faction: FactionNames & { id: number; term: number };
    counts: Counts | null;
    position: Majority | "missing" | "uncertain";
  }[];
}
export interface TopicDetail extends TopicSummary {
  matrix?: MatrixVote[];
  aliases_ru: string[];
  aliases_en: string[];
  aliases_ar: string[];
  recent_bills: BillSummary[];
}
/** Bills known by a popular name their official titles do not have ("reasonableness"); `source_url` says where the name is used. */
export interface KnownLaw { name: string; evidence: string; source_url?: string | null; bills: BillSummary[] }
export interface SearchResult {
  topics: TopicSummary[];
  laws: KnownLaw[];
  bills: BillSummary[];
  bills_total?: number | null;
  /** votes found by their own title (agenda motions, no-confidence votes, announcements), not through a bill */
  votes: VoteSummary[];
  votes_total?: number | null;
  /** how bill and vote titles match: every word, only some of the words, or a similar spelling */
  match?: "all" | "some" | "similar" | null;
  members: (PersonNames & { id: number })[];
  factions: (FactionNames & { id: number; term: number })[];
  script: string;
}

/** U7: two members or two factions on their shared votes */
export interface Comparison {
  differences_total: number;
  differences_offset: number;
  next_cursor: string | null;
  agreement: Rate;
  differences: { vote: VoteSummary; a: { choice: Choice }; b: { choice: Choice } }[];
  stage: string[];
  motion_type: string[];
}
export const compareMembers = (a: number, b: number, p: Params = {}) => get<{ data: Comparison; meta: Meta }>(`/api/v1/compare/members${qs({ ...p, a: String(a), b: String(b) })}`);
export const compareFactions = (a: number, b: number, p: Params = {}) => get<{ data: Comparison; meta: Meta }>(`/api/v1/compare/factions${qs({ ...p, a: String(a), b: String(b) })}`);

export const listTopics = (term?: string) => get<{ data: TopicSummary[]; meta: Meta }>(`/api/v1/topics${qs({ term })}`);
export const getTopic = (slug: string, term?: string, matrix?: "contested" | "final") => get<{ data: TopicDetail; meta: Meta }>(`/api/v1/topics/${encodeURIComponent(slug)}${qs({ term, matrix })}`);
/** `section` and `offset`: one list of the results, 50 per page (every result is reachable). */
export const search = (q: string, p: Params = {}) => get<{ data: SearchResult; meta: Meta }>(`/api/v1/search${qs({ ...p, q })}`);
