import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Link from "@/components/Link";
import { AlignmentBadge, FactionName, MemberChip, MemberGrid, RateStat, Stat, Stats, withParams } from "@/components/ui";
import { feedSelection, VoteFeed } from "@/components/VoteFeed";
import { getFaction, getParty, listMembers, listVotes, NotFound } from "@/lib/api";
import { termNumber } from "@/lib/termScope";
import { getT } from "@/i18n/server";

async function load(slug: string) {
  try {
    return (await getParty(slug)).data;
  } catch (e) {
    if (e instanceof NotFound) notFound();
    throw e;
  }
}

export async function generateMetadata({ params }: PageProps<"/[lang]/parties/[slug]">): Promise<Metadata> {
  return { title: (await getT()).party(await load((await params).slug)) };
}

// A term may contain successive or overlapping lists. The feed spans them all. Rosters
// and cohesion belong to individual factions and must never default to a different term.
export default async function PartyPage({ params, searchParams }: PageProps<"/[lang]/parties/[slug]">) {
  const { slug } = await params;
  const sp = await searchParams;
  const p = await load(slug);
  const t = await getT();
  const d = t.d.parties;
  const base = `/parties/${slug}`;
  const terms = [...p.terms].reverse();
  const latest = terms[0];
  const requested = termNumber(sp.term);
  const { picked, cursor } = feedSelection(sp);
  let term = requested ? Number(requested) : latest;
  // Before a new Knesset holds its first final vote, only the unscoped landing page falls back.
  if (!requested && !picked && !cursor && terms.length > 1 && p.factions.some(f => f.term === latest && !f.valid.valid_to)) {
    const finals = await listVotes({ term: String(latest), stage: "third", motion_type: "adopt_bill", limit: "1" });
    if (!finals.data.length) term = terms[1];
  }
  const lists = p.factions.filter(f => f.term === term);
  const withRecords = lists.filter(f => f.roll_call_records > 0);
  const single = lists.length === 1 ? lists[0] : null;
  // For a split term each dated list links directly to its own members and statistics.
  const [faction, members] = single
    ? await Promise.all([
        getFaction(single.id).then((r) => r.data),
        listMembers({ faction: String(single.id) }).then((r) => r.data),
      ])
    : [null, []];
  const closed = !!single?.valid.valid_to;
  // /members supplies portraits but can omit former MKs without any roll-call records.
  const profiles = new Map(members.map(m => [m.id, m]));
  const membership = new Map(faction?.members.filter(m => closed || !m.valid_to).map(m => [m.person_id, m]));
  const roster = [...membership].map(([id, m]) => profiles.get(id) ?? { id, ...m });
  const membersLabel = closed ? t.d.factions.membersEver : d.members;

  return (
    <div className="stack">
      <header className="page-head">
        <p className="small muted">{d.kicker}</p>
        <h1>{t.party(p)}</h1>
        {t.locale !== "he" && <p className="muted he" lang="he" dir="rtl" style={{ textAlign: "start" }}>{p.name_he}</p>}
        {terms.length > 0 && (terms.length > 1 || !lists.length) && (
          <p className="small" style={{ marginTop: 8 }}>
            <span className="muted">{t.d.common.termLabel}: </span>
            {terms.map((n, i) => (
              <span key={n}>
                {i > 0 && " · "}
                {n === term ? <strong className="num">{n}</strong>
                  : <Link href={withParams(base, { term: String(n), view: picked?.key })} scroll={false} className="num">{n}</Link>}
              </span>
            ))}
          </p>
        )}
        {!requested && term !== latest && <p className="note small">{d.earlierTerm(latest, term)}</p>}
        {lists.length === 0 && <p className="note">{term ? d.noFaction(term) : t.d.common.noVotes}</p>}
        {lists.map(f => (
          <p key={f.id} style={{ marginTop: 8 }}>
            {single && <>{d.current(term)}: </>}
            <Link href={`/factions/${f.id}?term=${term}`}><FactionName f={f} /></Link>
            {f.parties.length > 1 && <span className="small muted"> · {f.parties.map(x => t.party(x)).join(" + ")}</span>}
            <span className="small muted" style={{ display: "block" }}>
              {t.period(f.valid.valid_from, f.valid.valid_to)} · {single && !closed
                ? <>{d.members}: {t.num(roster.length)}</>
                : <>{t.d.factions.membersEver}: {t.num(f.members_ever)}</>}
            </span>
            {f.alignment_last && <> {f.valid.valid_to && <span className="small muted">{d.roleAtEnd} </span>}<AlignmentBadge role={f.alignment_last} /></>}
            {!f.roll_call_records && <span className="small muted" style={{ display: "block" }}>{d.noRecords}</span>}
          </p>
        ))}
      </header>

      {withRecords.length > 0 && (
        <section>
          <h2 className="section-title">{single ? d.votesTitle : d.votesByList}</h2>
          <VoteFeed base={base} sp={sp} factions={withRecords} defaultView="contested" fallback="final" compact
                    filter={{ term: String(term) }} keep={{ term: String(term) }} />
          {withRecords.map(f => (
            <p key={f.id} className="small" style={{ marginTop: 8 }}>
              {!single && <><FactionName f={f} /> ({t.period(f.valid.valid_from, f.valid.valid_to)}) · </>}
              <Link href={`/factions/${f.id}?term=${term}&split=1`}>{t.d.faction.tabSplit} →</Link> · <Link href={`/factions/${f.id}?term=${term}`}>{d.allVotes}</Link>
            </p>
          ))}
        </section>
      )}

      {roster.length > 0 && (
        <section>
          <h2 className="section-title">{membersLabel} · {t.d.common.term(term)}</h2>
          <MemberGrid>
            {roster.map(m => <MemberChip key={m.id} m={m} term={String(term)} />)}
          </MemberGrid>
        </section>
      )}

      {faction && (
        <Stats>
          <Stat label={membersLabel} value={t.num(roster.length)}
                detail={<>{!closed && <>{t.d.faction.members(faction.members_ever)} · </>}{t.period(faction.valid.valid_from, faction.valid.valid_to)}</>} />
          <RateStat label={t.d.faction.cohesion} rate={faction.stats.cohesion} unit={t.d.faction.cohesionUnit} />
          <Stat label={t.d.faction.votesWithMembers} value={t.num(faction.stats.votes_with_members)} />
        </Stats>
      )}

      <details className="card">
        <summary className="section-title" style={{ cursor: "pointer", marginBottom: 0 }}>{d.history}</summary>
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead><tr><th>{d.term}</th><th>{d.faction}</th><th>{d.role}</th><th className="num">{d.members}</th><th>{d.period}</th></tr></thead>
            <tbody>
              {[...p.factions].reverse().map((f) => (
                <tr key={f.id}>
                  <td className="num">{f.term}</td>
                  <td><Link href={`/factions/${f.id}?term=${f.term}`}><FactionName f={f} full he="title" /></Link>
                    {f.parties.length > 1 && <span className="small muted"> · {f.parties.map((x) => t.party(x)).join(" + ")}</span>}</td>
                  <td>{f.alignment_last && <AlignmentBadge role={f.alignment_last} />}</td>
                  <td className="num">{f.members_ever}</td>
                  <td className="small">{t.period(f.valid.valid_from, f.valid.valid_to)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted" style={{ marginTop: 8 }}>{t.d.blocs.note}</p>
      </details>
    </div>
  );
}
