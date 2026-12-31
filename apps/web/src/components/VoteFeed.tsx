import Link from "./Link";
import { VoteCard, VoteCards } from "./VoteCard";
import { getFactionVotes, listVotes, type FactionSummary, type VoteSummary } from "@/lib/api";
import { joinPartyVotes, type PartyPosition } from "@/lib/partyVotes";
import { MAIN_MOTIONS } from "@/lib/labels";
import { repeatsKind } from "@/lib/voteKinds";
import { getT } from "@/i18n/server";
import styles from "./VoteFeed.module.css";

// "main": votes on bills as a whole and no-confidence motions. Reservations, article and procedural votes (most of
// the rows) are one click away under "all votes". Also the views of a comparison (/compare).
export const FILTERS: { key: string; params: Record<string, string | string[]> }[] = [
  { key: "main", params: { motion_type: MAIN_MOTIONS } },
  { key: "contested", params: { stage: "third", motion_type: "adopt_bill", contested: "true", min_cast: "60" } },
  // factions on opposite sides, any motion: needs no coalition, so it also works while a new government is formed
  { key: "opposed", params: { factions_opposed: "true", min_cast: "60" } },
  { key: "final", params: { stage: "third", motion_type: "adopt_bill" } },
  { key: "first", params: { stage: "first", motion_type: "adopt_bill" } },
  { key: "preliminary", params: { stage: "preliminary", motion_type: "adopt_bill" } },
  { key: "all", params: {} },
];

type Row = { vote: VoteSummary; positions?: PartyPosition[] };

/** A topic's matrix tabs preserve the same view and page that the feed reads. */
export function feedSelection(sp: Record<string, string | string[] | undefined>) {
  return {
    picked: FILTERS.find(f => f.key === sp.view),
    cursor: typeof sp.cursor === "string" ? sp.cursor : undefined,
  };
}

/** The vote list with its view chips and paging, on /votes, topic pages (`filter`: the topic) and party pages
 *  (`factions`: the party's lists in one term, each card showing the participating lists' majorities; `keep`: query parameters the view links
 *  carry). When the visitor has not picked a view and the default one is empty, `fallback` is shown instead (a topic
 *  with no contested votes shows its final votes). */
export async function VoteFeed({ base, sp, filter = {}, defaultView = "main", fallback, factions, keep = {}, lead, compact = false }: {
  base: string; sp: Record<string, string | string[] | undefined>; filter?: Record<string, string>;
  defaultView?: string; fallback?: string; factions?: FactionSummary[]; keep?: Record<string, string>;
  /** on a phone: the outcome, the title, the tally and the party's line only (a party page: a full card was a screen each) */
  compact?: boolean;
  /** a chip before the views that leads to a page of its own (the new Knesset's overview, which is what `base` alone
   *  shows then): every view link names its view */
  lead?: { label: string; href: string };
}) {
  const t = await getT();
  const d = t.d.votes;
  const { picked, cursor } = feedSelection(sp);
  const load = async (params: Record<string, string | string[] | undefined>): Promise<{ rows: Row[]; next: string | null; total?: number | null }> => {
    if (factions?.length) {
      // Both endpoints use the same (date, vote ID) cursor and limit. Each list's page therefore
      // contains every one of its positions needed for this page of the union, including overlaps.
      const [union, lists] = await Promise.all([
        factions.length > 1 ? listVotes({ ...params, faction: factions.map(f => String(f.id)) }) : null,
        Promise.all(factions.map(async faction => ({ faction, page: await getFactionVotes(faction.id, params) }))),
      ]);
      return joinPartyVotes(lists, union);
    }
    const r = await listVotes(params);
    return { total: r.total, rows: r.data.map((vote) => ({ vote })), next: r.next_cursor };
  };
  let view = picked ?? FILTERS.find((f) => f.key === defaultView)!;
  let res = await load({ ...view.params, ...filter, cursor, limit: "30" });
  if (!picked && !cursor && fallback && res.rows.length === 0) {
    view = FILTERS.find((f) => f.key === fallback)!;
    res = await load({ ...view.params, ...filter, limit: "30" });
  }
  const href = (key: string, extra: Record<string, string> = {}) => {
    const qs = new URLSearchParams({ ...keep, ...(key !== defaultView || lead ? { view: key } : {}), ...extra }).toString();
    return qs ? `${base}?${qs}` : base;
  };

  return (
    <>
      {d.lead[view.key] && <p className="muted" style={{ marginBottom: 12 }}>{d.lead[view.key]}</p>}
      {/* "bills, all readings" only repeats the reading chips where it is not the default (topic and party pages); a
          view the page fell back to sits in the row, so the folded filters do not open by themselves */}
      <ViewChips current={view.key} href={href} hide={defaultView === "main" ? [] : ["main"]} lead={lead}
                 primary={lead ? ["main", "all"] : [defaultView, "contested", "all", ...(picked ? [] : [view.key])]} />
      {res.total != null && <p className="small muted">{t.d.common.votesCount(res.total)}</p>}
      <VoteCards>
        {res.rows.map(({ vote, positions }, i) => (
          <VoteCard key={vote.id} vote={vote} term={filter.term ?? keep.term} showMotion={view.key === "all"} brief={repeatsKind(res.rows.map((r) => r.vote), i)} compact={compact}
                    note={positions?.map(({ faction, majority, faction_counts: c }) => (
                      <span key={faction.id} style={{ display: "block" }}>
                        <strong>
                          <bdi>{t.faction(faction)}</bdi>
                          {positions.length > 1 && ` (${t.period(faction.valid.valid_from, faction.valid.valid_to)})`}: {t.d.majority[majority]}
                        </strong>{" "}
                        <span className="num muted">({t.d.breakdown.counts({ ...c, other: c.total_records - c.for - c.against - c.abstain - c.present_not_voting })})</span>
                      </span>
                    ))} />
        ))}
      </VoteCards>
      {res.rows.length === 0 && (
        <p className="muted">
          {view.key === "all" ? t.d.common.noVotes : <>{t.d.common.noVotesInView} <Link href={href("all")}>{t.d.common.seeAll}</Link></>}
        </p>
      )}
      {res.next && (
        <p style={{ marginTop: 16 }}><Link href={href(view.key, { cursor: res.next })}>{t.d.common.earlier}</Link></p>
      )}
    </>
  );
}

/** The view chips (main, contested, final, …), each a link built by `href(key)`; `hide` drops some (an old link to a
 *  hidden view still works). With `primary`, only those views are in the row and the others are under "more filters"
 *  (open when one of them is the current view): seven chips took a third of a phone's screen, and two thirds of the
 *  visits never changed the view. `lead` is a chip before the views that leads elsewhere; it is the current one when
 *  `current` is no view. */
export async function ViewChips({ current, href, hide = [], primary, lead }:
  { current: string; href: (key: string) => string; hide?: string[]; primary?: string[]; lead?: { label: string; href: string } }) {
  const d = (await getT()).d.votes;
  const shown = FILTERS.filter((f) => !hide.includes(f.key));
  const first = primary ? shown.filter((f) => primary.includes(f.key)) : shown;
  const rest = primary ? shown.filter((f) => !primary.includes(f.key)) : [];
  const chip = (f: { key: string }) => (
    <Link key={f.key} href={href(f.key)} className={styles.chip} scroll={false}
          aria-current={f.key === current ? "page" : undefined}>{d.filters[f.key]}</Link>
  );
  return (
    <nav className={styles.filters} aria-label={d.filtersLabel}>
      {lead && <Link href={lead.href} className={styles.chip} aria-current={FILTERS.some((f) => f.key === current) ? undefined : "page"}>{lead.label}</Link>}
      {first.map(chip)}
      {rest.length > 0 && (
        <details className={styles.more} open={rest.some((f) => f.key === current)}>
          <summary className={styles.chip}>{d.moreFilters}</summary>
          <div className={styles.moreChips}>{rest.map(chip)}</div>
        </details>
      )}
    </nav>
  );
}
