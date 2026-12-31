import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Link from "@/components/Link";
import { TrackButton } from "@/components/TrackedMember";
import { Title } from "@/components/Title";
import { ChoiceMark, FactionName, He, NextPage, RateStat, Stat, Stats, Tabs, VoteLine, VoteList, withParams } from "@/components/ui";
import { getMember, getMemberKeyVotes, getMemberVotes, listTopics, NotFound } from "@/lib/api";
import { verdict, voteTally } from "@/lib/labels";
import { termRanges } from "@/lib/terms";
import { getT } from "@/i18n/server";
import styles from "./member.module.css";

async function load(idParam: string) {
  const id = Number(idParam);
  if (!Number.isInteger(id) || id <= 0) notFound();
  try {
    return { id, member: (await getMember(id)).data };
  } catch (e) {
    if (e instanceof NotFound) notFound();
    throw e;
  }
}

export async function generateMetadata({ params }: PageProps<"/[lang]/members/[id]">): Promise<Metadata> {
  const { member } = await load((await params).id);
  return { title: (await getT()).person(member) };
}

// U5: who this is and the short answer first (photo, party, one sentence), then the details. The vote list opens on
// final votes, the ones that made or did not make laws.
// R2: the page is about one Knesset, the member's latest unless ?term= names another ("all": the whole career). A
// reader asks how an MK votes now; "24.7% of 36,924 votes since 2003" answered another question. Under the sentence:
// the member on that Knesset's contested laws, "no record" included.
const TABS = ["final", "all", "deviated"] as const;
const KEY_SHOWN = 5;

export default async function MemberPage({ params, searchParams }: PageProps<"/[lang]/members/[id]">) {
  const { id, member } = await load((await params).id);
  const t = await getT();
  const d = t.d.member;
  const sp = await searchParams;
  const tab = TABS.find((x) => x === sp.tab) ?? (sp.deviated === "1" ? "deviated" : "final");
  const cursor = typeof sp.cursor === "string" ? sp.cursor : undefined;
  const topic = typeof sp.topic === "string" && sp.topic ? sp.topic : undefined;
  const filter = tab === "final" ? { stage: "third", motion_type: "adopt_bill" } : tab === "deviated" ? { deviated: "true" } : {};
  const terms = [...new Set(member.terms)].sort((a, b) => b - a);
  const latest = terms[0] ?? null;
  const term = sp.term === "all" ? null : terms.find((n) => String(n) === sp.term) ?? latest;
  const termParam = term === null ? "all" : String(term);   // kept in every link of the page
  const scope = term ? { term: String(term) } : {};
  const [votes, topics, scoped, key] = await Promise.all([
    getMemberVotes(id, { ...filter, ...scope, topic, cursor, limit: "30" }), listTopics(),
    term ? getMember(id, scope).then((r) => r.data) : member,
    // the first page only: the block is the short answer, not part of the list being paged through
    term && !cursor ? getMemberKeyVotes(id, { ...scope, limit: String(KEY_SHOWN) }).then((r) => r.data, () => null) : null,
  ]);
  const tabParam = tab === "final" ? undefined : tab;
  const s = scoped.stats;
  const base = `/members/${id}`;
  const name = t.person(member);
  const current = member.mandates.some((m) => !m.valid_to);
  const others = [member.name_he, t.locale !== "en" ? member.name_en : member.name_ru].filter((x) => x && x !== name);
  // the faction of the Knesset shown: the member's last one in it
  const faction = (term && [...member.factions].reverse().find((f) => f.faction.term === term)?.faction) || member.last_faction;
  const keyCounts = key && key.total > 0 ? [
    t.d.breakdown.counts({ for: key.counts.for ?? 0, against: key.counts.against ?? 0, abstain: key.counts.abstain ?? 0,
      present_not_voting: key.counts.present_not_voting ?? 0, other: key.counts.other ?? 0 }),
    key.counts.no_record ? `${t.d.participation.no_record}: ${key.counts.no_record}` : null,
  ].filter(Boolean).join(" · ") : null;

  return (
    <div className="stack">
      <header className={styles.head}>
        {member.photo_url && (
          <figure className={styles.photo}>
            {/* official portrait from the Knesset website, a 240 px copy served from our domain */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={member.photo_medium_url ?? member.photo_url} alt={name} width={120} height={150} referrerPolicy="no-referrer" />
            <figcaption className="small muted">{d.photoCredit}</figcaption>
          </figure>
        )}
        <div className={styles.who}>
          <p className="small muted">{d.kicker(termRanges(member.terms))}</p>
          <h1 className={styles.name} dir="auto">{name}</h1>
          {others.length > 0 && (
            <p className="muted">{others.map((o, n) => <span key={o}>{n > 0 && " · "}{o === member.name_he ? <He>{o}</He> : o}</span>)}</p>
          )}
          {faction && (
            <p>{term && term !== latest ? d.factionIn(term) : current ? d.currentFaction : d.lastFaction}{" "}
              <Link href={`/factions/${faction.id}?term=${faction.term}`}><FactionName f={faction} /></Link>
              {(!term || term === latest) && <span className="small muted"> · {t.d.common.term(faction.term)}</span>}
            </p>
          )}
          <TrackButton member={{ id, name }} labels={t.d.tracking} />
        </div>
      </header>

      {terms.length > 1 && (
        <p className={`small ${styles.terms}`}>
          <span className="muted">{t.d.common.termLabel}: </span>
          {terms.map((n) => (n === term ? <strong key={n} className="num">{n}</strong>
            : <Link key={n} href={withParams(base, { term: String(n) })} scroll={false} className="num">{n}</Link>))}
          {term === null ? <strong>{t.d.common.allTerms}</strong> : <Link href={withParams(base, { term: "all" })} scroll={false}>{t.d.common.allTerms}</Link>}
        </p>
      )}
      {/* a new Knesset's MK before its first vote: "0% of 0" would read as a missing record */}
      <p className={styles.summary}>
        {s.participation.denominator === 0 ? d.noRecordsYet : d.part({
          term, cast: t.num(s.participation.numerator), avail: t.num(s.participation.denominator), pct: t.pct(s.participation) })}
      </p>

      {/* a minister rarely votes: without the post, "no record" below reads as neglect */}
      {term && scoped.posts && scoped.posts.length > 0 && (
        <p className="small">
          <span className="muted">{d.posts} </span>
          {scoped.posts.map((p, n) => (
            <span key={`${p.duty_he}-${p.valid_from}`}>
              {n > 0 && "; "}
              {t.locale === "he" ? <He>{p.duty_he ?? d.postKind[p.kind]}</He>
                : <>{d.postKind[p.kind] ?? d.postKind.other}{p.duty_he && p.kind !== "prime_minister" && <> (<He>{p.duty_he}</He>)</>}</>}
              <span className="muted">, {t.period(p.valid_from, p.valid_to)}</span>
            </span>
          ))}
        </p>
      )}

      {key && key.total > 0 && (
        <section className="card" aria-labelledby="key-votes">
          <h2 id="key-votes" className="section-title">{d.keyTitle}</h2>
          <p className="small muted">{d.keyLead(key.term)}</p>
          <p className={styles.keyCounts}>{d.keyOf(key.total)} <strong className="num">{keyCounts}</strong></p>
          {key.total > key.votes.length && <p className="small muted">{d.keyLatest}</p>}
          <ul className={styles.key}>
            {key.votes.map((v) => {
              const out = verdict(v.vote, t);
              const tally = voteTally(v.vote, t);
              return (
                <li key={v.vote.id}>
                  <span className={styles.keyChoice} data-none={v.choice ? undefined : ""}>
                    <ChoiceMark choice={v.choice} text={t.ballot(v.choice, v.participation)} />
                  </span>
                  <span className={styles.keyVote}>
                    <Link href={`/votes/${v.vote.id}?term=${v.vote.term}`}><Title he={v.vote.title_he} t={v.vote} compact /></Link>
                    <span className="small muted">{t.date(v.vote.occurred_on)}{out && ` · ${out.text} · ${tally.note ? tally.summary : tally.source}`}</span>
                  </span>
                </li>
              );
            })}
          </ul>
          {key.counts.no_record ? <p className="small muted">{d.keyNote}</p> : null}
          <p className="small"><a href="#votes">{d.keyAll}</a></p>
        </section>
      )}

      <section id="votes">
        <h2 className="section-title">{d.votes}</h2>
        <Tabs items={[
          { href: withParams(base, { term: termParam, topic }), label: d.tabFinal, current: tab === "final" },
          { href: withParams(base, { term: termParam, tab: "all", topic }), label: d.tabAll, current: tab === "all" },
          { href: withParams(base, { term: termParam, tab: "deviated", topic }), label: `${d.tabDeviated} · ${s.deviation_from_faction.numerator}`, current: tab === "deviated" },
        ]} />
        {/* R7: a topic filter — "how did my MK vote on housing" — as a plain GET form, so the URL is shareable */}
        <form className="search" action={t.href(base)}>
          {termParam && <input type="hidden" name="term" value={termParam} />}
          {tabParam && <input type="hidden" name="tab" value={tabParam} />}
          <select name="topic" defaultValue={topic ?? ""} aria-label={d.topicFilter}>
            <option value="">{d.topicFilter}: {t.d.common.all}</option>
            {topics.data.map((x) => <option key={x.slug} value={x.slug}>{t.topic(x)}</option>)}
          </select>
          <button type="submit">{t.d.common.show}</button>
        </form>
        {tab === "final" && <p className="small muted" style={{ marginBottom: 8 }}>{d.finalHint}</p>}
        <VoteList>
          {votes.data.map((v) => (
            <VoteLine key={v.vote.id} vote={v.vote}>
              <ChoiceMark choice={v.choice} text={t.ballot(v.choice, v.participation)} />
              <span className="small muted">
                {v.faction ? <FactionName f={v.faction} /> : t.d.common.factionUnknown}: {t.d.majority[v.faction_majority]}
              </span>
              {v.speeches ? <span className="small">{t.d.sides.speeches(v.speeches)}</span> : null}
            </VoteLine>
          ))}
        </VoteList>
        {votes.data.length === 0 && <p className="muted">{d.noVotes}</p>}
        <NextPage href={votes.next_cursor ? withParams(base, { term: termParam, tab: tabParam, topic, cursor: votes.next_cursor }) : null} />
      </section>

      <Stats>
        {/* none in a new Knesset whose votes all predate its government: "0 of 0" says nothing */}
        {s.with_coalition.denominator > 0 && <RateStat label={d.withCoalition} rate={s.with_coalition} unit={d.withCoalitionUnit} />}
        <RateStat label={d.deviation} rate={s.deviation_from_faction} unit={d.deviationUnit} />
        <RateStat label={d.participation} rate={s.participation} unit={d.participationUnit} />
        <Stat label={d.bills} value={s.bills_initiated} detail={d.billsDetail(s.bills_joined)} />
      </Stats>
      <p className="small"><Link href={`/compare?kind=members&a=${id}${term ? "&term=" + term : ""}`}>{d.compareLink}</Link></p>
      <p className="note">{d.note}</p>

      <section className="card">
        <h2 className="section-title">{d.factions}</h2>
        <div className="table-scroll">
          <table>
            <thead><tr><th>{d.faction}</th><th>{d.term}</th><th>{d.period}</th></tr></thead>
            <tbody>
              {member.factions.map((f) => (
                <tr key={`${f.faction.id}-${f.valid_from}`}>
                  <td><Link href={`/factions/${f.faction.id}?term=${f.faction.term}`}><FactionName f={f.faction} he="inline" /></Link></td>
                  <td className="num">{f.faction.term}</td>
                  <td className="small">{t.period(f.valid_from, f.valid_to)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
