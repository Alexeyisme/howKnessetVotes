import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Link from "@/components/Link";
import { TrackedMember } from "@/components/TrackedMember";
import { BallotTable, type BallotRow } from "@/components/BallotTable";
import { Clamp } from "@/components/Clamp";
import { Follow } from "@/components/Follow";
import { ShareButton } from "@/components/ShareButton";
import { Sides } from "@/components/Sides";
import { Summary, Title, titleText } from "@/components/Title";
import { FactionBreakdown, Legend } from "@/components/FactionBreakdown";
import { getBallots, getBill, getVote, NotFound, type Ballot, type BillDetail, type Counts, type FactionNames, type VoteDetail } from "@/lib/api";
import { bidiSafe, FEW_VOTES, fold, missingRollCallText, verdict, voteTally } from "@/lib/labels";
import { speakerRound } from "@/lib/speaker";
import { KIND_SOURCE, voteKind } from "@/lib/voteKinds";
import { voteKindText } from "@/i18n/content/voteKinds";
import { phrase, subjectText } from "@/i18n/content/votePhrases";
import { getT, type T } from "@/i18n/server";
import styles from "./vote.module.css";

async function load(idParam: string) {
  const id = Number(idParam);
  if (!Number.isInteger(id) || id <= 0) notFound();
  try {
    const [vote, ballots] = await Promise.all([getVote(id), getBallots(id)]);
    return { vote: vote.data, ballots: ballots.data, bill: await finalBill(vote.data) };
  } catch (e) {
    if (e instanceof NotFound) notFound();
    throw e;
  }
}

/** On a final vote on one bill: the bill, for what it says and what the debate said (as on the home page cards). The
 *  vote page still renders without it. */
async function finalBill(vote: VoteDetail): Promise<BillDetail | null> {
  if (vote.stage !== "third" || vote.motion_type !== "adopt_bill" || vote.bills.length !== 1) return null;
  return getBill(vote.bills[0].id).then((r) => r.data, () => null);
}

/** What the law does (the official summary, else the sponsors' explanatory notes) and the two sides of the plenum
 *  debate; when the debate has no argument for one side, its summary instead. The full debate is on the bill page.
 *  Every model-written text says so next to it and links the document it was written from, as on the bill page. */
async function AboutBill({ bill, vote }: { bill: BillDetail; vote: VoteDetail }) {
  const t = await getT();
  const sides = vote.bills[0].sides;
  const page = `/votes/${vote.id}`;
  const about = bill.summary_he ? { he: bill.summary_he, text: bill.summary, origin: bill.summary_origin, title: t.d.bill.summaryTitle }
    : bill.explanation_he ? { he: bill.explanation_he, text: bill.explanation, origin: bill.explanation_origin, title: t.d.bill.explanationTitle } : null;
  const bothSides = !!(sides?.argument_for && sides.argument_against);
  if (!about && !bothSides && !bill.debate) return null;
  const report = <Link href={`/suggest?page=${page}`} prefetch={false} rel="nofollow">{t.d.common.report}</Link>;
  const transcripts = bill.debate?.sources ?? [];
  return (
    <section className="card" aria-labelledby="about">
      <h2 id="about" className="section-title">{t.d.vote.aboutBill}</h2>
      {about && (
        <>
          <h3 className={styles.sub}>{about.title}</h3>
          <Summary he={about.he} text={about.text} origin={about.origin} page={page} />
          {!bill.summary_he && (
            <p className="small muted">
              {t.d.bill.explanationNote}
              {bill.explanation_source_url && <> · <a href={bill.explanation_source_url} rel="noopener">{t.d.bill.explanationSource}</a></>}
              {" · "}{report}
            </p>
          )}
        </>
      )}
      {(bothSides || bill.debate) && (
        <>
          <h3 className={styles.sub}>{t.d.bill.debateTitle}</h3>
          {bothSides ? <Sides sides={sides!} />
            : <Summary he={bill.debate!.summary.text_he} text={bill.debate!.summary.text} origin={bill.debate!.summary.text_origin} page={page} />}
          {sides && <p className="small muted num" style={{ marginTop: 6 }}>{t.d.sides.counts(sides.speakers, sides.reservations)}</p>}
          <p className="small muted" style={{ marginTop: 6 }}>
            {bothSides ? t.d.sides.note : t.d.bill.debateShort}{" "}
            {transcripts.length > 0 && <>{t.d.bill.debateSources(transcripts.length)}:{" "}
              {transcripts.map((u, n) => <span key={u}>{n > 0 && ", "}<a href={u} rel="noopener">{n + 1}</a></span>)}{" · "}</>}
            {report}
          </p>
        </>
      )}
      <p className="small" style={{ marginTop: 8 }}><Link href={`/bills/${bill.id}?term=${vote.term}`}>{t.d.vote.debateMore} →</Link></p>
    </section>
  );
}

export async function generateMetadata({ params }: PageProps<"/[lang]/votes/[id]">): Promise<Metadata> {
  const { vote } = await load((await params).id);
  const t = await getT();
  return { title: `${titleText(vote.title_he, vote, t.locale)} — ${t.date(vote.occurred_on)}` };
}

async function Tally({ c }: { c: Counts }) {
  const d = (await getT()).d.rc;
  const tiles = [
    { label: d.for, n: c.for, cls: styles.for },
    { label: d.against, n: c.against, cls: styles.against },
    { label: d.abstained, n: c.abstain, cls: styles.abstain },
    { label: d.present, n: c.present_not_voting, cls: "" },
  ];
  return (
    <dl className={styles.tally}>
      {tiles.map((x) => (
        <div key={x.label} className={styles.tile}>
          <dt className="small muted"><span className={`${styles.dot} ${x.cls}`} aria-hidden />{x.label}</dt>
          <dd className={styles.big}>{x.n}</dd>
        </div>
      ))}
    </dl>
  );
}

const PLENUM = 120;

/** for | abstain | against on a track of all 120 seats: the empty part is the members with no vote cast. */
function PlenumBar({ c, label }: { c: Pick<Counts, "for" | "against" | "abstain">; label: string }) {
  const segs = [[c.for, styles.for], [c.abstain, styles.abstain], [c.against, styles.against]] as const;
  return (
    <span className={styles.plenum} role="img" aria-label={label}>
      {segs.map(([n, cls], i) => n > 0 && <span key={i} className={`${styles.seg} ${cls}`} style={{ width: `${(100 * n) / PLENUM}%` }} />)}
    </span>
  );
}

/** One bloc's cast votes, with its name and the counts next to the bar. */
async function BlocBar({ label, c }: { label: string; c: { for: number; against: number; abstain: number } }) {
  const d = (await getT()).d.rc;
  return (
    <div className={styles.bloc}>
      <span className={styles.blocName}>{label}</span>
      <PlenumBar c={c} label={`${label}: ${d.line(c.for, c.against, c.abstain)}`} />
      <span className="small num muted">{d.line(c.for, c.against, c.abstain)}</span>
    </div>
  );
}

/** Ballots as localized rows for the client-side table; "deviates" = a cast vote unlike its faction's majority choice. */
function ballotRows(vote: VoteDetail, ballots: Ballot[], t: T): BallotRow[] {
  const majority = new Map(vote.by_faction.map((f) => [f.faction_id, f.majority]));
  return ballots.map((b) => {
    const name = t.person(b);
    const fm = b.faction_id != null ? majority.get(b.faction_id) : undefined;
    const faction = b.faction_id
      ? t.faction({ name_he: b.faction_name_he ?? "", name_ru: b.faction_name_ru, short_ru: b.faction_short_ru, name_en: b.faction_name_en, short_en: b.faction_short_en,
          name_ar: b.faction_name_ar, short_ar: b.faction_short_ar, short_he: b.faction_short_he })
      : "—";
    return {
      id: b.person_id, href: t.href(`/members/${b.person_id}?term=${vote.term}`), name, nameHe: name !== b.name_he ? b.name_he : null,
      search: fold([b.name_he, b.name_ru, b.name_en, b.name_ar].filter(Boolean).join(" ")),
      factionId: b.faction_id, faction, factionHe: b.faction_name_he && faction !== b.faction_name_he ? b.faction_name_he : null,
      factionHref: b.faction_id ? t.href(`/factions/${b.faction_id}?term=${vote.term}`) : null, ambiguous: b.faction_ambiguous,
      choice: b.choice, label: t.ballot(b.choice, b.participation),
      deviates: !!b.choice && (fm === "for" || fm === "against" || fm === "abstain") && b.choice !== fm,
      note: b.counted_in_official_total === false ? t.d.ballots.notCounted : null,
      code: b.source === "knesset_votes_legacy" ? `Votes.svc ${b.source_result_code}` : String(b.source_result_code),
    };
  });
}

export default async function VotePage({ params, searchParams }: PageProps<"/[lang]/votes/[id]">) {
  const { vote, ballots, bill } = await load((await params).id);
  const t = await getT();
  const d = t.d.vote;
  const scoped = (await searchParams).term === String(vote.term);
  const time = t.time(vote.occurred_at);
  const hint = vote.motion_type ? t.d.motionHint[vote.motion_type] : undefined;
  const rc = vote.roll_call;
  const hasRollCall = rc.total_records > 0;
  const outcome = verdict(vote, t);
  // a Speaker's election held as several votes: this one has no outcome of its own, the day's votes are shown together
  const round = await speakerRound(vote);
  const candidate = round?.find((r) => r.vote.id === vote.id)?.candidate;
  const silent = vote.factions_without_records ?? [];
  const missing = vote.members_without_records ?? [];
  const factionNames = new Map([...vote.by_faction, ...silent].map(f => [f.faction_id, t.faction(f)]));
  // on a phone a long title folds to four lines (components/Clamp), so the outcome stays on the first screen
  const longTitle = titleText(vote.title_he, vote, t.locale).length > 110;
  const fs = vote.faction_sides;
  const sidesNamed = !!fs?.opposed && !!fs.for_factions?.length && !!fs.against_factions?.length;
  const sideNames = (xs: FactionNames[]) => xs.map((f) => t.faction(f)).join(", ");
  // the question and a numbered subject in the UI language (a closed list and patterns, i18n/content/votePhrases.ts)
  const subjectTr = subjectText(vote.subject_he, t.locale), questionTr = phrase(vote.question_he, t.locale);
  const subjectsDiffer = !!round && new Set(round.map((r) => r.vote.subject_he ?? "")).size === round.length;
  const stageHint = vote.stage ? t.d.stageHint[vote.stage] : undefined;
  // votes not on a bill: what this kind of vote decides, from the law or the Rules of Procedure it links to
  const kind = vote.bills.length === 0 ? voteKind(vote) : null;
  const kindText = kind ? voteKindText(t.locale, kind) : null;
  const { counts, cast, source, rawLine, note } = voteTally(vote, t);
  const provenance = (
    <>
      <p className="small muted">{t.d.rc.cast120(cast)}{vote.official_totals
        ? (outcome?.derived ? ` · ${source}` : d.official) : d.derived}</p>
      {(rawLine || note) && (
        <p className="small" style={{ marginTop: 6 }}>
          {rawLine && <>{d.rollCallLabel} · <span className="num">{rawLine}</span>. </>}
          {note}{" "}<a href="#numbers">{d.numbers}</a>
        </p>
      )}
    </>
  );
  const rows = hasRollCall ? ballotRows(vote, ballots, t) : [];
  const factionOptions = vote.by_faction.map((f) => ({ id: f.faction_id, name: t.faction(f) }));

  return (
    <article>
      <header className={styles.head}>
        <p className="small muted">{d.meta(`${t.date(vote.occurred_on)}${time ? `, ${time}` : ""}`, vote.term, vote.id)}</p>
        {vote.occurred_basis && vote.source_occurred_on && (
          <p className="small muted">
            {vote.occurred_basis === "ballot_times"
              ? d.datedBy.ballot_times(`${t.date(vote.source_occurred_on)}${vote.source_occurred_at ? `, ${t.time(vote.source_occurred_at)}` : ""}`)
              : d.datedBy.sitting_order(t.date(vote.source_occurred_on), t.date(vote.occurred_on))}
          </p>
        )}
        {vote.title_basis && vote.source_title_he && (
          <p className="small muted">
            {/* the source's title on a line of its own: Hebrew wrapped inside a sentence in another script reads out of order */}
            {d.titledBy}
            <span className="he" lang="he" dir="rtl" style={{ display: "block" }}>{bidiSafe(vote.source_title_he)}</span>
            {d.titledByWhy}
          </p>
        )}
        <div className={styles.badges}>
          {/* "outside the readings" and "other decision" say nothing: the kind of vote does, where it is known */}
          {vote.stage && vote.stage !== "not_applicable" && <span className="badge">{t.d.stage[vote.stage]}</span>}
          {vote.motion_type && vote.motion_type !== "other" && <span className="badge">{t.d.motion[vote.motion_type]}</span>}
          {/* the motion's badge already says it for a vote on a government */}
          {kindText && kind !== "confidence" && <span className="badge">{kindText.title}</span>}
          <span className="badge">{t.d.methodBadge(t.d.method[vote.method] ?? vote.method)}</span>
          {vote.status !== "valid" && <span className="badge">{d.status(vote.status)}</span>}
        </div>
        {longTitle
          ? <Clamp more={d.fullTitle} less={d.lessTitle}><Title as="h1" he={vote.title_he} t={vote} className={styles.title} page={`/votes/${vote.id}`} /></Clamp>
          : <Title as="h1" he={vote.title_he} t={vote} className={styles.title} page={`/votes/${vote.id}`} />}
        {/* like the title: the UI language first, the Hebrew original under it */}
        {subjectTr && <p className={styles.subjectTr}>{subjectTr}</p>}
        {vote.subject_he && <p className={`${styles.subject} he`} lang="he" dir="rtl" data-second={subjectTr ? "" : undefined}>{bidiSafe(vote.subject_he)}</p>}
        {candidate && t.locale !== "he" && (
          <p style={{ marginTop: 6 }}>{d.round.candidate} <Link href={`/members/${candidate.person_id}?term=${vote.term}`}>{t.person(candidate)}</Link></p>
        )}
        {round && (
          <div className={styles.verdict}>
            <p><strong>{d.round.one(round.length)}</strong><span className="num">{d.resultLine(counts.for, counts.against, counts.abstain)}</span></p>
            <PlenumBar c={counts} label={t.d.rc.cast120(cast)} />
            {provenance}
            <p className="small" style={{ marginTop: 4 }}>{d.round.lead(round.length)}</p>
            <ul className={styles.round}>
              {round.map((r) => {
                // the candidate's name; else the source's subject when it tells the votes apart ("הצבעה" does not)
                const label = r.candidate ? t.person(r.candidate)
                  : r.vote.subject_he && subjectsDiffer ? <span className="he" lang="he" dir="rtl">{bidiSafe(r.vote.subject_he)}</span> : d.round.voteNo(r.vote.id);
                return (
                  <li key={r.vote.id}>
                    {r.vote.id === vote.id ? <strong>{label}</strong> : <Link href={`/votes/${r.vote.id}?term=${vote.term}`}>{label}</Link>}
                    {" — "}<span className="num">{voteTally(r.vote, t).summary}</span>
                    {r.vote.id === vote.id && <span className="muted"> ({d.round.current})</span>}
                  </li>
                );
              })}
            </ul>
            {rc.present_not_voting > 0 && <p className="small muted">{d.round.present(rc.present_not_voting)}</p>}
          </div>
        )}
        {!round && outcome && (
          <div className={styles.verdict} data-accepted={outcome.accepted ? "yes" : "no"}>
            <p><strong>{outcome.text}</strong><span className="num">{d.resultLine(counts.for, counts.against, counts.abstain)}</span></p>
            {/* the whole plenum as the track: 5 for, 0 against reads as a low-turnout vote, not as a landslide */}
            <PlenumBar c={counts} label={t.d.rc.cast120(cast)} />
            {provenance}
            {/* who stood where, with the outcome: the table below has the detail */}
            {vote.blocs?.contested && <p className={`small num ${styles.who}`}><strong>{t.d.blocs.short(vote.blocs.coalition, vote.blocs.opposition)}</strong></p>}
            {sidesNamed && (
              <>
                <p className={`small ${styles.who}`}><strong>{t.d.rc.for}:</strong> {sideNames(vote.faction_sides!.for_factions!)}</p>
                <p className={`small ${styles.who}`}><strong>{t.d.rc.against}:</strong> {sideNames(vote.faction_sides!.against_factions!)}</p>
              </>
            )}
          </div>
        )}
        <TrackedMember rows={rows} locale={t.locale} labels={t.d.tracking} membersHref={t.href(`/members?term=${vote.term}`)}
          noRollCall={hasRollCall ? null : missingRollCallText(vote.method, t)}
          uncertain={t.d.topic.uncertain} note={t.d.breakdown.noRecordsNote} noRecord={t.d.participation.no_record}
          missing={missing.map(m => ({ id: m.person_id, name: t.person(m), href: t.href(`/members/${m.person_id}?term=${vote.term}`),
                                     faction: m.faction_id ? factionNames.get(m.faction_id) : undefined }))} />
        {!round && outcome && cast > 0 && cast < FEW_VOTES && (
          <p className="small muted" style={{ marginTop: 8 }}>{d.quorum(cast)} <Link href="/about/glossary#quorum">{t.d.common.glossaryLink}</Link></p>
        )}
        {/* a visitor who came by a link to this one vote: where to go from here */}
        <nav className={styles.next} aria-label={d.next.label}>
          {vote.bills.length === 1 && <Link href={`/bills/${vote.bills[0].id}?term=${vote.term}`}>{d.next.bill}</Link>}
          <Link href={`/votes?on=${vote.occurred_on}${scoped ? "&term=" + vote.term : ""}`}>{d.next.day(t.date(vote.occurred_on))}</Link>
          <Link href={`/match?term=${vote.term}`}>{t.d.nav.match}</Link>
          <ShareButton label={d.next.share} copied={d.next.copied} title={titleText(vote.title_he, vote, t.locale)} />
        </nav>
      </header>

      <section className="card" aria-labelledby="q">
        <h2 id="q" className="section-title">{d.question}</h2>
        {questionTr && <p className={styles.questionTr}>{questionTr}</p>}
        {vote.question_he && (
          <p className={`${styles.question} he`} lang="he" dir="rtl" data-second={questionTr ? "" : undefined}>«{vote.question_he}»</p>
        )}
        {hint && <p className="note" style={{ marginTop: 10 }}>{hint}</p>}
        {kind && kindText && (
          <div className="note" style={{ marginTop: 10 }}>
            <p><strong>{kindText.title}.</strong> {kindText.text}</p>
            <p className="small muted" style={{ marginTop: 6 }}>
              {d.kindSource} <a href={KIND_SOURCE[kind]} target="_blank" rel="noopener">{kindText.source}</a>
            </p>
          </div>
        )}
        {stageHint && <p className="small muted" style={{ marginTop: 10 }}><strong>{t.d.stage[vote.stage!]}:</strong> {stageHint} <Link href="/about/glossary">{t.d.common.glossaryLink}</Link></p>}
        {/* a vote not on a bill whose title quotes a voted bill's name: the way to that bill and its votes */}
        {(vote.mentioned_bills?.length ?? 0) > 0 && (
          <p className="small" style={{ marginTop: 10 }}>
            {d.mentioned}{" "}
            {vote.mentioned_bills!.map((b) => (
              <Link key={b.id} href={`/bills/${b.id}?term=${vote.term}`}><Title he={b.title_he} t={b} compact /></Link>
            ))}
          </p>
        )}
        {vote.bills.length > 0 && (
          <p className="small" style={{ marginTop: 10 }}>
            {d.bill}{" "}
            {vote.bills.map((b) => (
              <Link key={b.id} href={`/bills/${b.id}?term=${vote.term}`}><Title he={b.title_he} t={b} compact /></Link>
            ))}
          </p>
        )}
      </section>

      {bill && <AboutBill bill={bill} vote={vote} />}

      {!hasRollCall && (
        <section className="card" aria-labelledby="res">
          <h2 id="res" className="section-title">{d.resultTitle}</h2>
          <p className="note">{d.noRecords(missingRollCallText(vote.method, t))}</p>
        </section>
      )}

      {hasRollCall && (
        <section className="card" aria-labelledby="fx">
          <h2 style={{ scrollMarginBlockStart: 155 }} id="fx" className="section-title">{d.byFaction}</h2>
          {vote.blocs && (
            <div className={styles.blocs}>
              {vote.blocs.contested && <p className="small"><strong>{t.d.blocs.contested}.</strong></p>}
              <BlocBar label={t.d.alignment.coalition} c={vote.blocs.coalition} />
              <BlocBar label={t.d.alignment.opposition} c={vote.blocs.opposition} />
            </div>
          )}
          <Legend />
          <FactionBreakdown term={vote.term} rows={vote.by_faction} ballots={ballots} />
          {/* factions the table cannot show: they sat in the Knesset that day and have no record in this vote */}
          {silent.length > 0 && (
            <p className="note" style={{ marginTop: 10 }}>
              {t.d.breakdown.noRecords(silent.length)}{" "}
              {silent.map((f, n) => <span key={f.faction_id}>{n > 0 && ", "}<Link href={`/factions/${f.faction_id}?term=${vote.term}`}>{t.faction(f)}</Link> <bdi dir="ltr">0 / {f.members}</bdi></span>)}.{" "}
              {t.d.breakdown.noRecordsNote}
            </p>
          )}
          {vote.unresolved_faction_records > 0 && (
            <p className="note" style={{ marginTop: 10 }}>{d.unresolved(vote.unresolved_faction_records)}</p>
          )}
        </section>
      )}

      {hasRollCall && missing.length > 0 && (
        <details className={`card ${styles.details}`}>
          <summary className="section-title">{t.d.breakdown.missingMembers} ({missing.length})</summary>
          <p className="small muted">{t.d.breakdown.noRecordsNote}</p>
          <ul className={styles.missing}>
            {missing.map(m => (
              <li key={m.person_id}>
                <Link href={`/members/${m.person_id}?term=${vote.term}`}><bdi>{t.person(m)}</bdi></Link>
                {m.faction_id && factionNames.has(m.faction_id) && <> · <bdi>{factionNames.get(m.faction_id)}</bdi></>}
              </li>
            ))}
          </ul>
        </details>
      )}

      {/* the full list is long (up to 120 rows); closed by default, the count tells what is inside */}
      {hasRollCall && (
        <BallotTable rows={rows} factions={factionOptions} summary={d.table(ballots.length)} className={`card ${styles.details}`}
                     labels={{ ...t.d.ballots, shown: t.d.ballots.shown("{n}", String(rows.length)) }} />
      )}

      {/* the trust layer: raw tallies, official totals and the reconciliation, below the answer */}
      <details className={`card ${styles.details}`}>
        <summary className="section-title">{d.numbers}</summary>
        {hasRollCall && (
          <>
            <p id="numbers" className="small" style={{ scrollMarginBlockStart: 155 }}>{d.resultTitle}</p>
            <Tally c={rc} />
          </>
        )}
        {vote.official_totals && (
          <p className="small" style={{ marginTop: 12 }}>
            {d.officialTotals(vote.official_totals.for, vote.official_totals.against, vote.official_totals.abstain)}
            {vote.official_totals.is_accepted != null && (vote.official_totals.is_accepted ? d.officialAccepted : d.officialRejected)}
            {vote.excluded_from_official_total > 0 && d.excluded(vote.excluded_from_official_total)}
            {vote.totals_match === true && d.totalsMatch}
            {vote.totals_match === false && d.totalsMismatch}
          </p>
        )}
        <p className="small muted" style={{ marginTop: 12 }}>
          {d.onlyRecords}
          {!vote.official_totals && d.noOfficial}
        </p>
        <p className="small muted" style={{ marginTop: 12 }}>
          {t.d.common.sourceKnesset} <a href={vote.source_url} target="_blank" rel="noopener">{d.sourceLink}</a>
        </p>
      </details>

      {/* the visitor came for this one vote: a way to hear about the next ones */}
      <Follow />
    </article>
  );
}
