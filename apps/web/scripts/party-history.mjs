// Against a local copy with the 16th, 19th, 20th and 24th Knessets. Setup as in historical-navigation.mjs.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const page = await browser.newPage({
    baseURL: process.argv[2] ?? "http://127.0.0.1:3000",
    viewport: { width: 375, height: 812 },
  });
  page.setDefaultTimeout(10000);
  const cards = page.locator('main section a[href*="/votes/"]');
  const visit = async path => {
    const response = await page.goto(path);
    assert.equal(response.status(), 200, path);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path);
  };
  for (const lang of ["en", "ru", "he", "ar"]) {
    await visit(`/${lang}/parties/likud?term=19`);
    for (const id of [804, 842]) {
      await page.locator(`main header a[href="/${lang}/factions/${id}?term=19"]`).waitFor();
    }
    for (const id of [21716, 20661]) {
      await page.locator(`main a[href="/${lang}/votes/${id}?term=19"]`).waitFor();
    }
  }

  // Start 30 records before the split so that the link crosses it exactly.
  const cursor = Buffer.from(JSON.stringify(["2014-07-14", 21128])).toString("base64");
  await visit(`/en/parties/likud?term=19&view=all&cursor=${encodeURIComponent(cursor)}`);
  assert.equal(await cards.last().getAttribute("href"), "/en/votes/21093?term=19");
  assert.match(await cards.last().innerText(), /Likud: majority/);
  await page.locator('main a[href*="cursor="]').click();
  await page.waitForURL(u => u.searchParams.has("cursor") && u.searchParams.get("cursor") !== cursor);
  assert.equal(await cards.first().getAttribute("href"), "/en/votes/21091?term=19");
  assert.match(await cards.first().innerText(), /Likud Yisrael Beytenu: majority/);

  await page.locator("header select").selectOption("20");
  await page.waitForURL(u => u.pathname === "/en/parties/likud" && u.searchParams.get("term") === "20");
  const params = new URL(page.url()).searchParams;
  assert.equal(params.has("cursor"), false);
  assert.equal(params.get("view"), "all");
  await page.locator('main a[href*="/members/"][href$="?term=20"]').first().waitFor();

  await visit("/en/parties/yesh-atid?term=16");
  assert.match(await page.locator("main header").innerText(), /No faction is listed/);
  assert.equal(await cards.count(), 0);

  await visit("/en/parties/yisrael-baaliyah?term=16");
  assert.match(await page.locator("main header").innerText(), /No roll-call records for this list/);
  assert.equal(await cards.count(), 0);
  await page.locator('main header a[href="/en/factions/53?term=16"]').click();
  await page.waitForURL("**/factions/53?term=16");
  await page.locator('main a[href*="/members/"]').first().waitFor();

  // Two lists of the same name have records for the same vote on a transition day.
  await visit("/en/parties/yamina?term=24&view=all");
  const overlap = page.locator('main a[href="/en/votes/37564?term=24"]');
  assert.equal(await overlap.count(), 1);
  assert.match(await overlap.innerText(), /Yamina \(6 April 2021/);
  assert.match(await overlap.innerText(), /Yamina \(15 August 2022/);
  console.log("Party history, pagination across a split, term switching and overlapping lists passed.");
} finally {
  await browser.close();
}
