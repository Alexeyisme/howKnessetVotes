import type { Metadata } from "next";
import Link from "@/components/Link";
import { voteFilters } from "@/lib/termScope";
import { TermNow } from "@/components/TermNow";
import { FILTERS, ViewChips, VoteFeed } from "@/components/VoteFeed";
import { termBeforeGovernment } from "@/lib/api";
import { getT } from "@/i18n/server";
import styles from "./list.module.css";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getT()).d.votes.title };
}

export default async function VotesPage({ searchParams }: PageProps<"/[lang]/votes">) {
  const t = await getT();
  const sp = await searchParams;
  const filters = voteFilters(sp);
  const { term, q, date_from, date_to } = filters;
  const d = t.d.votes;
  const view = FILTERS.find(f => f.key === sp.view)?.key;
  const reset = term ? "/votes?term=" + term : "/votes";
  const invalid = date_from && date_to && date_from > date_to;
  const form = (
    <details className={styles.filters} open={!!(q || date_from || date_to)} key={JSON.stringify(filters)}>
      <summary>{d.filterTitle}</summary>
      <form className="search" action={t.href("/votes")}>
        {term && <input type="hidden" name="term" value={term} />}
        {view && <input type="hidden" name="view" value={view} />}
        <input type="search" name="q" dir="auto" minLength={2} defaultValue={q} placeholder={d.titleQuery} aria-label={d.titleQuery} />
        <label>{d.fromDate} <input type="date" name="date_from" defaultValue={date_from} /></label>
        <label>{d.toDate} <input type="date" name="date_to" defaultValue={date_to} /></label>
        <button type="submit">{t.d.common.find}</button>
        {(q || date_from || date_to) && <Link href={reset}>{d.reset}</Link>}
      </form>
    </details>
  );
  // ?on=2026-11-24: every vote of that day (a vote page links here: "all votes on 24 November")
  const on = voteFilters({ date_from: sp.on }).date_from;
  if (on) {
    return (
      <>
        <h1 className={styles.h1}>{t.d.votes.onDay(t.date(on))}</h1>
        <p className="small" style={{ marginBottom: 12 }}><Link href={reset}>{t.d.votes.title}</Link></p>
        <VoteFeed base="/votes" sp={sp} filter={{ ...filters, date_from: on, date_to: on, include_total: "true" }} keep={{ ...filters, on }} defaultView="all" />
      </>
    );
  }
  // A new Knesset before its government: the page opens on that Knesset (all its votes by day and a table of factions
  // by votes), because the usual default, votes on bills, hid ten of its first twelve votes. The feed's views are one
  // chip away, and the page is the ordinary feed again once the government is sworn in.
  const now = Object.keys(filters).length ? null : await termBeforeGovernment();
  const picked = typeof sp.view === "string" && FILTERS.some((f) => f.key === sp.view);
  if (now && !picked) {
    return (
      <>
        <h1 className={styles.h1}>{t.d.votes.now.all(now.term)}</h1>
        {form}
        <ViewChips current="" href={(key) => `/votes?view=${key}`} primary={["main", "all"]} lead={{ label: t.d.common.knessetOf(now.term), href: "/votes" }} />
        <TermNow term={now.term} startedOn={now.started_on} />
      </>
    );
  }
  return (
    <>
      <h1 className={styles.h1}>{t.d.votes.title}</h1>
      {form}
      {invalid ? <p role="alert">{d.invalidRange}</p> :
      <VoteFeed base="/votes" sp={sp} filter={{ ...filters, include_total: "true" }} keep={filters} lead={now ? { label: t.d.common.knessetOf(now.term), href: "/votes" } : undefined} />}
    </>
  );
}
