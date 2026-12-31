// Against the local December 2026 data copy. Same setup as historical-navigation.mjs.
// Set UMAMI_WEBSITE_ID on the local server to exercise the tracker configuration as well.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const baseURL = process.argv[2] ?? "http://127.0.0.1:3000";
  const context = await browser.newContext({ baseURL, viewport: { width: 375, height: 812 } });
  context.setDefaultTimeout(10000);
  const errors = [];
  context.on("weberror", e => errors.push(e.error().message));
  const page = await context.newPage();
  // The Next.js server runs without the analytics proxy. Exercise the URL and referrer
  // configuration with a local stand-in and never send test choices to an analytics service.
  await context.route("**/u/script.js", route => route.fulfill({
    contentType: "text/javascript",
    body: `if (document.currentScript.dataset.excludeHash !== "true") throw Error("Analytics would capture shared answers");
           const clean = window[document.currentScript.dataset.beforeSend];
           const payload = clean("event", { url: location.href, referrer: document.referrer });
           const sample = clean("event", { url: "/en/search?q=education", referrer: "/en/match?q=42&a=f" });
           if (sample.url !== "/en/search?q=education" || sample.referrer !== "/en/match") throw Error("Unsafe quiz referrer");
           fetch("/u/api/send", { method: "POST", body: JSON.stringify(payload) });`,
  }));
  await context.route("**/u/api/send", route => route.fulfill({ json: {} }));
  const visit = async path => {
    const response = await page.goto(path);
    assert.equal(response.status(), 200, path);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path);
  };
  const belowHeader = async selector => {
    await page.waitForFunction(sel => {
      const rect = document.querySelector(sel)?.getBoundingClientRect();
      return rect && rect.top >= document.querySelector(".site-header").getBoundingClientRect().bottom && rect.bottom <= innerHeight;
    }, selector);
  };
  await visit("/en/members/30854?term=25");
  await page.getByRole("button", { name: "Highlight on vote pages" }).click();
  await page.getByRole("button", { name: "Stop highlighting" }).waitFor();
  const status = page.locator("main [data-active] [role=status]");
  for (const [vote, expected] of [[44167, /present, did not vote/], [44184, /abstained/], [44004, /no record/],
                                  [46768, /secret ballot/], [37589, /Not listed on the roster/]]) {
    await visit("/en/votes/" + vote);
    assert.match(await status.innerText(), expected);
  }
  await visit("/en/votes/44167?term=25");
  await status.waitFor();
  const picker = page.locator("main header select");
  await picker.selectOption("30102");
  await status.locator("a[href*='/members/30102?term=25']").waitFor();
  for (const lang of ["ru", "he", "ar", "en"]) {
    await visit(`/${lang}/votes/44167?term=25`);
    await status.locator(`a[href='/${lang}/members/30102?term=25']`).waitFor();
    await visit(`/${lang}/topics/justice?term=25`);
    const cell = page.locator("td a[data-position=for]").first();
    assert.match(await cell.getAttribute("href"), new RegExp(`^/${lang}/votes/[0-9]+[?]term=25#faction-`));
    await cell.click();
    await page.locator("main :target").waitFor();
  }
  await page.getByRole("button", { name: "Stop highlighting" }).click();
  await status.waitFor({ state: "detached" });

  await visit("/en/topics/justice?term=25&view=all");
  await page.locator('main a[href*="cursor="]').first().click();
  await page.waitForURL(u => u.searchParams.has("cursor"));
  const cursor = new URL(page.url()).searchParams.get("cursor");
  const feed = page.locator('main section:has(> nav[aria-label]) li a[href*="/votes/"]');
  const feedIds = () => feed.evaluateAll(links => links.map(link => link.href));
  await feed.first().waitFor();
  const secondPage = await feedIds();
  for (const mode of ["final", null]) {
    await page.locator('section[aria-labelledby="matrix"] nav a').nth(mode ? 1 : 0).click();
    await page.waitForURL(u => u.searchParams.get("matrix") === mode && u.hash === "#matrix");
    const params = new URL(page.url()).searchParams;
    assert.equal(params.get("term"), "25");
    assert.equal(params.get("view"), "all");
    assert.equal(params.get("cursor"), cursor);
    assert.deepEqual(await feedIds(), secondPage);
    await belowHeader("#matrix");
  }

  // A secondary bill vote needs the full roll-call tally, including abstentions.
  for (const [lang, expected] of Object.entries({
    en: "7 for · 1 against · 1 abst.", ru: "7 за · 1 против · 1 возд.",
    he: "7 בעד · 1 נגד · 1 נמנעו", ar: "7 مع · 1 ضد · 1 امتنعوا",
  })) {
    await visit(`/${lang}/bills/1057303`);
    const vote = page.locator('main details li:has(a[href*="/votes/46693?"])');
    await page.locator('main details:has(a[href*="/votes/46693?"]) > summary').click();
    await vote.getByText(expected).waitFor();
  }

  // Only the first request for a pre-existing query-string share can include answers.
  const linked = "46611,46496,46462,46355,46670,46298";
  const legacy = new URL(`/en/match?term=25&q=${linked}&a=ffffff&step=3`, baseURL);
  const sensitive = /(?:[?#&]|%3f|%23|%26)(?:a|step)(?:=|%3d)/i;
  context.on("request", req => {
    const incoming = req.isNavigationRequest() && req.url() === legacy.href;
    const fields = [incoming ? "" : req.url(), req.headers().referer, req.postData()];
    if (fields.some(field => field && sensitive.test(field))) errors.push("Private answers in " + req.resourceType());
  });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { value: async ({ url }) => { window.sharedUrl = url; } });
  });
  const progress = n => page.locator(`main progress[value="${n}"]`).waitFor();
  const clean = () => assert.doesNotMatch(page.url(), sensitive);
  await visit("/en/match?term=25");
  await page.getByRole("button", { name: "For", exact: true }).click();
  await progress(1);
  await page.waitForURL(u => u.searchParams.has("q"));
  clean();
  const url = new URL(page.url());
  assert.equal(url.searchParams.get("q").split(",").length, 12);

  // Opening the question URL in another tab starts a separate quiz.
  const other = await context.newPage();
  await other.goto(url.href);
  await other.getByRole("button", { name: "Skip", exact: true }).click();
  await other.locator('main progress[value="1"]').waitFor();
  await other.close();

  await page.reload();
  await progress(1);
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await progress(0);
  await page.locator(".lang-menu summary").click();
  await page.locator('.lang-menu a[lang="he"]').click();
  await page.waitForURL(u => u.pathname === "/he/match");
  await page.locator("main button[aria-pressed]").first().and(page.locator('[aria-pressed="true"]')).waitFor();
  await progress(0);
  clean();

  // Finish with a single winner, then edit an answer and return to the results.
  for (const lang of ["ru", "he", "ar", "en"]) {
    await visit(`/${lang}/match${url.search}#a=fffffafffff`);
    await progress(11);
    clean();
    await page.locator("main button[aria-pressed]").first().click();
    await belowHeader("main h2");
    await belowHeader("main ol li:first-child strong a");
  }
  assert.equal(await page.locator("main ol li strong a").first().innerText(), "Otzma Yehudit");
  await page.getByRole("button", { name: /^Edit answer/ }).first().click();
  await progress(0);
  clean();
  await page.getByRole("button", { name: "Against", exact: true }).click();
  await belowHeader("main ol li:first-child strong a");
  assert.equal(await page.evaluate(() => window.sharedUrl), undefined);
  await page.getByText(/shared link.*each of your answers/).waitFor();
  await page.getByRole("button", { name: "Share your result" }).click();
  const shared = new URL(await page.evaluate(() => window.sharedUrl));
  assert.equal(shared.searchParams.get("q"), url.searchParams.get("q"));
  assert.equal(shared.hash, "#a=affffaffffff");
  assert.doesNotMatch(shared.search, sensitive);
  clean();
  await page.getByRole("button", { name: "Start over" }).click();
  await progress(0);
  await page.waitForURL(u => !u.searchParams.has("q"));
  await visit(shared.href);
  await page.getByRole("button", { name: "Share your result" }).waitFor();
  clean();
  await page.getByRole("button", { name: "Start over" }).click();
  await progress(0);
  await page.reload();
  await progress(0);

  // These six eligible questions from three sitting days cannot be an automatic set.
  await visit(legacy.href);
  await progress(3);
  clean();
  await page.getByRole("button", { name: "See results" }).click();
  await page.getByRole("button", { name: "Start over" }).waitFor();
  assert.match(await page.locator("main").innerText(), /different selection of votes/);
  assert.match(await page.locator("main h2").innerText(), /votes in this link/);
  await page.getByRole("button", { name: "Start over" }).click();
  await progress(0);
  assert.equal(new URL(page.url()).searchParams.get("q"), linked);
  await page.reload();
  assert.equal(await page.locator("main progress").getAttribute("max"), "6");
  await page.getByRole("link", { name: /Take the current quiz/ }).click();
  await page.waitForURL(u => !u.searchParams.has("q") && u.searchParams.get("term") === "25");
  assert.equal(await page.locator("main progress").getAttribute("max"), "12");
  await visit("/en/match?term=24&q=41904,37796#a=fa");
  await page.waitForURL(u => !u.hash);
  await progress(0);

  // With storage unavailable, the visitor can still answer in memory and navigate away.
  await page.addInitScript(() => {
    Object.defineProperty(window, "sessionStorage", { get() { throw new DOMException("Blocked", "SecurityError"); } });
  });
  await visit("/en/match?term=25");
  await page.getByRole("button", { name: "Skip", exact: true }).click();
  await progress(1);
  clean();
  await page.locator('.site-header .nav a[href^="/en/votes"]').click();
  await page.waitForURL(u => u.pathname === "/en/votes");
  assert.deepEqual(errors, []);
  console.log("Topic links, MK tracking, bill tallies, quiz privacy and sharing passed.");
} finally {
  await browser.close();
}
