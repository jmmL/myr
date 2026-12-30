// Drives the test arena (separate port) through one FDN and one MH3 game start and reports what the hand shows.
// usage: node organic/arena_games_check.mjs <base-url> <out-dir>   (system Chrome, no browser download)
import { chromium } from '../wt-arena-merge/web/node_modules/playwright-core/index.mjs';
import fs from 'node:fs';
const [base, out] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const result = {};
let failed = false;
for (const set of ['FDN', 'MH3']) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  const r = { set, errors };
  try {
    await page.goto(base, { waitUntil: 'networkidle', timeout: 60000 });
    await page.getByTestId('playvsbot').waitFor({ timeout: 30000 });
    const toggle = page.getByTestId('card-set').getByText(set, { exact: true });
    r.setToggleShown = (await toggle.count()) > 0;
    if (r.setToggleShown) await toggle.click();
    await page.screenshot({ path: `${out}/${set}-lobby.png` });
    r.botOptions = await page.getByTestId('bot-policy').locator('option').allTextContents();
    await page.getByRole('button', { name: /start game/i }).click();
    // the table: wait for hand cards (a mulligan or a first hand), up to 2 minutes (bot load + opening)
    await page.waitForSelector('[class*="hand"], .hand-fan, [data-testid*="hand"]', { timeout: 120000 });
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/${set}-table.png` });
    r.chips = await page.locator('.payment-shortcut').allTextContents();
    r.reachedTable = true;
  } catch (e) {
    r.reachedTable = false; r.error = String(e).slice(0, 300); failed = true;
    await page.screenshot({ path: `${out}/${set}-failed.png` }).catch(() => {});
  }
  result[set] = r;
  await page.close();
}
await browser.close();
fs.writeFileSync(`${out}/result.json`, JSON.stringify(result, null, 1));
console.log(JSON.stringify(result, null, 1));
process.exit(failed ? 1 : 0);
