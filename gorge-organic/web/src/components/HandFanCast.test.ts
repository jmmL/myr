import { type Browser, type Page } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/**
 * HandFanCast.test.ts is the mounted regression proof for the ManaBrew
 * plan-less cast on the hand fan. In BOTH Auto-pay modes the fan must render the CAST button for
 * a plan-less payment action and the click must reach onCastPayment: castable
 * Actions offers the action in both (castAction falls back to announce-then-
 * pay for it), so a missing button would hide the only route to the cast.
 */

let browser: Browser;
let url = '';

beforeAll(async () => {
  url = browserURL;
  browser = await sharedBrowser();
});

type FixtureWindow = { __casts: () => unknown[] };
const casts = (page: Page) => page.evaluate(() => (window as unknown as FixtureWindow).__casts());

async function open(surface: 'autopay-off' | 'autopay-on', chips = true): Promise<Page> {
  const page = await browser.newPage({ viewport: { width: 1100, height: 700 } });
  const q = chips ? '' : '&chips=0';
  await page.goto(`${url}src/components/HandFanCast.fixture.html?case=${surface}${q}`);
  return page;
}

describe('HandFan plan-less ManaBrew cast', () => {
  it('with Auto-pay OFF renders the CAST shortcut and the click reaches onCastPayment', async () => {
    const page = await open('autopay-off');
    const button = page.locator('[data-payment-card="pay-4ad785b7"]');
    await expect.poll(() => button.count()).toBe(1);
    expect(await casts(page)).toEqual([]);
    await button.click();
    await expect.poll(() => casts(page)).toEqual(['pay-4ad785b7']);
    await page.close();
  });

  it('with Auto-pay ON renders the CAST shortcut for the plan-less action and the click reaches onCastPayment', async () => {
    const page = await open('autopay-on');
    const button = page.locator('[data-payment-card="pay-4ad785b7"]');
    await expect.poll(() => button.count()).toBe(1);
    expect(await casts(page)).toEqual([]);
    await button.click();
    await expect.poll(() => casts(page)).toEqual(['pay-4ad785b7']);
    await page.close();
  });
});

describe('HandFan cast chip under a mouse', () => {
  it('stands still while its card rises, and a click where it was casts', async () => {
    const page = await open('autopay-on');
    const chip = page.locator('[data-payment-card="pay-4ad785b7"]');
    const top = async (selector: string) => (await page.locator(selector).boundingBox())!.y;
    await expect.poll(() => chip.count()).toBe(1);
    const at = (await chip.boundingBox())!;
    const card = await top('.card[data-obj="54"]');
    await page.mouse.move(at.x + at.width / 2, at.y - 8);
    for (let i = 0; i < 6; i++) {
      expect(Math.abs((await chip.boundingBox())!.y - at.y)).toBeLessThan(2.5);
      await page.waitForTimeout(40);
    }
    await expect.poll(() => top('.card[data-obj="54"]')).toBeLessThan(card - 30);
    await page.mouse.click(at.x + at.width / 2, at.y + at.height / 2);
    await expect.poll(() => casts(page)).toEqual(['pay-4ad785b7']);
    await page.close();
  });
});

describe('HandFan drag-onto-battlefield (?chips=0)', () => {
  async function cardGrabPoint(page: Page): Promise<{ x: number; y: number }> {
    const face = page.locator('[data-obj="54"] .face');
    await expect.poll(() => face.count()).toBe(1);
    const box = await face.boundingBox();
    if (!box) throw new Error('hand card face has no bounding box');
    return { x: box.x + box.width / 2, y: Math.min(box.y + 30, 680) };
  }

  it('dragging a playable card upward onto the battlefield shows "Release to cast" and casts on pointerup', async () => {
    const page = await open('autopay-off', false);
    expect(await page.locator('[data-payment-card]').count()).toBe(0);
    const start = await cardGrabPoint(page);
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(start.x, start.y - 160, { steps: 10 });
    const hint = page.locator('[data-drag-hint]');
    await expect.poll(() => hint.textContent()).toContain('Release to cast');
    await page.mouse.up();
    await expect.poll(() => casts(page)).toEqual(['pay-4ad785b7']);
    await page.close();
  });

  it('dragging slightly sideways and releasing inside the hand cancels without casting', async () => {
    const page = await open('autopay-off', false);
    const start = await cardGrabPoint(page);
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(start.x + 36, start.y, { steps: 6 });
    const hint = page.locator('[data-drag-hint]');
    await expect.poll(() => hint.textContent()).toContain('Drag to battlefield');
    await page.mouse.up();
    await expect.poll(() => hint.count()).toBe(0);
    expect(await casts(page)).toEqual([]);
    await page.close();
  });

  it('pressing Escape mid-drag cancels without casting', async () => {
    const page = await open('autopay-off', false);
    const start = await cardGrabPoint(page);
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(start.x, start.y - 160, { steps: 10 });
    const hint = page.locator('[data-drag-hint]');
    await expect.poll(() => hint.textContent()).toContain('Release to cast');
    await page.keyboard.press('Escape');
    await expect.poll(() => hint.count()).toBe(0);
    await page.mouse.up();
    expect(await casts(page)).toEqual([]);
    await page.close();
  });

  it('dragging from the center of the card artwork <img> does not hijack via native drag and casts cleanly', async () => {
    const page = await browser.newPage({ viewport: { width: 1100, height: 700 } });
    const tinySvg = '<svg xmlns="http://www.w3.org/2000/svg" width="626" height="457"><rect width="100%" height="100%" fill="#335577"/></svg>';
    await page.route('**/art/named**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          name: 'Aether Vial',
          image_uris: {
            normal: '/art/blob/aether-vial.svg',
            art_crop: '/art/blob/aether-vial.art.svg',
          },
        }),
      });
    });
    await page.route('**/art/blob/**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'image/svg+xml',
        body: tinySvg,
      });
    });
    await page.goto(`${url}src/components/HandFanCast.fixture.html?case=autopay-off&chips=0`);

    const img = page.locator('[data-obj="54"] .face img').first();
    await expect.poll(() => img.count()).toBe(1);
    expect(await img.getAttribute('draggable')).toBe('false');
    const userDrag = await img.evaluate((el) => getComputedStyle(el).getPropertyValue('-webkit-user-drag'));
    expect(userDrag).toBe('none');

    const box = await img.boundingBox();
    if (!box) throw new Error('card artwork img has no bounding box');
    const startX = box.x + box.width / 2;
    const startY = box.y + box.height / 2;

    await page.evaluate(() => {
      (window as unknown as { __nativeDragStarted: number }).__nativeDragStarted = 0;
      document.addEventListener('dragstart', (e) => {
        if (!e.defaultPrevented) {
          (window as unknown as { __nativeDragStarted: number }).__nativeDragStarted += 1;
        }
      });
    });

    await page.mouse.move(startX, startY);
    await page.mouse.down();
    await page.mouse.move(startX, startY - 220, { steps: 10 });
    const hint = page.locator('[data-drag-hint]');
    await expect.poll(() => hint.textContent()).toContain('Release to cast');
    await page.mouse.up();
    await expect.poll(() => casts(page)).toEqual(['pay-4ad785b7']);
    const nativeDragHijacks = await page.evaluate(() => (window as unknown as { __nativeDragStarted: number }).__nativeDragStarted);
    expect(nativeDragHijacks).toBe(0);
    await page.close();
  });
});
