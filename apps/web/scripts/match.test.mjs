import assert from 'node:assert/strict';
import { test } from 'node:test';
import { scoreParties, parseAnswers, latestFull, sharedQuestions, quizProgress, quizShareUrl } from '../src/lib/match.ts';

test('only the explicit share fragment contains answers, never the question URL or edit state', () => {
  const url = new URL(quizShareUrl('https://example.org/en/match?term=25&a=fff&step=2#old', '7,5,3', ['f', 'a', 's']));
  assert.deepEqual([...url.searchParams], [['term', '25'], ['q', '7,5,3']]);
  assert.equal(url.hash, '#a=fas');
  assert.deepEqual(quizProgress(url.hash.slice(1), 3), { answers: ['f','a','s'], index: 3, editing: false });
});

test('a legacy edit returns to results, while Back and invalid input are handled separately', () => {
  assert.deepEqual(quizProgress('a=fa&step=0', 2), { answers: ['f','a'], index: 0, editing: true });
  assert.equal(quizProgress('a=fa&step=0&edit=0', 2).editing, false);
  assert.equal(quizProgress('a=f&step=2', 2).index, 1);
  assert.deepEqual(quizProgress('a=fa&step=1', 1), { answers: [], index: 0, editing: false });
});

test('one comparable answer never ranks; missing, abstain, split and uncertain votes remain excluded', () => {
  const votes = ['for', 'abstain', 'mixed', 'none', 'ambiguous', undefined].map((s) => ({ stands: s ? { 1: s } : {} }));
  const [p] = scoreParties(votes, [{ id: 1, name: 'A' }], ['f','f','f','f','f','f']);
  assert.equal(p.eligible, false);
  assert.equal(p.rank, 0);
  assert.deepEqual(p.agreed, [0]);
  assert.deepEqual(p.differed, []);
  assert.deepEqual(p.excluded, [1, 2, 3, 4, 5]);
});

test('equal rates share a rank with unequal coverage; skips do not count as disagreement', () => {
  const votes = Array.from({ length: 9 }, (_, i) => ({ stands: { 1: 'for', 2: i < 6 ? 'for' : 'abstain', 3: i < 4 ? 'for' : 'against' } }));
  const scores = scoreParties(votes, [1,2,3].map((id) => ({ id, name: String(id) })), ['f','f','f','f','f','f','f','f','s']);
  assert.deepEqual(scores.map((p) => [p.id, p.rank, p.tied, p.comparable]), [[1,1,true,8], [2,1,true,6], [3,3,false,8]]);
  assert.deepEqual(scores[2].agreed, [0,1,2,3]);
  assert.deepEqual(scores[2].differed, [4,5,6,7]);
});

test('partial shared answers survive; malformed or overlong answer strings are rejected', () => {
  assert.deepEqual(parseAnswers('fas', 12), ['f','a','s']);
  assert.deepEqual(parseAnswers('fx', 12), []);
  assert.deepEqual(parseAnswers('fffffff', 6), []);
});

function candidate(id, options = {}) {
  return { id, term: 25, turnout: 100, occurred_on: `2025-01-${String(id).padStart(2, "0")}`,
    topics: [], contested: true, pairs: [], ...options };
}

test('prioritise previously unseen pairs, respecting sitting days, topic limits and the 30-day gap', () => {
  const pool = [
    candidate(1, { turnout: 120 }),
    candidate(2, { pairs: [[2,3], [3,4]], topics: ["tax"] }),
    candidate(3, { pairs: [[2,3]], turnout: 105 }),
    candidate(4, { pairs: [[1,2]], occurred_on: "2025-01-03", turnout: 63 }),
    candidate(5, { topics: ["tax"], turnout: 119 }),
    candidate(6, { topics: ["tax"], occurred_on: "2025-02-01", turnout: 118 }),
    candidate(7, { topics: ["tax"], occurred_on: "2025-03-10" }),
  ];
  assert.deepEqual(latestFull(pool).map(v => v.id), [1,2,4,6]);
  assert.deepEqual(latestFull([...pool].reverse()), latestFull(pool));
});

test('use a complete single term and keep shared IDs ordered, distinct and eligible', () => {
  const pool = Array.from({ length: 13 }, (_, i) => candidate(i+1));
  pool.push(candidate(14, { term: 26 }));
  assert.deepEqual(latestFull(pool).map(v => v.id), pool.slice(1,13).map(v => v.id));
  assert.deepEqual(latestFull([pool[13]]), [pool[13]]);
  assert.deepEqual(sharedQuestions(pool, '2,1'), [2,1]);
  for (const q of ['1,1', '1,14', '15', '01', '1,', '', undefined, ['1'], pool.slice(0,13).map(v => v.id).join(',')]) {
    assert.equal(sharedQuestions(pool, q), null);
  }
});
