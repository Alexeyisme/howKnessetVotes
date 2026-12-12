// The site's own words for a day's digest (lib/digest.ts), and the votes it is made from. Used by the feed and the
// channel-post routes: route handlers cannot read the locale from next/root-params, so it comes from their params.

import { listVotes, type VoteSummary } from "./api";
import { digestDays, type DayDigest, type DigestWords } from "./digest";
import { verdict } from "./labels";
import { isLocale, localize, type Locale } from "@/i18n/config";
import { makeT } from "@/i18n/server";

const SITE_URL = process.env.SITE_URL ?? "https://knessetvotes.org";

export function digestWords(locale: Locale): DigestWords {
  const t = makeT(locale);
  const d = t.d.follow;
  const full = (v: unknown) => v as VoteSummary;   // the digest's votes are the API's summaries
  return {
    locale, site: SITE_URL, path: (p) => localize(locale, p),
    dayTitle: (on) => d.dayTitle(t.date(on)),
    summary: d.summary,
    outcome: (v) => verdict(full(v), t),
    counts: (v) => t.d.rc.line(v.roll_call.for, v.roll_call.against, v.roll_call.abstain),
    contested: (v) => (v.blocs ? t.d.blocs.contested : t.d.votes.filters.opposed),
    motions: d.motions, more: d.more, allVotes: d.allVotes.replace(/\s*[→←]$/, ""),
    feedTitle: d.feedTitle, feedSubtitle: d.feedSubtitle,
  };
}

/** The latest sitting days with a final vote on a bill, newest first. */
export async function latestDays(max: number): Promise<DayDigest<VoteSummary>[]> {
  const [finals, motions] = await Promise.all([
    listVotes({ stage: "third", motion_type: "adopt_bill", limit: "100" }),
    listVotes({ motion_type: "no_confidence", limit: "50" }),
  ]);
  return digestDays(finals.data, motions.data, max, !!finals.next_cursor);
}

export const localeOf = (lang: string): Locale | null => (isLocale(lang) ? lang : null);
