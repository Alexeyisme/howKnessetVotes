// Run against the local web and API with the recorded slice plus the 24th/26th Knesset data.
// npm install --no-save --package-lock=false playwright-core
// CHROMIUM_PATH=/path/to/chromium node scripts/historical-navigation.mjs [base-url]
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({ baseURL: process.argv[2] ?? "http://127.0.0.1:3000" });
  page.setDefaultTimeout(10000);
  const header = page.locator("header select");
  const term = () => new URL(page.url()).searchParams.get("term");
  const switchTo = async (value) => {
    await header.selectOption(value);
    await page.waitForURL(url => url.searchParams.get("term") === value);
    assert.equal(await header.inputValue(), value);
  };
  for (const path of ["members", "bills", "factions"]) {
    await page.goto(`/en/${path}?term=24`);
    await switchTo("25");
    assert.equal(await page.locator("main select[name=term]").count(), 0);
    if (path !== "factions") {
      await page.locator("main form button").click();
      await page.waitForURL(url => url.searchParams.has("q"));
      assert.equal(term(), "25");
    }
  }
  await page.goto("/en/compare?term=24&kind=members&a=23639&b=30300");
  await page.locator('main a[href*="/members/30300"]').first().click();
  await page.waitForURL("**/members/30300?term=24");
  await page.locator('main a[href*="/compare"]').click();
  await page.waitForURL(url => url.pathname.endsWith("/compare"));
  assert.equal(term(), "24");
  assert.equal(await page.locator('select[name="a"]').inputValue(), "30300");

  await page.setViewportSize({ width: 375, height: 812 });
  for (const lang of ["en", "ru", "he", "ar"]) {
    await page.goto(`/${lang}/votes?term=24&date_to=2021-07-28&view=all`);
    await switchTo("25");
    assert.equal(new URL(page.url()).searchParams.has("date_to"), false);
    assert.equal(await page.locator("main input[name=q]").isVisible(), false);
    await page.locator("main details:has(form) summary").click();
    assert.ok(await page.locator("main input[name=q]").isVisible());
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }

  await page.goto("/en/votes/46956?term=26");
  const missing = page.locator('details:has(> summary:text("Members with no record"))');
  await missing.locator("summary").click();
  assert.equal(await missing.locator('li a[href$="?term=26"]').count(), 20);
  assert.match(await page.locator("main").innerText(), /24 \/ 27/);
  console.log("Historical navigation, mobile filters and participation passed.");
} finally {
  await browser.close();
}
