import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/** The stack's box over a question on a computer: it covers neither the question, Undo, the turn steps nor the cog. */
let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

describe.each([[1280, 720], [1366, 650], [1280, 800], [1440, 900], [1920, 1080]])('%ix%i', (w, h) => {
  it.each([['ask', 1], ['ask', 6], ['ask&sheet', 1], ['ask&sheet', 6]])('%s with %i on the stack', async (query, items) => {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=6&${query}&stack=${items}`);
    await page.waitForSelector('[data-floating-stack]');
    await page.waitForTimeout(300);
    const box = async (s: string) => (await page.locator(s).first().boundingBox())!;
    const stack = await box('[data-floating-stack]');
    for (const other of ['[data-prompt-dock]', '[data-cluster-undo]', '[data-centre-strip]']) {
      const o = await box(other);
      const apart = stack.x >= o.x + o.width || o.x >= stack.x + stack.width || stack.y >= o.y + o.height || o.y >= stack.y + stack.height;
      expect(apart, other).toBe(true);
    }
    expect(stack.y).toBeGreaterThanOrEqual(0);
    await page.close();
  });
});
