import assert from 'node:assert/strict';
import { test } from 'node:test';
import { atomFeed, contested, digestDays, israelDate, telegramHtml } from '../src/lib/digest.ts';

const vote = (id, on, f, a, extra = {}) => ({
  id, occurred_on: on, occurred_at: `${on}T18:00:00+02:00`, motion_type: 'adopt_bill', stage: 'third', title_he: `חוק ${id}`, title_ru: `Закон ${id} <о> "тесте" & прочем`,
  roll_call: { for: f, against: a, abstain: 0, total_records: f + a }, ...extra,
});
const words = {
  locale: 'ru', site: 'https://example.org', path: (p) => `/ru${p}`,
  dayTitle: (on) => `Кнессет, ${on}`, summary: (p, r) => `Принято законов: ${p}${r ? ` · не принято: ${r}` : ''}`,
  outcome: (v) => (v.roll_call.for + v.roll_call.against === 0 ? null : { text: v.roll_call.for > v.roll_call.against ? 'Закон принят' : 'Закон не принят', accepted: v.roll_call.for > v.roll_call.against }),
  counts: (v) => `${v.roll_call.for} за · ${v.roll_call.against} против`,
  contested: (v) => (v.blocs ? 'Коалиция и оппозиция голосовали по-разному' : 'Фракции разошлись'),
  motions: 'Вотум недоверия', more: (n) => `…и ещё ${n}`, allVotes: 'Все голосования дня', feedTitle: 'Итоги дня', feedSubtitle: 'По дням',
};

test('a vote is contested by blocs, or by factions when there is no government', () => {
  assert.equal(contested(vote(1, '2026-12-07', 65, 46, { blocs: { contested: true } })), true);
  assert.equal(contested(vote(1, '2026-12-07', 65, 46, { blocs: { contested: false }, faction_sides: { opposed: true } })), false);   // blocs decide when they exist
  assert.equal(contested(vote(1, '2026-12-07', 65, 46, { faction_sides: { opposed: true } })), true);
  assert.equal(contested(vote(1, '2026-12-07', 65, 0)), false);
});

test('days newest first, contested laws first; the oldest day of a cut page is left out', () => {
  const finals = [vote(5, '2026-12-07', 30, 0), vote(4, '2026-12-07', 65, 46, { blocs: { contested: true } }), vote(3, '2026-12-02', 10, 0), vote(2, '2026-11-30', 20, 1)];
  const motions = [{ ...vote(9, '2026-12-07', 40, 0), motion_type: 'no_confidence' }, { ...vote(8, '2026-10-01', 40, 0), motion_type: 'no_confidence' }];
  const days = digestDays(finals, motions, 10);
  assert.deepEqual(days.map((d) => [d.on, d.laws.map((v) => v.id), d.motions.map((v) => v.id)]),
    [['2026-12-07', [4, 5], [9]], ['2026-12-02', [3], []], ['2026-11-30', [2], []]]);
  assert.deepEqual(digestDays(finals, motions, 10, true).map((d) => d.on), ['2026-12-07', '2026-12-02']);   // 30 November may be incomplete
  assert.deepEqual(digestDays(finals, motions, 1).map((d) => d.on), ['2026-12-07']);
});

test('the day in Israel, not in UTC', () => {
  assert.equal(israelDate(new Date('2026-12-09T22:30:00Z')), '2026-12-10');
  assert.equal(israelDate(new Date('2026-12-09T12:00:00Z')), '2026-12-09');
});

test('the channel post: escaped titles, outcome and tally, a cap on a long day', () => {
  const day = digestDays([vote(4, '2026-12-07', 65, 46, { blocs: { contested: true } }), vote(5, '2026-12-07', 10, 30), vote(6, '2026-12-07', 0, 0)],
    [{ ...vote(9, '2026-12-07', 40, 0), motion_type: 'no_confidence' }], 1)[0];
  const text = telegramHtml(day, words);
  assert.match(text, /^<b>Кнессет, 2026-12-07<\/b>\nПринято законов: 1 · не принято: 1\n/);          // the vote with no roll call is neither
  assert.ok(text.includes('• <a href="https://example.org/ru/votes/4">Закон 4 &lt;о&gt; &quot;тесте&quot; &amp; прочем</a> — Закон принят: 65 за · 46 против. Коалиция и оппозиция голосовали по-разному.'));
  assert.ok(text.includes('• <a href="https://example.org/ru/votes/6">Закон 6 &lt;о&gt; &quot;тесте&quot; &amp; прочем</a>\n'));   // no outcome, no counts
  assert.ok(text.includes('<b>Вотум недоверия</b>\n• <a href="https://example.org/ru/votes/9">'));
  assert.ok(text.endsWith('<a href="https://example.org/ru/votes?on=2026-12-07">Все голосования дня</a>'));
  const long = digestDays(Array.from({ length: 12 }, (_, i) => vote(100 + i, '2026-12-08', 60, i)), [], 1)[0];
  const cut = telegramHtml(long, words);
  assert.equal(cut.split('\n').filter((l) => l.startsWith('• ')).length, 8);
  assert.ok(cut.includes('…и ещё 4') && cut.length < 4096);
  // Hebrew has no translation to prefer: the official title
  assert.ok(telegramHtml(day, { ...words, locale: 'he' }).includes('>חוק 4</a>'));
});

test('the feed: one entry per day, valid dates, escaped HTML content', () => {
  const days = digestDays([vote(4, '2026-12-07', 65, 46), vote(3, '2026-12-02', 10, 0)], [], 10);
  const xml = atomFeed(days, words);
  assert.equal((xml.match(/<entry>/g) ?? []).length, 2);
  assert.ok(xml.includes('<id>tag:knessetvotes.org,2026:day:ru:2026-12-07</id>') && xml.includes('<updated>2026-12-07T16:00:00.000Z</updated>'));
  assert.ok(xml.includes('<link rel="self" type="application/atom+xml" href="https://example.org/ru/feed.xml"/>'));
  assert.ok(xml.includes('&lt;li&gt;&lt;a href=&quot;https://example.org/ru/votes/4&quot;&gt;'));   // the HTML is escaped once more inside <content>
  assert.ok(!/<content type="html">[^<]*<(?!\/content>)/.test(xml));
  assert.match(atomFeed([], words), /<updated>1970-01-01T00:00:00.000Z<\/updated>\n\n<\/feed>/);
});
