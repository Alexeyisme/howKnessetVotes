"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { quizProgress, quizShareUrl, scoreParties, type QuizProgress, type Answer, type MatchParty, type MatchVote, type Stand } from "@/lib/match";
import styles from "./MatchQuiz.module.css";

/** Plain strings only (functions cannot cross into a client component): progress[i] for question i+1, agree[m][n]
 *  for "n of m", coverage[n] for "n of all questions". All are bounded by the number of questions, so the server
 *  precomputes them. */
export interface MatchLabels {
  question: string; yes: string; no: string; skip: string; progress: string[]; resultTitle: string; agree: string[][];
  again: string; share: string; shareNote: string; copied: string; yours: string; passed: string; back: string; edit: string; finish: string;
  insufficient: string; unranked: string; tied: string; coverage: string[];
  agreed: string; differed: string; excluded: string; noItems: string; partyChoice: string; review: string;
  stand: Record<Stand, string>; choice: Record<string, string>; sidesFor: string; sidesAgainst: string; sidesNote: string; aiSummary: string;
}

export function MatchQuiz({ term, votes, parties, locale, labels, linkedSet }:
  { term: number; votes: MatchVote[]; parties: MatchParty[]; locale: string; labels: MatchLabels; linkedSet: boolean }) {
  const questions = votes.map(v => v.id).join(",");
  const storageKey = "hkv.match." + questions;
  const [progress, setProgress] = useState<QuizProgress | null>(null);
  const { answers, index, editing } = progress ?? { answers: [], index: 0, editing: false };
  const [copied, setCopied] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const mounted = useRef(false);
  const done = index === votes.length;
  const current = votes[index];

  // Caches and server-rendered pages never see answers. Import a shared link only for
  // the exact ordered set validated by the server, then remove its fragment.
  useEffect(() => {
    function restore() {
      const url = new URL(window.location.href);
      const link = quizProgress(url.hash.slice(1), votes.length);
      if (url.searchParams.get("q") === questions && link.answers.length) {
        setProgress(link);
        return;
      }
      let saved = "";
      try { saved = sessionStorage.getItem(storageKey) ?? ""; } catch { /* in memory only */ }
      setProgress(quizProgress(saved, votes.length));
    }
    restore();
    window.addEventListener("hashchange", restore);
    return () => window.removeEventListener("hashchange", restore);
  }, [questions, storageKey, votes.length]);

  useEffect(() => {
    if (!progress) return;
    const url = new URL(window.location.href);
    // Pin the public question order across updates, including a linked set after restart.
    if (answers.length || linkedSet) url.searchParams.set("q", questions);
    else url.searchParams.delete("q");
    if (new URLSearchParams(url.hash.slice(1)).has("a")) url.hash = "";
    if (url.href !== window.location.href) window.history.replaceState(null, "", url);
    try {
      if (answers.length) {
        const saved = new URLSearchParams({ a: answers.join(""), step: String(index), edit: editing ? "1" : "0" });
        sessionStorage.setItem(storageKey, saved.toString());
      } else sessionStorage.removeItem(storageKey);
    } catch { /* storage disabled: keep answers in React state only */ }
  }, [progress, answers, index, editing, linkedSet, questions, storageKey]);

  useEffect(() => {
    // move focus with the card so keyboard and screen-reader users start at the new question
    if (mounted.current) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.scrollIntoView({ block: "start" });
    }
    mounted.current = true;
  }, [index]);

  const scores = useMemo(() => scoreParties(votes, parties, answers), [votes, parties, answers]);
  const ranked = scores.filter((p) => p.eligible);
  const unranked = scores.filter((p) => !p.eligible).sort((a, b) => a.name.localeCompare(b.name, locale));
  const mine = (i: number) => answers[i] === "f" ? labels.choice.for : answers[i] === "a" ? labels.choice.against : labels.skip;
  const choose = (answer: Answer) => {
    const next = [...answers]; next[index] = answer;
    setProgress({ answers: next, index: editing ? votes.length : index + 1, editing: false });
  };

  async function share() {
    try {
      const url = quizShareUrl(window.location.href, questions, answers);
      if (navigator.share) await navigator.share({ url });
      else { await navigator.clipboard.writeText(url); setCopied(true); setTimeout(() => setCopied(false), 2000); }
    } catch { /* cancelled */ }
  }

  if (!done && current) return (
    <section className={styles.card}>
      <p className="small muted" aria-live="polite">{labels.progress[index]} · {current.date}</p>
      <progress className={styles.progress} max={votes.length} value={index} aria-label={labels.progress[index]} />
      <h2 ref={heading} tabIndex={-1} className={styles.question}>{labels.question}</h2>
      {/* like every title on the site: the translation leads, the Hebrew original follows (components/Title) */}
      {current.title && <p className={styles.title} dir="auto">{current.title}</p>}
      <p className={`he ${current.title ? styles.original : `${styles.title} ${styles.titleHe}`}`} lang="he" dir="rtl">{current.title_he}</p>
      {current.about && <div className={styles.about}>{current.about}</div>}
      {/* both sides' main argument, so the answer can rest on more than the title */}
      {current.sides && (
        <div className={styles.sides}>
          {(["for", "against"] as const).map((k) => {
            const x = current.sides![k];
            return (
              <div key={k} className={`${styles.side} ${k === "for" ? styles.sideFor : styles.sideAgainst}`}>
                <span className={styles.sideHead}>{k === "for" ? labels.sidesFor : labels.sidesAgainst}<span className={styles.tag} title={labels.sidesNote}>{labels.aiSummary}</span></span>
                <span lang={x.he ? "he" : undefined} dir={x.he ? "rtl" : "auto"}>{x.text}</span>
                <span className={styles.made}>{x.made}</span>
              </div>
            );
          })}
        </div>
      )}
      <div className={styles.controls}>
        <div className={styles.buttons}>
          <button type="button" className={styles.yes} aria-pressed={answers[index] === "f"} onClick={() => choose("f")}>{labels.yes}</button>
          <button type="button" className={styles.no} aria-pressed={answers[index] === "a"} onClick={() => choose("a")}>{labels.no}</button>
          <button type="button" className={styles.skip} aria-pressed={answers[index] === "s"} onClick={() => choose("s")}>{labels.skip}</button>
        </div>
        <div className={styles.actions}>
          <button type="button" disabled={index === 0} onClick={() => setProgress({ answers, index: index - 1, editing: false })}>{labels.back}</button>
          {answers.length === votes.length && <button type="button" onClick={() => setProgress({ answers, index: votes.length, editing: false })}>{labels.finish}</button>}
        </div>
      </div>
    </section>
  );

  function breakdown(p: typeof scores[number]) {
    return <details className={styles.breakdown}><summary>{labels.review}</summary>
      {([[labels.agreed, p.agreed], [labels.differed, p.differed], [labels.excluded, p.excluded]] as const).map(([label, indices]) => (
        <section key={label}><h3>{label} ({indices.length})</h3>
          {indices.length === 0 ? <p className="small muted">{labels.noItems}</p> : <ul className={styles.answers}>
            {indices.map((i) => <li key={votes[i].id}>
              <a href={`/${locale}/votes/${votes[i].id}?term=${term}`} dir="auto">{votes[i].title ?? votes[i].title_he} · {votes[i].date}</a>
              <p className="small">{labels.yours}: {mine(i)} · {labels.partyChoice}: {labels.stand[votes[i].stands[p.id] ?? "missing"]}</p>
            </li>)}
          </ul>}
        </section>
      ))}
    </details>;
  }

  return <section className={styles.result}>
    <h2 ref={heading} tabIndex={-1} className="section-title">{labels.resultTitle}</h2>
    {!ranked.length && <p role="status" className="note">{labels.insufficient}</p>}
    <ol className={styles.ranking}>
      {ranked.map((p) => <li key={p.id} className={styles.party}>
        <div className={styles.partyHead}>
          <strong><span className="num">{p.rank}. </span><a href={`/${locale}/factions/${p.id}?term=${term}`}>{p.name}</a> {p.tied && <span className="badge">{labels.tied}</span>}</strong>
          <span className="num">{labels.agree[p.comparable][p.agreed.length]}</span>
        </div>
        <div className={styles.bar} aria-hidden><span style={{ width: `${100 * p.share}%` }} /></div>
        <p className="small muted">{labels.coverage[p.comparable]}</p>
        {breakdown(p)}
      </li>)}
    </ol>
    {unranked.length > 0 && <details><summary>{labels.unranked} ({unranked.length})</summary>
      <p className="small muted">{labels.insufficient}</p>
      <ul className={styles.ranking}>{unranked.map((p) => <li key={p.id} className={styles.party}>
        <a href={`/${locale}/factions/${p.id}?term=${term}`}>{p.name}</a>
        <p className="small">{labels.coverage[p.comparable]}</p>
        {breakdown(p)}
      </li>)}</ul>
    </details>}
    {ranked.length > 0 && <p id="share-note" className="small muted">{labels.shareNote}</p>}
    <div className={styles.actions}>
      {ranked.length > 0 && <button type="button" aria-describedby="share-note" onClick={share}>{copied ? labels.copied : labels.share}</button>}
      <button type="button" onClick={() => setProgress({ answers: [], index: 0, editing: false })}>{labels.again}</button>
    </div>
    <section className={styles.review}>
      <h3>{labels.yours}</h3>
      <ol className={styles.answers}>
        {votes.map((v, i) => <li key={v.id}>
          {v.title
            ? <><a href={`/${locale}/votes/${v.id}?term=${term}`} dir="auto">{v.title}</a><span className={`he ${styles.answerTr} small`} lang="he" dir="rtl">{v.title_he}</span></>
            : <a href={`/${locale}/votes/${v.id}?term=${term}`} className="he" lang="he" dir="rtl">{v.title_he}</a>}
          <p className="small muted">{labels.yours}: {mine(i)} · {labels.passed}: {v.outcome} ({v.line})</p>
          <button type="button" onClick={() => setProgress({ answers, index: i, editing: true })}>{labels.edit} · {labels.progress[i]}</button>
        </li>)}
      </ol>
    </section>
  </section>;
}
