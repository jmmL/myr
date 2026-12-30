import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/** Undo on a real page: never under a question, and one press takes back one thing. */
let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

const open = async (w: number, h: number, query: string) => {
  const page = await browser.newPage({ viewport: { width: w, height: h } });
  await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&${query}`);
  await page.waitForSelector('[data-cluster-undo]');
  await page.waitForTimeout(300);
  return page;
};
const posted = (page: Awaited<ReturnType<typeof open>>) => page.evaluate(() => (window as unknown as { __posted: string[] }).__posted);

describe.each([[1024, 700], [1280, 720], [1280, 800], [1366, 768], [1440, 900]])('on a computer, %ix%i', (w, h) => {
  it('stays in sight of a question with a long list, and a press on the question is not a press on it', async () => {
    const page = await open(w, h, 'ask&sheet');
    const dock = (await page.locator('[data-prompt-dock]').boundingBox())!;
    const undo = (await page.locator('[data-cluster-undo]').boundingBox())!;
    const overlap = Math.min(dock.x + dock.width, undo.x + undo.width) > Math.max(dock.x, undo.x) && Math.min(dock.y + dock.height, undo.y + undo.height) > Math.max(dock.y, undo.y);
    expect(overlap).toBe(false);
    expect(dock.y).toBeGreaterThanOrEqual(0);
    const title = (await page.locator('[data-prompt-dock] .title').boundingBox())!;
    await page.mouse.click(title.x + 10, title.y + title.height / 2);
    expect(await posted(page)).toEqual([]);
    await page.close();
  });
});

it('while paying by hand it takes back the last land, and with none tapped the cast', async () => {
  for (const [query, index] of [['land', 2], ['none', 1]] as const) {
    const page = await open(1280, 800, `ask&paying=${query}`);
    await page.locator('[data-cluster-undo]').click();
    await expect.poll(() => posted(page)).toHaveLength(1);
    const [sent] = await posted(page);
    expect(sent).not.toContain('/undo');
    expect(sent.replaceAll(' ', '')).toContain(`[${index}]`);
    await page.close();
  }
});
