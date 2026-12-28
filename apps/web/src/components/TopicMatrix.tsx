import Link from "./Link";
import { Title, titleText } from "./Title";
import { Tabs, withParams } from "./ui";
import type { MatrixVote } from "@/lib/api";
import { getT } from "@/i18n/server";
import styles from "./TopicMatrix.module.css";

const marks = { for: "+", against: "−", abstain: "○", mixed: "±", none: "◇", missing: "?", uncertain: "!", inactive: "·" };

export async function TopicMatrix({ votes, slug, keep, mode }: {
  votes: MatrixVote[]; slug: string; keep: Record<string, string | undefined>; mode: "contested" | "final";
}) {
  const t = await getT();
  const d = t.d.topic;
  const labels = { ...t.d.majority, missing: t.d.bill.noRecord, inactive: d.inactive, uncertain: d.uncertain };
  const factions = new Map(votes.flatMap(v => v.cells.map(c => [c.faction.id, c.faction] as const)));
  const columns = votes.map(v => new Map(v.cells.map(c => [c.faction.id, c])));
  const seen = new Set<string>();
  const path = "/topics/" + slug;
  const href = (v: MatrixVote) => `/votes/${v.id}?term=${v.term}`;
  const rows = Array.from(factions.values(), f => (
    <tr key={f.id}>
      <th scope="row"><Link href={`/factions/${f.id}?term=${f.term}`} prefetch={false}><bdi>{t.faction(f)}</bdi></Link></th>
      {votes.map((v, i) => {
        const cell = columns[i].get(f.id);
        const status = cell?.position ?? "inactive";
        seen.add(status);
        const detail = cell?.counts ? " · " + t.d.breakdown.counts(cell.counts) : "";
        const description = `${t.faction(f)} · ${titleText(v.title_he, v, t.locale)} · ${labels[status]}${detail}`;
        return <td key={v.id}>
          {/* Native hash navigation also applies :target on the destination row. */}
          <a href={t.href(href(v)) + (cell?.counts ? "#faction-" + f.id : "#fx")} className={styles.cell} data-position={status}
                title={description} aria-label={description}>{marks[status]}</a>
        </td>;
      })}
    </tr>
  ));
  return (
    <section className={styles.panel} aria-labelledby="matrix">
      <h2 id="matrix" className="section-title">{d.matrix} · {t.d.common.term(votes[0].term)}</h2>
      <p className="small muted">{d.matrixHint}</p>
      <Tabs items={[
        { href: withParams(path, keep) + "#matrix", label: t.d.votes.filters.contested, current: mode === "contested" },
        { href: withParams(path, { ...keep, matrix: "final" }) + "#matrix", label: t.d.votes.filters.final, current: mode === "final" },
      ]} />
      {mode === "contested" && <p className="small muted">{votes[0].contested ? t.d.votes.lead.contested : d.fallback}</p>}
      <ol className={styles.laws}>
        {votes.map((v, i) => <li key={v.id}>
          <span className={styles.number}>{i + 1}</span>
          <Link href={href(v)} prefetch={false}><Title he={v.title_he} t={v} compact /> <span className="small muted">· {t.date(v.occurred_on)}</span></Link>
        </li>)}
      </ol>
      <div className={styles.scroll} tabIndex={0} role="region" aria-labelledby="matrix">
        <table aria-labelledby="matrix">
          <thead><tr><th scope="col">{t.d.factions.faction}</th>
            {votes.map((v, i) => <th scope="col" key={v.id}><Link href={href(v)} prefetch={false} title={titleText(v.title_he, v, t.locale)}>{i + 1}</Link></th>)}
          </tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
      <ul className={styles.legend} aria-label={t.d.breakdown.legend}>
        {(Object.keys(marks) as (keyof typeof marks)[]).filter(k => seen.has(k)).map(k =>
          <li key={k}><b aria-hidden>{marks[k]}</b> {labels[k]}</li>)}
      </ul>
    </section>
  );
}
