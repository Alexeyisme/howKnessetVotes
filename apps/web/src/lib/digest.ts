// "Follow" (roadmap U10): a sitting day in a few lines, for people who will not open the site every day. One day = the
// laws the plenum passed or rejected in their final reading and the no-confidence motions. The Atom feed
// (/[lang]/feed.xml) and the Telegram channel post (/[lang]/digest.txt, sent by scripts/digest-post.sh) are both made
// here, from the same votes and in the site's own words, so they cannot say different things.

type Vote = {
  id: number; occurred_on: string; occurred_at: string | null; motion_type: string | null; stage: string | null;
  title_he: string; title_en?: string | null; title_ru?: string | null; title_ar?: string | null;
  roll_call: { for: number; against: number; abstain: number; total_records: number };
  official_totals?: { for: number; against: number; abstain: number } | null;
  blocs?: { contested: boolean } | null;
  faction_sides?: { opposed: boolean } | null;
};

export interface DayDigest<V extends Vote = Vote> { on: string; laws: V[]; motions: V[] }

/** The coalition and the opposition majorities differed; before a government, factions were on opposite sides. */
export const contested = (v: Vote): boolean => !!v.blocs?.contested || (!v.blocs && !!v.faction_sides?.opposed);

const cast = (v: Vote) => {
  const c = v.official_totals ?? v.roll_call;
  return c.for + c.against + c.abstain;
};

/** Days with a final vote on a bill, newest first, at most `max`. In a day the contested laws come first, then the
 *  best attended. `finals` is the latest page of final votes: when it was cut (`more`), its oldest day may be
 *  incomplete and is left out. No-confidence motions join the days that are listed. */
export function digestDays<V extends Vote>(finals: V[], motions: V[], max: number, more = false): DayDigest<V>[] {
  const days = [...new Set(finals.map((v) => v.occurred_on))].sort().reverse();
  if (more) days.pop();
  return days.slice(0, max).map((on) => ({
    on,
    laws: finals.filter((v) => v.occurred_on === on).sort((a, b) => Number(contested(b)) - Number(contested(a)) || cast(b) - cast(a) || a.id - b.id),
    motions: motions.filter((v) => v.occurred_on === on).sort((a, b) => a.id - b.id),
  }));
}

/** Today's date in Israel: a day is posted to the channel only once it is over there. */
export function israelDate(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

/** The words a digest is written with: the site's dictionary, handed over by the route (this module has no JSX and
 *  no server imports, so it runs in the tests). */
export interface DigestWords {
  locale: "ru" | "en" | "he" | "ar";
  site: string;                                   // https://knessetvotes.org
  path: (p: string) => string;                    // "/votes/1" → "/ru/votes/1"
  dayTitle: (on: string) => string;               // "Кнессет, 9 декабря 2026 г."
  summary: (passed: number, rejected: number) => string;
  /** the outcome as the site states it (official result where published, else from the roll call); null: none */
  outcome: (v: Vote) => { text: string; accepted: boolean } | null;   // "Закон принят"
  counts: (v: Vote) => string;                    // "65 за · 46 против"
  contested: (v: Vote) => string;                 // "Коалиция и оппозиция голосовали по-разному"; before a government: the factions
  motions: string;
  more: (n: number) => string;
  allVotes: string;
  feedTitle: string;
  feedSubtitle: string;
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const titleOf = (v: Vote, locale: DigestWords["locale"]) => (locale === "he" ? null : v[`title_${locale}`]) ?? v.title_he;

function line(v: Vote, w: DigestWords): string {
  const tail = [w.outcome(v)?.text, cast(v) > 0 ? w.counts(v) : null].filter(Boolean).join(": ");   // a colon reads the same in all four languages
  return `<a href="${esc(w.site + w.path(`/votes/${v.id}`))}">${esc(titleOf(v, w.locale))}</a>${tail ? ` — ${esc(tail)}` : ""}${contested(v) ? `. ${esc(w.contested(v))}.` : ""}`;
}

/** What the rest of a day's line says: how many laws passed and how many did not (a vote with no outcome is neither). */
function tally(day: DayDigest, w: DigestWords): string {
  const outcomes = day.laws.map((v) => w.outcome(v)?.accepted);
  return w.summary(outcomes.filter((x) => x === true).length, outcomes.filter((x) => x === false).length);
}

const TELEGRAM_ITEMS = 8;   // a message is at most 4,096 characters; a budget day has thirty final votes

/** The channel post, in Telegram's HTML: a title, the tally, the laws (contested first), the no-confidence motions
 *  and a link to every vote of the day. */
export function telegramHtml(day: DayDigest, w: DigestWords): string {
  const shown = day.laws.slice(0, TELEGRAM_ITEMS);
  const parts = [`<b>${esc(w.dayTitle(day.on))}</b>`, esc(tally(day, w)), "", ...shown.map((v) => `• ${line(v, w)}`)];
  if (day.laws.length > shown.length) parts.push(esc(w.more(day.laws.length - shown.length)));
  if (day.motions.length) parts.push("", `<b>${esc(w.motions)}</b>`, ...day.motions.slice(0, 4).map((v) => `• ${line(v, w)}`));
  parts.push("", `<a href="${esc(w.site + w.path(`/votes?on=${day.on}`))}">${esc(w.allVotes)}</a>`);
  return parts.join("\n");
}

/** When a day's entry last changed: its latest vote (the day's noon in Israel when the source gave no times). */
const updated = (day: DayDigest) =>
  [...day.laws, ...day.motions].map((v) => v.occurred_at).filter((x): x is string => !!x).sort().pop() ?? `${day.on}T12:00:00+02:00`;

/** An Atom feed, one entry per day, the same lines as the channel post. */
export function atomFeed(days: DayDigest[], w: DigestWords): string {
  const self = w.site + w.path("/feed.xml");
  const entries = days.map((day) => {
    const html = `<p>${esc(tally(day, w))}</p><ul>${day.laws.map((v) => `<li>${line(v, w)}</li>`).join("")}</ul>`
      + (day.motions.length ? `<p>${esc(w.motions)}</p><ul>${day.motions.map((v) => `<li>${line(v, w)}</li>`).join("")}</ul>` : "");
    const link = w.site + w.path(`/votes?on=${day.on}`);
    return `  <entry>
    <id>tag:knessetvotes.org,2026:day:${w.locale}:${day.on}</id>
    <title>${esc(`${w.dayTitle(day.on)} — ${tally(day, w)}`)}</title>
    <link rel="alternate" type="text/html" href="${esc(link)}"/>
    <updated>${new Date(updated(day)).toISOString()}</updated>
    <content type="html">${esc(html)}</content>
  </entry>`;
  });
  const latest = days.length ? new Date(updated(days[0])).toISOString() : new Date(0).toISOString();
  return `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="${w.locale}">
  <id>tag:knessetvotes.org,2026:days:${w.locale}</id>
  <title>${esc(w.feedTitle)}</title>
  <subtitle>${esc(w.feedSubtitle)}</subtitle>
  <link rel="self" type="application/atom+xml" href="${esc(self)}"/>
  <link rel="alternate" type="text/html" href="${esc(w.site + w.path("/votes"))}"/>
  <author><name>knessetvotes.org</name></author>
  <updated>${latest}</updated>
${entries.join("\n")}
</feed>
`;
}
