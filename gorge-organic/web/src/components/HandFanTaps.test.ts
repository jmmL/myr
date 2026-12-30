import { type Browser, type Page } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

let browser: Browser;

beforeAll(async () => {
  browser = await sharedBrowser();
});

async function open(): Promise<Page> {
  const page = await browser.newPage({ viewport: { width: 1100, height: 700 } });
  await page.goto(`${browserURL}src/components/HandFanTaps.fixture.html`);
  return page;
}

/** The lands with a ring drawn round them. */
const lit = (page: Page) => page.evaluate(() => [...document.querySelectorAll<HTMLElement>('[data-lands] .card-tile.autopay-tap')]
  .filter((el) => getComputedStyle(el).boxShadow !== 'none').map((el) => Number(el.dataset.obj)).sort((a, b) => a - b));

async function over(page: Page, id: number): Promise<{ x: number; y: number }> {
  const box = await page.locator(`[data-obj="${id}"] .face`).boundingBox();
  if (!box) throw new Error(`hand card ${id} has no box`);
  const at = { x: box.x + 20, y: Math.min(box.y + 30, 680) };
  await page.mouse.move(at.x, at.y);
  return at;
}

describe('the lands a cast would tap', () => {
  it('light up while the card is pointed at, and only then', async () => {
    const page = await open();
    expect(await lit(page)).toEqual([]);
    await over(page, 54);
    await expect.poll(() => lit(page)).toEqual([11, 13]);
    await over(page, 55);
    await expect.poll(() => lit(page)).toEqual([13]);
    await over(page, 56); // a card with no payment leaves nothing lit
    await expect.poll(() => lit(page)).toEqual([]);
    await page.close();
  });

  it('stay lit while the card is dragged, and go out when it is let go', async () => {
    const page = await open();
    const at = await over(page, 54);
    await page.mouse.down();
    await page.mouse.move(at.x + 10, at.y - 200, { steps: 8 });
    await expect.poll(() => lit(page)).toEqual([11, 13]);
    await page.mouse.up();
    await page.mouse.move(5, 5);
    await expect.poll(() => lit(page)).toEqual([]);
    await page.close();
  });
});
