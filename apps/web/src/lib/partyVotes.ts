import type { FactionSummary, FactionVote, VoteSummary } from "./api";

type Page<T> = { data: T[]; next_cursor: string | null };
export type PartyPosition = Omit<FactionVote, "vote"> & { faction: FactionSummary };

/** Keep one row per vote and one majority per participating list. A split can leave two lists
 *  voting on the same day, so neither the dates nor the newest list alone identify the row. */
export function joinPartyVotes(lists: { faction: FactionSummary; page: Page<FactionVote> }[], union: Page<VoteSummary> | null) {
  const byVote = new Map<number, PartyPosition[]>();
  for (const { faction, page } of lists) {
    for (const { vote, ...position } of page.data) {
      const positions = byVote.get(vote.id) ?? [];
      positions.push({ faction, ...position });
      byVote.set(vote.id, positions);
    }
  }
  // Single-list terms need no extra request. For multiple lists, only the union owns pagination.
  const votes = union ? union.data : lists[0].page.data.map(x => x.vote);
  return {
    rows: votes.map(vote => ({ vote, positions: byVote.get(vote.id) })),
    next: union ? union.next_cursor : lists[0].page.next_cursor,
  };
}
