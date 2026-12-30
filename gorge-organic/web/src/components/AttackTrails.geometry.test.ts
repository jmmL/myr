import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/** The attack trails on a real page: behind the cards, and with a mark that covers no number or name. */
let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

const open = async (w: number, h: number, query: string, reducedMotion: 'reduce' | 'no-preference' = 'no-preference') => {
  const page = await browser.newPage({ viewport: { width: w, height: h }, reducedMotion });
  await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&${query}`);
  await page.waitForSelector('[data-attack-mark]');
  await page.waitForTimeout(400);
  return page;
};
type Page = Awaited<ReturnType<typeof open>>;

/** what of the board the mark lies over, of the things a player reads there */
const covered = (page: Page) => page.evaluate(() => {
  const m = document.querySelector('[data-attack-mark]')!.getBoundingClientRect();
  const out: string[] = [];
  for (const el of document.querySelectorAll('[data-life], [data-lives] [data-count], [data-seat-box] [data-count], .stats span, .card-tile .art-name')) {
    const range = document.createRange();
    range.selectNodeContents(el);
    const r = range.getBoundingClientRect();
    if (r.width > 0 && Math.min(r.right, m.right) - Math.max(r.left, m.left) > 1 && Math.min(r.bottom, m.bottom) - Math.max(r.top, m.top) > 3) out.push(el.className + ':' + el.textContent);
  }
  return out;
});
/** a picture of the moving embers */
const sparks = (page: Page) => page.evaluate(() => (document.querySelectorAll('[data-attack-trails] canvas')[1] as HTMLCanvasElement).toDataURL());

describe.each([[402, 778], [750, 382], [1280, 800]])('at %ix%i', (w, h) => {
  it('gives two attackers one stream and one mark, which covers nothing you read', async () => {
    const page = await open(w, h, 'fight=2');
    expect(await page.locator('[data-attack-mark]').allInnerTexts()).toEqual(['9']);
    expect(await covered(page)).toEqual([]);
    const behind = await page.evaluate(() => {
      const t = document.querySelector('.card-tile.attacking')!;
      return !!(document.querySelector('[data-attack-trails]')!.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING);
    });
    expect(behind).toBe(true);
    const first = await sparks(page);
    await page.waitForTimeout(120);
    expect(await sparks(page)).not.toBe(first);
    await page.close();
  });

  it('points at the planeswalker that is attacked, clear of its name and loyalty', async () => {
    const page = await open(w, h, 'walker&fight=walker');
    const id = await page.evaluate(() => [...document.querySelectorAll('.card-tile')].find((t) => t.textContent?.includes('Ajani'))!.getAttribute('data-obj'));
    expect(await page.locator('[data-attack-mark]').getAttribute('data-attack-mark')).toBe(`{"obj":${id}}`);
    const mark = (await page.locator('[data-attack-mark]').boundingBox())!;
    const card = (await page.locator(`.card-tile[data-obj="${id}"]`).boundingBox())!;
    expect(mark.x + mark.width).toBeGreaterThan(card.x);
    expect(mark.x).toBeLessThan(card.x + card.width);
    expect(await covered(page)).toEqual([]);
    await page.close();
  });
});

it('holds still for a player who asks for less motion', async () => {
  const page = await open(402, 778, 'fight=2', 'reduce');
  const first = await sparks(page);
  const rafCount = await page.evaluate(async () => {
    let count = 0;
    const orig = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (cb) => {
      count += 1;
      return orig(cb);
    };
    await new Promise((done) => setTimeout(done, 300));
    window.requestAnimationFrame = orig;
    return count;
  });
  expect(rafCount).toBeLessThanOrEqual(2);
  expect(await sparks(page)).toBe(first);
  await page.close();
});

it('follows a card that moves without a new view, also when nothing animates', async () => {
  const page = await open(1280, 800, 'walker&fight=walker', 'reduce');
  const at = async () => (await page.locator('[data-attack-mark]').boundingBox())!.x;
  const before = await at();
  await page.evaluate(() => {
    // As a row or the board's split moves it: the stage keeps its size and nothing scrolls.
    const card = [...document.querySelectorAll<HTMLElement>('.card-tile')].find((t) => t.textContent?.includes('Ajani'))!;
    card.style.position = 'relative';
    card.style.left = '60px';
  });
  await page.waitForTimeout(500);
  expect(Math.round((await at()) - before)).toBe(60);
  await page.close();
});
