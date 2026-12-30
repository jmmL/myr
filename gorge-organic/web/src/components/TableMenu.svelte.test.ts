import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

describe('the phone menu\'s Concede', () => {
  let browser: Browser;
  beforeAll(async () => {
    browser = await sharedBrowser();
  });

  async function menu() {
    const page = await browser.newPage({ viewport: { width: 402, height: 778 } });
    await page.goto(`${browserURL}src/components/TableMenu.fixture.html`);
    const conceded = () => page.evaluate(() => (window as unknown as { counts: { conceded: number } }).counts.conceded);
    const open = () => page.locator('[data-table-menu]').click();
    await open();
    return { page, conceded, open, concede: page.locator('[data-menu-concede]') };
  }

  it('takes two taps in a row', async () => {
    const { page, conceded, concede } = await menu();
    await concede.click();
    expect(await conceded()).toBe(0);
    await concede.click();
    expect(await conceded()).toBe(1);
    await page.close();
  });

  it('is disarmed by leaving the menu for the log', async () => {
    const { page, conceded, open, concede } = await menu();
    await concede.click();
    await page.locator('[data-menu-log]').click();
    await open();
    expect(await concede.textContent()).toBe('Concede');
    await concede.click();
    expect(await conceded()).toBe(0);
    await page.close();
  });
});

describe('the menu on a computer', () => {
  it('drops from the cog with the options, the log and the shortcuts, and shuts on a click elsewhere', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${browserURL}src/components/TableMenu.fixture.html`);
    const items = page.locator('[role="dialog"] button');
    await page.locator('[data-table-menu]').click();
    expect((await items.allInnerTexts()).map((t) => t.split('\n')[0])).toEqual(['Options', 'Game log', 'Keyboard shortcuts']);
    await page.mouse.click(640, 700);
    expect(await items.count()).toBe(0);
    await page.close();
  });
});
