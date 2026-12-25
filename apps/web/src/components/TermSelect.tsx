import { getStatus, getTerms } from "@/lib/api";

/** Terms that fall in the loaded period: from the Knesset of the first loaded vote (the 16th) to the newest one that
 *  has started. */
export async function availableTerms() {
  const today = new Date().toISOString().slice(0, 10);
  const [all_, status] = await Promise.all([getTerms(), getStatus().then((r) => r.data, () => null)]);
  const first = status?.coverage.first_vote_on;
  return all_.data.filter((x) => x.started_on <= today && (!first || !x.ended_on || x.ended_on > first));
}
