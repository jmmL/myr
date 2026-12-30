import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/** Every step of a game sends new objects for the same cards. */
let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

describe('a card on the battlefield when the game moves on', () => {
  it('keeps its picture and stays still, and still follows a change of card', async () => {
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/CardArt.fixture.html`);
    await page.waitForSelector('.card-image--crop');
    await page.waitForTimeout(400);
    const seen = await page.evaluate(async () => {
      const tile = document.querySelector('.card-tile')!;
      const where = () => { const r = tile.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(); };
      const places = new Set([where()]);
      let gone = 0;
      const watch = new MutationObserver((list) => { for (const m of list) gone += [...m.removedNodes].filter((n) => n instanceof Element && n.matches('.card-image--crop')).length; });
      watch.observe(tile, { childList: true, subtree: true });
      for (let step = 0; step < 4; step++) {
        (window as unknown as { nextView: () => void }).nextView();
        for (let f = 0; f < 6; f++) { await new Promise(requestAnimationFrame); places.add(where()); }
      }
      watch.disconnect();
      return { gone, places: places.size };
    });
    expect(seen).toEqual({ gone: 0, places: 1 });
    await page.evaluate(() => (window as unknown as { nextView: (n: string) => void }).nextView('Runeclaw Bear'));
    await page.waitForFunction(() => document.querySelector('.card-image--crop')?.outerHTML.includes('Runeclaw'));
    await page.close();
  });
});
