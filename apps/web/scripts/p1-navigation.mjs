// Against the local December 2026 data copy. Same setup as historical-navigation.mjs.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ baseURL: process.argv[2] ?? "http://127.0.0.1:3000", viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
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

  await visit("/en/match?term=25");
  await page.getByRole("button", { name: "For", exact: true }).click();
  await page.waitForURL(u => u.searchParams.get("a") === "f");
  const url = new URL(page.url());
  assert.equal(url.searchParams.get("q").split(",").length, 12);
  await visit("/he/match" + url.search);
  assert.equal(await page.locator("main progress").getAttribute("value"), "1");

  // Finish with a single winner, then edit an answer and return to the results.
  url.searchParams.set("a", "fffffafffff");
  for (const lang of ["ru", "he", "ar", "en"]) {
    await visit(`/${lang}/match` + url.search);
    await page.locator("main button[aria-pressed]").first().click();
    await belowHeader("main h2");
    await belowHeader("main ol li:first-child strong a");
  }
  assert.equal(await page.locator("main ol li strong a").first().innerText(), "Otzma Yehudit");
  await page.getByRole("button", { name: /^Edit answer/ }).first().click();
  await page.getByRole("button", { name: "Against", exact: true }).click();
  await belowHeader("main ol li:first-child strong a");

  // These six eligible questions from three sitting days cannot be an automatic set.
  const linked = "46611,46496,46462,46355,46670,46298";
  await visit(`/en/match?term=25&q=${linked}&a=ffffff`);
  assert.match(await page.locator("main").innerText(), /different selection of votes/);
  assert.match(await page.locator("main h2").innerText(), /votes in this link/);
  await page.getByRole("button", { name: "Start over" }).click();
  await page.waitForURL(u => !u.searchParams.has("a"));
  assert.equal(new URL(page.url()).searchParams.get("q"), linked);
  await page.reload();
  assert.equal(await page.locator("main progress").getAttribute("max"), "6");
  await page.getByRole("link", { name: /Take the current quiz/ }).click();
  await page.waitForURL(u => !u.searchParams.has("q") && u.searchParams.get("term") === "25");
  assert.equal(await page.locator("main progress").getAttribute("max"), "12");
  await visit("/en/match?term=24&q=41904,37796&a=fa");
  assert.equal(await page.locator("main progress").getAttribute("value"), "0");
  assert.deepEqual(errors, []);
  console.log("Topic links, MK tracking and shared quizzes passed.");
} finally {
  await browser.close();
}
