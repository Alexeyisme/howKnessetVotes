import { termNumber } from "@/lib/termScope";
import type { Metadata } from "next";
import { MatchQuiz } from "@/components/MatchQuiz";
import { latestFull, sharedQuestions, MIN_COMPARABLE, type MatchParty, type MatchSide, type MatchVote, type Stand } from "@/lib/match";
import { getVote, matchCandidates, type ProseText } from "@/lib/api";
import { verdict } from "@/lib/labels";
import { getT } from "@/i18n/server";
import { About } from "@/components/About";
import Link from "@/components/Link";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getT()).d.match.title };
}

export default async function MatchPage({ searchParams }: PageProps<"/[lang]/match">) {
  const t = await getT();
  const d = t.d.match;
  const sp = await searchParams;
  const selected = termNumber(sp.term);
  const { data: pool } = await matchCandidates(selected);
  const current = latestFull(pool);
  const currentIds = current.map(v => v.id);
  const ids = sharedQuestions(pool, sp.q);
  // Eligible IDs alone cannot establish that this selection was ever a published quiz.
  const linkedSet = ids !== null && sp.q !== currentIds.join(",");
  const details = await Promise.all((ids ?? currentIds).map(id => getVote(id).then(r => r.data)));
  const parties = new Map<number, MatchParty>();
  const votes: MatchVote[] = details.map((v) => {
    const out = verdict(v, t);
    const stands: Record<number, Stand> = {};
    for (const f of v.by_faction) {
      stands[f.faction_id] = f.ambiguous_records ? "ambiguous" : f.majority;
      if (!parties.has(f.faction_id)) parties.set(f.faction_id, { id: f.faction_id, name: t.faction(f) });
    }
    const described = v.bills.find((b) => b.about);
    const sides = v.bills.find((b) => b.sides?.argument_for && b.sides.argument_against)?.sides;
    const side = (a: ProseText & { speakers: number }): MatchSide => {
      const tr = t.locale !== "he" ? a.text : null;
      return { text: tr ?? a.text_he, he: !tr, made: t.d.sides.made(a.speakers) };
    };
    return { id: v.id, date: t.date(v.occurred_on), title_he: v.title_he, title: t.locale !== "he" ? v.title ?? null : null, outcome: out?.text ?? "", line: t.d.rc.line(v.roll_call.for, v.roll_call.against, v.roll_call.abstain), stands,
             about: described?.about ? <About about={described.about} bill={described.id} /> : null,
             sides: sides?.argument_for && sides.argument_against ? { for: side(sides.argument_for), against: side(sides.argument_against) } : null };
  });
  const answers = typeof sp.a === "string" && ids ? sp.a : "";

  return (
    <div className="stack">
      <header className="page-head"><h1>{d.title}</h1></header>
      {votes.length === 0 ? <p className="muted">{t.d.common.noVotes}</p> : (
        <>
          {linkedSet ? <p className="note"><strong>{t.d.common.term(details[0].term)}</strong> · {d.linkedSet}{" "}
                      <Link href={selected ? `/match?term=${selected}` : "/match"}>{d.current}</Link></p>
                  : <p className="muted">{d.lead(votes.length, details[0].term, current.filter(v => v.pairs.length).length)}</p>}
          <details className="small muted">
            <summary style={{ cursor: "pointer" }}>{d.how}</summary>
            {!linkedSet && <p>{d.selection}</p>}
            <p>{d.scoring(MIN_COMPARABLE)}</p>
          </details>
          {votes.length < MIN_COMPARABLE && <p className="note">{d.few}</p>}
          <MatchQuiz term={details[0].term} key={votes.map((v) => v.id).join(",")} votes={votes} parties={[...parties.values()]} initial={answers} linkedSet={linkedSet}
                     initialStep={typeof sp.step === "string" ? sp.step : ""} locale={t.locale}
                     labels={{ question: d.question, yes: d.yes, no: d.no, skip: d.skip, resultTitle: linkedSet ? d.linkedResultTitle : d.resultTitle,
                               progress: votes.map((_, i) => d.progress(i + 1, votes.length)),
                               agree: Array.from({ length: votes.length + 1 }, (_, m) => Array.from({ length: m + 1 }, (_, n) => d.agree(n, m))),
                               again: d.again, share: d.share, copied: d.copied, yours: d.yours, passed: d.passed,
                               back: d.back, edit: d.edit, finish: d.finish, unranked: d.unranked, tied: d.tied,
                               agreed: d.agreed, differed: d.differed, excluded: d.excluded, noItems: d.noItems,
                               partyChoice: d.partyChoice, review: d.review, stand: d.stand,
                               insufficient: votes.length < MIN_COMPARABLE ? d.few : d.insufficient(MIN_COMPARABLE),
                               coverage: Array.from({ length: votes.length + 1 }, (_, n) => d.coverage(n, votes.length)),
                               choice: t.d.choice, sidesFor: t.d.sides.for, sidesAgainst: t.d.sides.against, sidesNote: t.d.sides.note, aiSummary: t.d.common.aiSummary }} />
        </>
      )}
    </div>
  );
}
