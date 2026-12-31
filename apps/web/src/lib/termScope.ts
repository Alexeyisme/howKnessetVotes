export function termNumber(value: unknown): string | undefined {
  return typeof value === "string" && /^[1-9]\d{0,2}$/.test(value) ? value : undefined;
}

// Parties group factions across terms. In a single term the corresponding list is factions.
export function sectionPath(section: string, term?: string) {
  const key = section === "parties" && term ? "factions" : section;
  return "/" + key + (term ? "?term=" + term : "");
}

export function switchTerm(path: string, query: string, term: string, range?: { start: string; end: string | null }) {
  const section = path.slice(1);
  if (path === "/" || path === "/match") return sectionPath(section, term);
  if (section === "parties" || section === "factions") return sectionPath("parties", term);
  // Party and topic pages span terms even when there are no matching records.
  if (!["votes", "bills", "members", "compare", "topics", "search"].includes(section)
      && !section.startsWith("topics/") && !section.startsWith("parties/")) {
    const parent = section.split("/")[0];
    return sectionPath(["members", "bills"].includes(parent) ? parent : "votes", term);
  }
  const params = new URLSearchParams(query);
  for (const key of ["cursor", "page", "on", "a", "b", "term"]) params.delete(key);
  if (term && range) {
    const from = params.get("date_from"), to = params.get("date_to");
    if ((from && range.end && from >= range.end) || (to && to < range.start)) {
      params.delete("date_from");
      params.delete("date_to");
    }
  }
  if (term) params.set("term", term);
  return path + (params.size ? "?" + params : "");
}

export function voteFilters(sp: Record<string, string | string[] | undefined>) {
  const filters: Record<string, string> = {};
  const term = termNumber(sp.term);
  if (term) filters.term = term;
  const q = typeof sp.q === "string" ? sp.q.trim() : "";
  if (Array.from(q).length >= 2) filters.q = q;
  for (const key of ["date_from", "date_to"]) {
    const date = sp[key];
    if (typeof date !== "string" || !/^[1-9]\d{3}-\d\d-\d\d$/.test(date)) continue;
    if (Number.isFinite(Date.parse(date)) && new Date(date).toISOString().startsWith(date)) filters[key] = date;
  }
  return filters;
}
