import type { Metadata } from "next";
import Link from "@/components/Link";
import { NewTermNotice } from "@/components/NewTermNotice";
import { TermSelect } from "@/components/TermSelect";
import { AlignmentBadge, FactionName } from "@/components/ui";
import { listFactions } from "@/lib/api";
import { getT } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getT()).d.factions.title };
}

export default async function FactionsPage({ searchParams }: PageProps<"/[lang]/factions">) {
  const t = await getT();
  const d = t.d.factions;
  const sp = await searchParams;
  const term = typeof sp.term === "string" && sp.term ? sp.term : undefined;
  const { data, meta } = await listFactions({ term });
  const shown = String(meta.filters.term ?? term ?? "");

  return (
    <div className="stack">
      <header className="page-head"><h1>{d.title}</h1></header>
      <NewTermNotice fallback={term ? undefined : shown} />
      <form className="search" action={t.href("/factions")}>
        <TermSelect value={shown} />
        <button type="submit">{t.d.common.show}</button>
      </form>
      <p className="small muted">{d.lead} <Link href="/parties">{t.d.parties.title} →</Link></p>
      {/* a new Knesset under the outgoing (transitional) government: no badges, and say why (hkv.coalition) */}
      {data.length > 0 && data.every((f) => f.alignment_last === "unknown") && (
        <p className="small">{d.noGovernment} <Link href="/about/methodology#coalition">{t.d.footer.methodology}</Link></p>
      )}
      <div className="card table-scroll">
        <table>
          <thead><tr><th>{d.faction}</th><th>{d.period}</th><th className="num">{d.membersEver}</th><th className="num">{d.records}</th></tr></thead>
          <tbody>
            {data.map((f) => (
              <tr key={f.id}>
                <td><Link href={`/factions/${f.id}${term ? "?term=" + f.term : ""}`}><FactionName f={f} he="inline" /></Link>
                  {f.alignment_last && f.alignment_last !== "unknown" && <> <AlignmentBadge role={f.alignment_last} /></>}</td>
                <td className="small">{t.period(f.valid.valid_from, f.valid.valid_to)}</td>
                <td className="num">{f.members_ever}</td>
                <td className="num">{t.num(f.roll_call_records)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
