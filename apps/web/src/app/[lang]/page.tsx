import { termNumber, sectionPath } from "@/lib/termScope";
import { redirect } from "next/navigation";
import { Follow } from "@/components/Follow";
import Link from "@/components/Link";
import { NewTermNotice } from "@/components/NewTermNotice";
import { SearchBox } from "@/components/SearchBox";
import { VoteCard, VoteCards } from "@/components/VoteCard";
import { getStatus, getVote, listGovernments, listTopics, listVotes, termGovernment, type Government, type VoteSummary } from "@/lib/api";
import { swornNote } from "@/lib/sworn";
import { repeatsKind } from "@/lib/voteKinds";
import { getT } from "@/i18n/server";
import styles from "./home.module.css";

/** k random items, so the search examples change between visits instead of always suggesting the same names. */
function pick<T>(xs: readonly T[], k: number): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a.slice(0, k);
}

/** The government in office and the vote that installed it, when the source has that vote. */
async function confidenceVote(): Promise<{ gov: Government; vote: VoteSummary } | null> {
  const gov = await listGovernments().then((r) => r.data.find((g) => !g.valid.valid_to), () => undefined);
  if (!gov?.confidence_vote) return null;
  return getVote(gov.confidence_vote).then((r) => ({ gov, vote: r.data }), () => null);
}

// U1: a start page for first-time visitors: one search box for any language, the laws the coalition and opposition
// fought over (the question a voter asks; before a new Knesset has a government, where its factions split), topics as the way in to "how did my party vote on...", and the sections.
export default async function Home({ searchParams }: PageProps<"/[lang]">) {
  const sp = await searchParams;
  const t = await getT();
  // the vote feed used to be the home page; keep its old links working
  if (sp.view || sp.cursor) redirect(t.href(`/votes?${new URLSearchParams(sp as Record<string, string>)}`));
  const d = t.d.home;
  const term = termNumber(sp.term);
  const contestedQuery = { term, stage: "third", motion_type: "adopt_bill", contested: "true", min_cast: "60", limit: "5" };
  const [topics, contested, opposed, status, current] = await Promise.all([
    listTopics(term), listVotes(contestedQuery), listVotes({ term, factions_opposed: "true", min_cast: "60", limit: "5" }),
    term ? null : getStatus().then((r) => r.data, () => null), term ? null : confidenceVote(),
  ]);
  // a new Knesset before its government: no coalition, so no contested votes; its latest votes where the factions
  // split (no bloc data on the vote date) get a section of their own, which goes away once the government is sworn in
  const split: VoteSummary[] = [];
  for (const v of opposed.data) {
    if (v.blocs || v.term !== opposed.data[0].term) break;
    split.push(v);
  }
  // its government may already be sworn in, with no vote held since
  const gov = split.length > 0 ? await termGovernment(split[0].term) : null;
  // between Knessets there are no contested votes yet: fall back to the latest final votes
  const feed = contested.data.length > 0 ? contested : await listVotes({ term, stage: "third", motion_type: "adopt_bill", limit: "5" });
  const top = [...topics.data].sort((a, b) => b.bills - a.bills).slice(0, 10);
  const ex = d.exampleQueries;
  const examples = pick([...pick(ex.members, 1), ...pick(ex.parties, 1), ...pick(ex.topics, 2)], 4);

  return (
    <div className={styles.home}>
      <section className={styles.hero}>
        <h1>{d.title}</h1>
        <p className={styles.lead}>{d.lead}</p>
        <SearchBox term={term} locale={t.locale} action={t.href("/search")} large
                   labels={{ placeholder: d.searchPh, label: t.d.nav.searchLabel, button: t.d.common.find, members: t.d.search.members, parties: t.d.search.factions, topics: t.d.search.topics, bills: t.d.search.bills, votes: t.d.search.votes, all: t.d.common.find }} />
        <p className="small muted">
          {d.examples}{" "}
          {examples.map((q, n) => <span key={q}>{n > 0 && " · "}<Link href={`/search?q=${encodeURIComponent(q)}${term ? "&term=" + term : ""}`}>{q}</Link></span>)}
        </p>
        {status && (
          <p className={`small ${styles.fresh}`}>
            {d.latestVote(t.date(status.coverage.last_vote_on))}
          </p>
        )}
        {term ? <p>{t.d.common.term(Number(term))}</p> : <NewTermNotice />}
      </section>

      {/* the ways in, before any list: on a phone they used to be ten screens down */}
      <nav aria-label={d.browse}>
        <ul className={styles.tiles}>
          {d.tiles.map((x) => (
            <li key={x.href}><Link href={sectionPath(x.href.slice(1), term)} className={styles.tile}><strong>{x.title}</strong><span className={`small muted ${styles.tileText}`}>{x.text}</span></Link></li>
          ))}
        </ul>
      </nav>

      {split.length > 0 && (
        <section>
          <h2 className="section-title">{d.splitTitle(split[0].term)}</h2>
          <p className="small muted" style={{ marginBottom: 8 }}>{d.splitLead(swornNote(gov, t))}</p>
          <VoteCards short>
            {split.map((v, i) => <VoteCard key={v.id} vote={v} term={term} brief={repeatsKind(split, i)} compact />)}
          </VoteCards>
          <p className="small" style={{ marginTop: 8 }}><Link href={sectionPath("votes", term)}>{t.d.votes.now.all(split[0].term)} →</Link></p>
        </section>
      )}

      <section>
        <h2 className="section-title">{contested.data.length > 0 ? d.contestedTitle : d.finalTitle}</h2>
        {feed.data.length === 0 && <p>{t.d.common.noVotesInView}</p>}
        <VoteCards short>
          {feed.data.map((v) => <VoteCard key={v.id} vote={v} term={term} compact />)}
        </VoteCards>
        <p className="small" style={{ marginTop: 8 }}>
          <Link href={`/votes?view=contested${term ? "&term=" + term : ""}`}>{t.d.votes.filters.contested} →</Link> · <Link href={`/votes?view=final${term ? "&term=" + term : ""}`}>{d.finalAll}</Link>
        </p>
      </section>

      {/* who installed the government in office: the vote a visitor looked for and did not find among the laws */}
      {current && (
        <section>
          <h2 className="section-title">{d.govTitle(current.gov.number)}</h2>
          <p className="small muted" style={{ marginBottom: 8 }}>{d.govLead(current.gov.prime_minister ? t.person(current.gov.prime_minister) : null)}</p>
          <VoteCards short>
            <VoteCard vote={current.vote} compact />
          </VoteCards>
        </section>
      )}

      <Follow />

      <section>
        <h2 className="section-title">{d.topicsTitle}</h2>
        <ul className={styles.topics}>
          {top.map((x) => (
            <li key={x.slug}><Link href={`/topics/${x.slug}${term ? "?term=" + term : ""}`} className="chip">{t.topic(x)}</Link></li>
          ))}
        </ul>
        <p className="small" style={{ marginTop: 8 }}><Link href={sectionPath("topics", term)}>{d.topicsAll}</Link></p>
      </section>

    </div>
  );
}
