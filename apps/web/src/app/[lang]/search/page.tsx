import { sectionPath, termNumber } from "@/lib/termScope";
import { termRanges } from "@/lib/terms";
import type { Metadata } from "next";
import Link from "@/components/Link";
import { SearchBox } from "@/components/SearchBox";
import { Title } from "@/components/Title";
import { AlignmentBadge, FactionName, PersonName } from "@/components/ui";
import { listParties, listTopics, search, type BillSummary, type PartySummary, type VoteSummary } from "@/lib/api";
import { billPassage, verdict, voteTally } from "@/lib/labels";
import { getT } from "@/i18n/server";
import styles from "./search.module.css";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getT()).d.search.title };
}

const PAGE = 50;   // a page of one list (the API's section page)

/** One box for everything. A law known by the name typed first (a curated answer), then people and parties (most
 *  queries are a name), topics, bills, and votes found by their own title. Each list says how many there are and leads to all of them;
 *  an empty result says what to try instead. */
export default async function SearchPage({ searchParams }: PageProps<"/[lang]/search">) {
  const t = await getT();
  const d = t.d.search;
  const sp = await searchParams;
  const term = termNumber(sp.term);
  const suffix = term ? "?term=" + term : "";
  const q = typeof sp.q === "string" ? sp.q.trim() : "";
  const section = sp.section === "bills" || sp.section === "votes" ? sp.section : null;
  const page = Math.max(1, Math.min(200, Number(typeof sp.page === "string" ? sp.page : 1) || 1));
  const ok = q.length >= 2;
  const [found, parties] = !ok ? [null, []]
    : section ? [(await search(q, { term, section, offset: String((page - 1) * PAGE) })).data, []]
    : await Promise.all([search(q, { term }).then((x) => x.data), term ? [] : listParties().then((x) => x.data)]);
  // an answer cached from the API before it had these lists (the minutes around a deploy)
  const r = found && { ...found, votes: found.votes ?? [], laws: found.laws ?? [] };
  const empty = r && !r.topics.length && !r.bills.length && !r.votes.length && !r.laws.length && !r.members.length && !r.factions.length;
  const topics = empty && !section ? (await listTopics(term)).data.filter((x) => x.bills > 0).sort((a, b) => b.bills - a.bills).slice(0, 10) : [];

  // "likud" matched ten factions (one per Knesset); the visitor wants one party. Group faction hits by party and show
  // one card per party; factions that belong to no party (none in practice) keep their own row.
  const partyOf = new Map<number, PartySummary>();
  for (const p of parties) for (const f of p.factions) partyOf.set(f.id, p);
  const hitParties = new Map<string, PartySummary>();
  const looseFactions = [];
  for (const f of r?.factions ?? []) {
    const p = partyOf.get(f.id);
    if (p) hitParties.set(p.slug, p); else looseFactions.push(f);
  }
  // a law known by the name typed is shown once, in its own card
  const known = new Set((r?.laws ?? []).flatMap((l) => l.bills.map((b) => b.id)));
  const bills = (r?.bills ?? []).filter((b) => !known.has(b.id));

  const href = (p: Record<string, string>) => `/search?${new URLSearchParams({ q, ...(term ? { term } : {}), ...p })}`;
  const bill = (b: BillSummary) => (
    <li key={b.id}>
      <Link href={`/bills/${b.id}${suffix}`}><Title he={b.title_he} t={b} compact /></Link>
      <span className="small muted">{t.d.common.term(b.term)} · {t.d.common.votesCount(b.votes)}{b.passed_third_reading && ` · ${billPassage(b, t)}`}</span>
    </li>
  );
  const vote = (v: VoteSummary) => {
    const out = verdict(v, t);
    return (
      <li key={v.id}>
        <Link href={`/votes/${v.id}${suffix}`}><Title he={v.title_he} t={v} compact /></Link>
        <span className="small muted num">
          {t.date(v.occurred_on)}{out && <> · <strong className={styles.verdict} data-accepted={out.accepted ? "yes" : "no"}>{out.text}</strong></>}
          {(v.official_totals || v.roll_call.total_records > 0) && ` · ${voteTally(v, t).summary}`}
        </span>
      </li>
    );
  };
  // under a list cut at its first page: how many there are and the way to all of them
  const more = (shown: number, total: number | null | undefined, which: "bills" | "votes") => total != null && total > shown && (
    <p className={`small ${styles.more}`}>
      <span className="muted">{d.shown(shown, t.num(total))}</span> <Link href={href({ section: which })}>{d.all(t.num(total))}</Link>
    </p>
  );
  const matchNote = r?.match === "some" ? d.some : r?.match === "similar" ? d.similar : null;
  const box = (
    <SearchBox term={term} locale={t.locale} action={t.href("/search")} large autoFocus={!ok} initial={q}
               labels={{ placeholder: d.ph, label: t.d.nav.searchLabel, button: t.d.common.find, members: d.members, parties: d.factions,
                         topics: d.topics, bills: d.bills, votes: d.votes, all: t.d.common.find }} />
  );

  if (r && section) {
    const list = section === "bills" ? r.bills : r.votes;
    const total = (section === "bills" ? r.bills_total : r.votes_total) ?? 0;
    const from = (page - 1) * PAGE + 1;
    return (
      <div className="stack">
        <header className="page-head"><h1>{d.title}</h1></header>
        {box}
        <p className="small"><Link href={href({})}>{d.back}</Link></p>
        {matchNote && <p className="note">{matchNote}</p>}
        <section className="card">
          <h2 className="section-title">{section === "bills" ? d.bills : d.votes}{total > 0 && <span className="muted num"> · {d.range(from, from + list.length - 1, t.num(total))}</span>}</h2>
          {section === "votes" && <p className="small muted">{d.votesNote}</p>}
          {list.length === 0 && <p className="muted">{t.d.common.nothingFound}</p>}
          <ul className={styles.hits}>{section === "bills" ? r.bills.map(bill) : r.votes.map(vote)}</ul>
          {(page > 1 || from + list.length - 1 < total) && (
            <p className={styles.pager}>
              {page > 1 ? <Link href={href({ section, ...(page > 2 ? { page: String(page - 1) } : {}) })}>{d.prev}</Link> : <span />}
              {from + list.length - 1 < total && <Link href={href({ section, page: String(page + 1) })}>{d.next}</Link>}
            </p>
          )}
        </section>
      </div>
    );
  }

  return (
    <div className="stack">
      <header className="page-head"><h1>{d.title}</h1></header>
      {box}
      <details className={`small muted ${styles.how}`} open={!ok}>
        <summary>{d.how}</summary>
        <p>{d.hint}</p>
      </details>
      {empty && (
        <section className="card">
          <p><strong>{d.none(q)}</strong></p>
          <h2 className="section-title" style={{ marginTop: 12 }}>{d.tryTitle}</h2>
          <ul className={styles.tries}>{d.tries.map((x) => <li key={x}>{x}</li>)}</ul>
          <p className={styles.chips}>
            {topics.map((x) => <Link key={x.slug} href={`/topics/${x.slug}${suffix}`} className="chip">{t.topic(x)}</Link>)}
          </p>
          <p className="small" style={{ marginTop: 12 }}>
            {d.browse}{" "}
            <Link href={sectionPath("members", term)}>{t.d.nav.members}</Link> · <Link href={sectionPath("parties", term)}>{t.d.nav.factions}</Link> · <Link href={sectionPath("topics", term)}>{t.d.nav.topics}</Link> · <Link href={sectionPath("votes", term)}>{t.d.nav.votes}</Link>
          </p>
        </section>
      )}
      {r?.laws.map((law) => (
        <section key={law.name} className="card">
          <h2 className="section-title">{d.knownAs(law.name)}</h2>
          <ul className={styles.hits}>{law.bills.map(bill)}</ul>
          {law.source_url && <p className={`small ${styles.more}`}><a href={law.source_url} rel="noopener" className="muted">{d.knownSource} ↗</a></p>}
        </section>
      ))}
      {hitParties.size + looseFactions.length > 0 && (
        <section className="card"><h2 className="section-title">{d.factions}</h2>
          {[...hitParties.values()].map((p) => {
            const last = p.factions[p.factions.length - 1];
            return (
              <p key={p.slug}>
                <Link href={`/parties/${p.slug}`}><strong>{t.party(p)}</strong></Link>{" "}
                <span className="small muted">· {t.d.parties.knessets(p.terms.length)}: {termRanges(p.terms)}</span>
                {last?.alignment_last && <> <AlignmentBadge role={last.alignment_last} /></>}
              </p>
            );
          })}
          {looseFactions.map((f) => (
            <p key={f.id}><Link href={`/factions/${f.id}${suffix}`}><FactionName f={f} he="inline" /></Link> <span className="small muted">· {t.d.common.term(f.term)}</span></p>
          ))}
        </section>
      )}
      {r && r.members.length > 0 && (
        <section className="card"><h2 className="section-title">{d.members}</h2>
          {r.members.map((m) => <p key={m.id}><Link href={`/members/${m.id}${suffix}`}><PersonName p={m} /></Link></p>)}
        </section>
      )}
      {r && r.topics.length > 0 && (
        <section className="card"><h2 className="section-title">{d.topics}</h2>
          {r.topics.map((x) => <p key={x.slug}><Link href={`/topics/${x.slug}${suffix}`}>{t.topic(x)}</Link> <span className="small muted">· {t.d.common.billsCount(x.bills)}</span></p>)}
        </section>
      )}
      {matchNote && (bills.length > 0 || r!.votes.length > 0) && <p className="note">{matchNote}</p>}
      {bills.length > 0 && (
        <section className="card">
          <h2 className="section-title">{d.bills}{r!.bills_total != null && <span className="muted num"> · {t.num(r!.bills_total)}</span>}</h2>
          <ul className={styles.hits}>{bills.map(bill)}</ul>
          {more(r!.bills.length, r!.bills_total, "bills")}
        </section>
      )}
      {r && r.votes.length > 0 && (
        <section className="card">
          <h2 className="section-title">{d.votes}{r.votes_total != null && <span className="muted num"> · {t.num(r.votes_total)}</span>}</h2>
          <p className="small muted">{d.votesNote}</p>
          <ul className={styles.hits}>{r.votes.map(vote)}</ul>
          {more(r.votes.length, r.votes_total, "votes")}
        </section>
      )}
    </div>
  );
}
