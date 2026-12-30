import { browserURL, sharedBrowser } from '../test/browser';
import { beforeAll, describe, expect, it } from 'vitest';

const posts = (page: import('playwright').Page): Promise<{ seq: number; player: number; choices: number[] }[]> =>
  page.evaluate(() => (window as unknown as { __posts: { seq: number; player: number; choices: number[] }[] }).__posts);

beforeAll(async () => { await sharedBrowser(); });

describe('ActionCluster pointer focus', () => {
  it('Space passes on a new decision after clicking the primary PASS button', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/HotkeyGuard.fixture.html`);
    const pass = page.locator('#cluster [data-pass-action]');
    expect(await pass.isEnabled()).toBe(true);
    await pass.click();
    await page.waitForFunction(() => (window as unknown as { __posts: unknown[] }).__posts.length === 1);
    expect(await posts(page)).toEqual([{ seq: 7, player: 0, choices: [9] }]);
    await page.evaluate(() => (window as unknown as { __newDecision: () => void }).__newDecision());
    await expect.poll(() => pass.isEnabled()).toBe(true);
    await page.evaluate(() => {
      const w = window as unknown as { __state: { passClick: () => void }; __restorePass: () => void };
      const original = w.__state.passClick.bind(w.__state);
      w.__state.passClick = () => {}; // preserve this fresh decision for the Space hotkey
      w.__restorePass = () => { w.__state.passClick = original; };
    });
    await pass.evaluate((el) => {
      el.addEventListener('click', () => {
        (window as unknown as { __focusedAtClick: boolean }).__focusedAtClick = document.activeElement === el;
      }, { capture: true, once: true });
      // A focused button also gets native Space activation. Suppress it so
      // only the global hotkey can produce the post under test.
      el.addEventListener('click', (e) => {
        if ((e as MouseEvent).detail === 0) {
          e.preventDefault();
          e.stopImmediatePropagation();
        }
      }, true);
      const original = HTMLElement.prototype.blur;
      HTMLElement.prototype.blur = function () {
        if (this === el) (window as unknown as { __passBlurCalled: boolean }).__passBlurCalled = true;
        original.call(this);
      };
    });
    await pass.click();
    expect(await page.evaluate(() => (window as unknown as { __focusedAtClick: boolean }).__focusedAtClick)).toBe(true);
    expect(await pass.evaluate((el) => document.activeElement === el)).toBe(false);
    expect(await posts(page)).toEqual([{ seq: 7, player: 0, choices: [9] }]);
    await page.evaluate(() => (window as unknown as { __restorePass: () => void }).__restorePass());
    await page.keyboard.press('Space');
    await page.waitForFunction(() => (window as unknown as { __posts: unknown[] }).__posts.length === 2, null, { timeout: 2000 });
    const after = await posts(page);
    expect(after.length).toBeGreaterThan(1);
    expect(after).toEqual([
      { seq: 7, player: 0, choices: [9] },
      { seq: 8, player: 0, choices: [9] },
    ]);
    expect(await page.evaluate(() => (window as unknown as { __passBlurCalled: boolean }).__passBlurCalled)).toBe(true);
    await page.close();
  });

  it('keyboard Enter on Undo keeps native activation and focus', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/HotkeyGuard.fixture.html`);
    const undo = page.locator('#cluster [data-cluster-undo]');
    expect(await undo.isEnabled()).toBe(true);
    await undo.focus();
    expect(await undo.evaluate((el) => document.activeElement === el)).toBe(true);
    await undo.evaluate((el) => el.addEventListener('click', (e) => {
      (window as unknown as { __keyboardClickDetail: number }).__keyboardClickDetail = (e as MouseEvent).detail;
    }, { once: true }));
    await page.keyboard.press('Enter');
    expect(await page.evaluate(() => (window as unknown as { __keyboardClickDetail: number }).__keyboardClickDetail)).toBe(0);
    expect(await page.evaluate(() => (window as unknown as { __undos: unknown[] }).__undos.length)).toBe(1);
    expect(await undo.evaluate((el) => document.activeElement === el)).toBe(true);
    await page.close();
  });

  it('a pointer click on Undo does not trap Space', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/HotkeyGuard.fixture.html`);
    const undo = page.locator('#cluster [data-cluster-undo]');
    expect(await undo.isEnabled()).toBe(true);
    await undo.evaluate((el) => el.addEventListener('click', () => {
      (window as unknown as { __focusedAtClick: boolean }).__focusedAtClick = document.activeElement === el;
    }, { capture: true, once: true }));
    await undo.click();
    expect(await page.evaluate(() => (window as unknown as { __focusedAtClick: boolean }).__focusedAtClick)).toBe(true);
    await page.waitForFunction(() => (window as unknown as { __undos: unknown[] }).__undos.length === 1);
    const first = await posts(page);
    expect(first).toEqual([]);
    await page.keyboard.press('Space');
    await page.waitForFunction(() => (window as unknown as { __posts: unknown[] }).__posts.length === 1, null, { timeout: 2000 });
    const after = await posts(page);
    expect(after.length).toBeGreaterThan(first.length);
    expect(after).toEqual([{ seq: 7, player: 0, choices: [9] }]);
    await page.close();
  });
});

describe('ActionCluster runs', () => {
  const run = (page: import('playwright').Page) => page.evaluate(() => (window as unknown as { __state: { oneShot: string } }).__state.oneShot);
  const ask = (page: import('playwright').Page) => page.evaluate(() => (window as unknown as { __ask: () => void }).__ask());

  for (const [name, query, button, idle, kind] of [
    ['Until My Turn', '', '[data-cluster-skip]', 'Until My Turn', 'hard-skip'],
    ['Resolve All', '?stack', '[data-cluster-resolve-all]', 'Resolve All', 'resolve-all'],
  ] as const) {
    it(`${name} stays lit while it runs and a press stops it`, async () => {
      const browser = await sharedBrowser();
      const page = await browser.newPage();
      await page.goto(`${browserURL}src/components/ClusterRun.fixture.html${query}`);
      const b = page.locator(`#cluster ${button}`);
      if (kind === 'resolve-all') await ask(page); // offered once there is something to pass
      expect((await b.textContent())?.trim()).toBe(idle);
      await b.click();
      expect(await run(page)).toBe(kind);
      expect((await b.textContent())?.trim()).toMatch(/^Stop /);
      expect(await b.getAttribute('class')).toContain('on');
      await b.click();
      expect(await run(page)).toBe('none');
      await expect.poll(async () => (await b.textContent())?.trim()).toBe(idle);
      await page.close();
    });
  }

  it('Stop acts on the press, and the click that ends it starts nothing', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/ClusterRun.fixture.html`);
    const b = page.locator('#cluster [data-cluster-skip]');
    await b.click();
    await b.hover();
    await page.mouse.down();
    expect(await run(page)).toBe('none');
    await page.mouse.up();
    expect(await run(page)).toBe('none');
    // A press just after it ended is not taken either; a later one is.
    await b.click();
    expect(await run(page)).toBe('none');
    await page.waitForTimeout(450);
    await b.click();
    expect(await run(page)).toBe('hard-skip');
    await page.close();
  });

  it('one press switches from one run to the other', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/ClusterRun.fixture.html?stack`);
    await ask(page);
    await page.locator('#cluster [data-cluster-resolve-all]').click();
    await page.locator('#cluster [data-cluster-skip]').click();
    expect(await run(page)).toBe('hard-skip');
    await page.locator('#cluster [data-cluster-resolve-all]').click();
    expect(await run(page)).toBe('resolve-all');
    await page.close();
  });

  it('Until My Turn is offered on their turn with nothing to pass, and passes what comes', async () => {
    const browser = await sharedBrowser();
    const page = await browser.newPage();
    await page.goto(`${browserURL}src/components/ClusterRun.fixture.html`);
    const b = page.locator('#cluster [data-cluster-skip]');
    await b.click();
    await page.evaluate(() => {
      const s = (window as unknown as { __state: { settings: object } }).__state;
      s.settings = { ...s.settings, pacing: { stepMs: 0, resolveMs: 0 } };
    });
    await ask(page);
    await page.evaluate(() => {
      const w = window as unknown as { __state: { considerAuto: (v: unknown) => void } };
      w.__state.considerAuto({ turn: 2, step: 'main1', active: 1, stack: [], players: [{ seat: 0, hand: [], battlefield: [] }] });
    });
    await page.waitForFunction(() => (window as unknown as { __posts: unknown[] }).__posts.length === 1);
    expect(await run(page)).toBe('hard-skip');
    expect(await b.isVisible()).toBe(true);
    await page.close();
  });
});
