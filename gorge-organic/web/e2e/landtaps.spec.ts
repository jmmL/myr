import { test, expect, type APIRequestContext, type Browser, type Page } from '@playwright/test';

/**
 * Pointing at a card in hand lights the lands its cast would tap, and casting
 * it taps those lands. Against a real dirac table, because the page and its
 * fixtures were right while the server sent no lands at all.
 */

const DIRAC = process.env.SMOKE_WIRE_DIRAC;

type Card = { id: number; name: string; types: string; tapped: boolean };
type Payment = { label: string; cast: { object: number }; plans: unknown[]; taps?: number[] };
type Decision = { seq: number; player: number; kind: string; min: number; options: Array<{ index: number; kind: string }>; payment_actions?: Payment[] };
type Game = { join: string; seat: number; table: string; match: number; token: string };

async function pending(r: APIRequestContext, g: Game): Promise<Decision> {
  let d: Decision | null = null;
  await expect.poll(async () => {
    const p = await r.get(`${DIRAC}/api/tables/${g.table}/matches/${g.match}/pending?seat=${g.seat}&token=${encodeURIComponent(g.token)}`);
    if (p.ok()) d = (await p.json()) as Decision;
    return p.ok();
  }, { timeout: 30_000, intervals: [50] }).toBe(true);
  return d as unknown as Decision;
}

async function battlefield(r: APIRequestContext, g: Game): Promise<Card[]> {
  const v = await r.get(`${DIRAC}/api/tables/${g.table}/matches/${g.match}/view?seat=${g.seat}&token=${encodeURIComponent(g.token)}`);
  return ((await v.json()) as { players: Array<{ seat: number; battlefield: Card[] }> }).players.find((p) => p.seat === g.seat)?.battlefield ?? [];
}

async function handOf(r: APIRequestContext, g: Game): Promise<Card[]> {
  const v = await r.get(`${DIRAC}/api/tables/${g.table}/matches/${g.match}/view?seat=${g.seat}&token=${encodeURIComponent(g.token)}`);
  return ((await v.json()) as { players: Array<{ seat: number; hand: Card[] | null }> }).players.find((p) => p.seat === g.seat)?.hand ?? [];
}

/** Plays a land a turn and passes until three lands are untapped and a card can be cast with them. */
async function reachACast(r: APIRequestContext, g: Game): Promise<Decision | null> {
  for (let i = 0; i < 300; i++) {
    const d = await pending(r, g);
    if (d.kind === 'game_over') return null;
    if (d.kind === 'priority' && !d.options.some((o) => o.kind === 'play_land') && (d.payment_actions ?? []).some((a) => a.plans.length > 0)) {
      const lands = (await battlefield(r, g)).filter((c) => /\bLand\b/.test(c.types) && !c.tapped);
      if (lands.length >= 3) return d;
    }
    const pick = d.kind === 'priority'
      ? [(d.options.find((o) => o.kind === 'play_land') ?? d.options.find((o) => o.kind === 'pass') ?? d.options[0]).index]
      : d.options.slice(0, d.min).map((o) => o.index);
    const resp = await r.post(`${DIRAC}/api/tables/${g.table}/matches/${g.match}/intent`, {
      headers: { Authorization: `Bearer ${g.token}` }, data: { seq: d.seq, player: d.player, choices: pick },
    });
    if (!resp.ok()) return null; // a combination this simple player got wrong: deal again
  }
  return null;
}

/** A page without card pictures: a server still fetching them holds every connection, and clicks wait behind them. */
async function tablePage(browser: Browser): Promise<Page> {
  const page = await browser.newPage();
  await page.route('**/art/**', (r) => r.abort());
  return page;
}

/** Whether a permanent shows the ring: on its own tile, or on the pile it stands in. */
const ringed = (page: Page, id: number) => page.evaluate((obj) => {
  const own = document.querySelector<HTMLElement>(`.quadrant .card-tile[data-obj="${obj}"].autopay-tap`);
  const pile = [...document.querySelectorAll<HTMLElement>('.quadrant [data-obj-group]')].find((el) => el.dataset.objGroup?.split(',').includes(String(obj)));
  const el = own ?? pile?.querySelector<HTMLElement>('.card-tile.autopay-tap') ?? null;
  return el !== null && getComputedStyle(el).boxShadow !== 'none';
}, id);

test.describe('gorged [dirac] lands a cast would tap', () => {
  test.skip(!DIRAC, 'SMOKE_WIRE_DIRAC unset — run via scripts/smoke.sh');

  test('pointing at a card lights its lands, and dragging it out taps those lands', async ({ browser, request }) => {
    test.setTimeout(180_000);
    let g: Game | null = null;
    let d: Decision | null = null;
    for (let seed = 1; seed <= 8 && d === null; seed++) {
      g = (await (await request.post(`${DIRAC}/api/games`, { data: { format: 'constructed', seed } })).json()) as Game;
      d = await reachACast(request, g);
    }
    expect(d, 'a game with something to cast').not.toBeNull();
    const game = g as Game;
    const casts = ((d as Decision).payment_actions ?? []).filter((a) => a.plans.length > 0);

    const page = await tablePage(browser);
    await page.goto(`${DIRAC}${game.join}`, { waitUntil: 'domcontentloaded' });
    const card = (id: number) => page.locator(`.handfan [data-obj="${id}"]`).first();
    let last: { x: number; y: number } | null = null;
    for (const c of casts) {
      expect(c.taps?.length, `${c.label}: the server names the lands`).toBeGreaterThan(0);
      await card(c.cast.object).waitFor({ state: 'visible', timeout: 30_000 });
      await page.mouse.move(600, 560); // off the fan, so no raised card covers this one
      const box = await card(c.cast.object).boundingBox();
      if (!box) throw new Error(`${c.label} is not on screen`);
      last = { x: box.x + Math.min(60, box.width / 2), y: box.y + 25 };
      await page.mouse.move(last.x, last.y, { steps: 4 });
      for (const id of c.taps ?? []) await expect.poll(() => ringed(page, id), { message: `${c.label} lights ${id}` }).toBe(true);
    }

    const cast = casts[casts.length - 1];
    const at = last as { x: number; y: number };
    await page.mouse.down();
    await page.mouse.move(at.x, at.y - 260, { steps: 8 });
    for (const id of cast.taps ?? []) expect(await ringed(page, id), `${cast.label} keeps ${id} lit while dragged`).toBe(true);
    await page.close();
  });

  test('a click on a land floats its mana, and the next cast is paid with it', async ({ browser, request }) => {
    test.setTimeout(180_000);
    // A creature to cast, and a basic land that can pay for it.
    let g: Game | null = null;
    let cast: Payment | null = null;
    let land: Card | undefined;
    let before: Card[] = [];
    for (let seed = 1; seed <= 16 && land === undefined; seed++) {
      g = (await (await request.post(`${DIRAC}/api/games`, { data: { format: 'constructed', seed } })).json()) as Game;
      const d = await reachACast(request, g);
      if (d === null) continue;
      before = await battlefield(request, g);
      const creatures = (await handOf(request, g)).filter((c) => /\bCreature\b/.test(c.types)).map((c) => c.id);
      for (const a of d.payment_actions ?? []) {
        if (!creatures.includes(a.cast.object)) continue;
        land = before.find((c) => /^Basic Land/.test(c.types) && !c.tapped && a.taps?.includes(c.id));
        if (land) { cast = a; break; }
      }
    }
    expect(land, 'a creature to cast and a basic land to pay with').toBeDefined();
    const game = g as Game;
    const tapped = async () => (await battlefield(request, game)).filter((c) => c.tapped && !before.find((b) => b.id === c.id)?.tapped).map((c) => c.id);

    const page = await tablePage(browser);
    await page.goto(`${DIRAC}${game.join}`, { waitUntil: 'domcontentloaded' });
    // The land's own tile, or the pile it stands in: a click there taps one of the pile.
    const tile = page.locator(`.quadrant[data-seat="${game.seat}"] .card-tile`).and(page.locator(`[aria-label*="${(land as Card).name}"], :has([alt*="${(land as Card).name}"]), :has-text("${(land as Card).name}")`)).first();
    await tile.click();
    await expect.poll(async () => (await tapped()).length, { message: 'a click taps one land' }).toBe(1);
    expect((await pending(request, game)).kind, 'and nothing passes while the mana floats').toBe('priority');
    await page.locator('[data-cluster-undo]').click();
    await expect.poll(tapped, { message: 'Undo untaps it' }).toEqual([]);

    await tile.click();
    await expect.poll(async () => (await tapped()).length).toBe(1);
    const [clicked] = await tapped();
    await expect(page.locator('[data-choose-lands], [data-hand-more]'), 'how a cast is paid for is not among the ways to play a card').toHaveCount(0);
    const card = page.locator(`.handfan [data-obj="${(cast as Payment).cast.object}"] .face`);
    await card.focus();
    await page.keyboard.press('Enter');
    const menu = page.locator('[data-hand-choice-menu] [role="menuitem"]');
    if (await menu.first().waitFor({ timeout: 1_000 }).then(() => true, () => false)) await menu.first().click();
    await expect.poll(async () => (await tapped()).length, { message: 'the cast taps the rest of its cost, no more' }).toBe((cast as Payment).taps?.length);
    expect(await tapped(), 'the land clicked is one of those that paid').toContain(clicked);
    await page.close();
  });
});
