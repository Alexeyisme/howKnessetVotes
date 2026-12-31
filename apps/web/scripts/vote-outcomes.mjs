// Local December 2026 snapshot. Same setup as historical-navigation.mjs.
// CHROMIUM_PATH=/path/to/chromium node scripts/vote-outcomes.mjs [web-url] [api-url]
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const web = process.argv[2] ?? "http://127.0.0.1:3000";
const api = process.argv[3] ?? "http://127.0.0.1:8000";
async function data(path) {
  const response = await fetch(new URL("/api/v1/" + path, api));
  assert.equal(response.status, 200, path);
  return (await response.json()).data;
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ baseURL: web, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(10000);
  await page.route("**/u/script.js", route => route.fulfill({ contentType: "text/javascript", body: "" }));
  const visit = async path => assert.equal((await page.goto("/en/" + path)).status(), 200, path);

  // A decision can differ from a simple majority even when both sources agree on counts.
  const bill = await data("bills/2016568");
  assert.equal(bill.timeline.find(v => v.id === 29068).is_accepted, false);
  await visit("bills/2016568");
  const reading = page.locator('main li:has(a[href*="/votes/29068"])');
  assert.match(await reading.innerText(), /Bill failed first reading\s+33 for · 16 against · Official result/);

  for (const { id, accepted, official, raw, note, excluded } of [
    { id: 29068, accepted: false, official: [33, 16], raw: [33, 16], note: /differs from a simple majority/, excluded: 0 },
    { id: 23582, accepted: true, official: [32, 0], raw: [40, 44], note: /Roll call differs/, excluded: 0 },
    { id: 29345, accepted: true, official: [62, 54], raw: [63, 54], note: /Excluded from official result · 1/, excluded: 1 },
  ]) {
    const vote = await data("votes/" + id);
    assert.equal(vote.is_accepted, accepted);
    assert.deepEqual([vote.official_totals.for, vote.official_totals.against], official);
    assert.deepEqual([vote.roll_call.for, vote.roll_call.against], raw);
    assert.equal(vote.excluded_from_official_total, excluded);
    assert.equal(vote.totals_match, id !== 23582);
    await visit("votes/" + id);
    const outcome = page.locator("main header [data-accepted]");
    assert.equal(await outcome.getAttribute("data-accepted"), accepted ? "yes" : "no");
    const text = await outcome.innerText();
    assert.ok(text.includes(`${official[0]} for, ${official[1]} against`), text);
    assert.ok(text.includes(`${official[0] + official[1]} of 120`), text);
    assert.match(text, /official Knesset result/);
    assert.match(text, note);
    if (id !== 29068) assert.ok(text.includes(`Roll call · ${raw[0]} for · ${raw[1]} against`), text);
    await outcome.locator('a[href="#numbers"]').click();
    await page.locator("main details[open] #numbers").waitFor();
  }

  await visit("votes?on=2018-03-15&view=final");
  const card = page.locator('main a[href*="/votes/29345"]').first();
  assert.match(await card.innerText(), /62 for · 54 against.*Official result/s);
  assert.match(await card.innerText(), /Roll call · 63 for · 54 against.*Excluded from official result · 1/s);
  await visit("match?term=20&q=29345#a=f");
  await page.getByRole("button", { name: /Edit answer/ }).waitFor();
  assert.match(await page.locator("main").innerText(), /62 for · 54 against · Official result · Roll call · 63 for · 54 against/);

  const [rejected] = await data("bills?q=2016679&third_reading=true");
  assert.equal(rejected.reached_third_reading, true);
  assert.equal(rejected.passed_third_reading, false);
  assert.deepEqual(await data("bills?q=2016679&passed=true"), []);
  await visit("bills?q=2016679");
  const row = page.locator('main li:has(a[href*="/bills/2016679"])');
  assert.doesNotMatch(await row.innerText(), /passed third reading/);
  await page.locator('main input[name="passed"]').check();
  await page.locator("main form button").click();
  await page.waitForURL(u => u.searchParams.get("q") === "2016679" && u.searchParams.get("passed") === "1");
  assert.equal(await row.count(), 0);
  assert.match(await page.locator("main").innerText(), /Nothing found/);
  await visit("bills?q=2159661&passed=1");
  assert.match(await page.locator('main li:has(a[href*="/bills/2159661"])').innerText(), /passed third reading/);
  const [published] = await data("bills?q=2019559&passed=true");
  assert.equal(published.passage_source, "bill_status");
  assert.equal(published.third_reading_accepted, false);
  await visit("votes/38703");
  assert.match(await page.locator("main header").innerText(), /No majority for adoption.*published as law/s);
  await visit("bills/2019559");
  assert.match(await page.locator("main header").innerText(), /No recorded third-reading vote confirms passage/);
  await visit("bills/483813");
  assert.match(await page.locator("main header").innerText(), /Vote outcome · passed third reading \(Official result\)/);
  await visit("bills?q=2223990&passed=1");
  assert.match(await page.locator("main").innerText(), /passed third reading \(Bill status\)/);
  console.log("Official decisions, raw tallies and passed-only bills passed.");
} finally {
  await browser.close();
}
