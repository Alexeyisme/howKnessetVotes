import type { Metadata } from "next";
import { termNumber } from "@/lib/termScope";
import { MemberChip, MemberGrid } from "@/components/ui";
import { listMembers, termWithoutVotes } from "@/lib/api";
import { getT } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getT()).d.members.title };
}

// A grid of portraits and names instead of a table: 120 four-column rows did not fit a phone.
export default async function MembersPage({ searchParams }: PageProps<"/[lang]/members">) {
  const t = await getT();
  const d = t.d.members;
  const sp = await searchParams;
  const term = termNumber(sp.term);
  const q = typeof sp.q === "string" && sp.q.trim().length >= 2 ? sp.q.trim() : undefined;
  const { data } = await listMembers({ term, q });
  const noVotes = term && data.length > 0 && await termWithoutVotes(term);

  return (
    <div className="stack">
      <header className="page-head"><h1>{d.title}</h1></header>
      <form className="search" action={t.href("/members")}>
        <input name="q" defaultValue={q} placeholder={d.searchPh} dir="auto" />
        {term && <input type="hidden" name="term" value={term} />}
        <button type="submit">{t.d.common.show}</button>
      </form>
      <p className="small muted">{!term ? d.searchAll(data.length)
        : noVotes ? d.termCountNoVotes(term, data.length) : d.termCount(term, data.length)}</p>
      {term && !q && data.length > 120 && <p className="small muted">{d.termNote}</p>}
      <MemberGrid>
        {data.map((m) => <MemberChip key={m.id} m={m} term={term ?? "all"} faction={!term ? m.last_faction : m.term_faction ?? m.last_faction} />)}
      </MemberGrid>
      {data.length === 0 && <p className="muted">{t.d.common.nothingFound}</p>}
    </div>
  );
}
