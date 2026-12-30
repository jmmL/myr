import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

/**
 * The table on an iPhone, both ways up: nothing a player needs may be cut
 * off, covered or off the screen (found on a phone, 24 Dec 2026).
 */
let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

type Box = { left: number; right: number; top: number; bottom: number };
const meet = (a: Box, b: Box) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;

async function measure(width: number, height: number, query: string, open = false) {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?${query}`);
  await page.waitForSelector('[data-hand-slot] .face');
  // The fixture's list of actions opens over the hand; a real table keeps it shut.
  if (open) await page.addStyleTag({ content: '[data-hot-panel] { display: none !important; }' });
  if (open) await page.locator('[data-hand-slot] .face').first().click({ position: { x: 24, y: 24 } });
  await page.waitForTimeout(open ? 400 : 150);
  const out = await page.evaluate(() => {
    // What is seen: a card in a row that scrolls counts only as far as the row shows it.
    const all = (sel: string) => [...document.querySelectorAll(sel)].flatMap((el) => {
      const r = el.getBoundingClientRect();
      const row = el.closest('.region[data-over]')?.getBoundingClientRect();
      const [left, right] = row ? [Math.max(r.left, row.left), Math.min(r.right, row.right)] : [r.left, r.right];
      return row && right <= left ? [] : [{ left, right, top: r.top, bottom: r.bottom }];
    });
    return {
      form: document.documentElement.dataset.form,
      hand: all('[data-hand-slot] .face'),
      tiles: all('.quadrant .card-tile'),
      ownSeat: all('[data-seat-box="0"]')[0],
      lives: all('[data-life]'),
      track: all('[data-turn-chip]')[0],
      slot: all('[data-hand-slot]')[0],
      zones: Object.fromEntries(['lands', 'others', 'creatures'].map((k) => [k, all(`[data-own-board] [data-zone-row="${k}"] .card-tile`)])),
      combat: all('[data-combat-bar]')[0],
      buttons: all('[data-board-stage] :is([data-action-cluster] button, [data-turn-chip], [data-table-menu])'),
    };
  });
  await page.close();
  return out;
}

describe('the buttons of an upright phone, however narrow', () => {
  for (const w of [320, 360, 402]) {
    it(`keeps the main button in one place, wide enough for its words, at ${w}px`, async () => {
      const page = await browser.newPage({ viewport: { width: w, height: 700 } });
      const places = new Set<string>();
      for (const q of ['respond&paused', 'fight']) {
        await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&${q}`);
        await page.waitForSelector('[data-action-cluster] button');
        await page.evaluate(() => document.fonts.ready);
        const m = await page.evaluate(() => {
          const box = (e: Element) => { const r = e.getBoundingClientRect(); return { left: Math.round(r.left), right: Math.round(r.right), top: r.top, bottom: r.bottom }; };
          const shown = [...document.querySelectorAll<HTMLElement>('[data-action-cluster] button')].filter((e) => e.offsetWidth > 0 && !e.closest('[data-turn-chip]'));
          return { life: box(document.querySelector('[data-seat-box="0"]')!), go: box(shown.find((e) => e.classList.contains('go'))!), buttons: shown.map((e) => ({ ...box(e), words: e.textContent?.trim(), cut: e.scrollWidth - e.clientWidth })) };
        });
        expect(m.buttons.length, q).toBeGreaterThanOrEqual(2);
        for (const [i, b] of m.buttons.entries()) {
          expect(b.right, `${b.words}`).toBeLessThanOrEqual(w);
          expect(b.cut, `${b.words}`).toBeLessThanOrEqual(0);
          expect(meet(b, m.life), `${b.words}`).toBe(false);
          for (const o of m.buttons.slice(i + 1)) expect(meet(b, o), `${b.words} and ${o.words}`).toBe(false);
        }
        expect(m.go.right - m.go.left).toBeGreaterThanOrEqual(100);
        places.add(`${m.go.left}-${m.go.right}`);
      }
      expect(places.size).toBe(1);
      await page.close();
    });
  }
});

for (const [name, w, h] of [['on its side', 750, 382], ['upright', 402, 778]] as const) {
  describe(`a phone ${name}`, () => {
    it('opens a hand of seven whole: every card on the screen, its name and cost uncovered', async () => {
      const m = await measure(w, h, 'hand=7&fight', true);
      expect(m.form).toBe(w > h ? 'short' : 'phone');
      expect(m.hand).toHaveLength(7);
      for (const c of m.hand) {
        expect(c.left).toBeGreaterThanOrEqual(0);
        expect(c.right).toBeLessThanOrEqual(w);
        expect(c.bottom).toBeLessThanOrEqual(h + 1);
      }
      // Later cards lie over earlier ones, but never over the strip with the name and cost.
      m.hand.forEach((c, i) => {
        const head = { left: c.left, right: c.left + (c.right - c.left) * 0.6, top: c.top, bottom: c.top + (c.bottom - c.top) * 0.35 };
        for (const over of m.hand.slice(i + 1)) expect(meet(head, over), `card ${i + 1}`).toBe(false);
      });
    });

    it('stands each life total in the left corner of its own edge, clear of every card, the hand and the buttons', async () => {
      const m = await measure(w, h, 'hand=7');
      expect(m.lives).toHaveLength(2);
      const middle = (b: Box) => (b.left + b.right) / 2;
      for (const life of m.lives) {
        expect(life.left).toBeLessThan(12);
        // Upright the hand runs on behind the turn steps and the band they stand on.
        const floor = w < h ? m.track.top : h;
        for (const c of m.hand) expect(meet(life, { ...c, bottom: Math.min(c.bottom, floor) })).toBe(false);
        // A tapped land leans: the corner of its bounding box is empty.
        const inner = { left: life.left + 6, right: life.right - 6, top: life.top + 6, bottom: life.bottom - 6 };
        for (const t of m.tiles) expect(meet(inner, t)).toBe(false);
        for (const b of m.buttons.filter((x) => x.right > x.left)) expect(meet(life, b)).toBe(false);
      }
      const [yours, theirs] = [...m.lives].sort((a, b) => b.top - a.top);
      expect(theirs.top).toBeLessThan(12);
      expect(yours.bottom).toBeGreaterThan(h - 20);
      expect(m.ownSeat.bottom).toBeGreaterThanOrEqual(yours.bottom);
      expect(m.hand.some((c) => middle(c) < middle(m.slot)) && m.hand.some((c) => middle(c) > middle(m.slot))).toBe(true);
    });

    it('centres the counts and the life total in each life box, every icon level with its number', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=7`);
      await page.waitForSelector('[data-seat-box]');
      const boxes = await page.locator('[data-seat-box]').evaluateAll((els) => els.map((el) => {
        const mid = (e: Element) => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; };
        const counts = [...el.querySelectorAll('[data-count]')].map((c) => ({ icon: mid(c.querySelector('svg')!), number: mid(c.querySelector('b')!) }));
        return { mid: mid(el), life: mid(el.querySelector('[data-tick]')!), counts };
      }));
      expect(boxes).toHaveLength(2);
      for (const b of boxes) {
        expect(b.counts).toHaveLength(4);
        expect(Math.abs(b.life - b.mid)).toBeLessThanOrEqual(0.75);
        const icons = b.counts.map((c) => c.icon);
        expect(Math.abs((Math.min(...icons) + Math.max(...icons)) / 2 - b.mid)).toBeLessThanOrEqual(0.75);
        for (const c of b.counts) expect(Math.abs(c.icon - c.number)).toBeLessThanOrEqual(0.75);
      }
      await page.close();
    });

    it('keeps lands on a row between the hand and the creatures, at the left, and other permanents at the right', async () => {
      const m = await measure(w, h, 'hand=7');
      const { lands, others, creatures } = m.zones as Record<string, Box[]>;
      expect(lands.length).toBeGreaterThan(0);
      expect(creatures.length).toBeGreaterThan(0);
      for (const l of lands) for (const c of creatures) expect(l.top).toBeGreaterThan(c.top + 20);
      for (const l of lands) for (const o of others) expect(l.left).toBeLessThan(o.left);
    });

    it('tucks the hand away until it is wanted, names and costs in sight', async () => {
      const m = await measure(w, h, 'hand=7&fight');
      const openHand = await measure(w, h, 'hand=7&fight', true);
      expect(m.hand).toHaveLength(7);
      const floor = w < h ? m.track.top : h; // upright the turn steps and the buttons stand under it
      for (const c of m.hand) {
        expect(floor - c.top).toBeGreaterThanOrEqual(40);
        expect(floor - c.top).toBeLessThanOrEqual(70);
      }
      expect(Math.min(...openHand.hand.map((c) => c.top))).toBeLessThan(Math.min(...m.hand.map((c) => c.top)) - 60);
    });

    it('opens the hand on a tap without playing the card, and puts it away on a tap elsewhere', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      const posts: string[] = [];
      page.on('request', (r) => { if (r.url().includes('/intent')) posts.push(r.url()); });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=7`);
      const slot = page.locator('[data-hand-slot]');
      await expect.poll(() => slot.getAttribute('data-hand-state')).toBe('tucked');
      await slot.locator('.face').nth(1).click({ position: { x: 24, y: 24 } });
      await expect.poll(() => slot.getAttribute('data-hand-state')).toBe('open');
      expect(posts).toEqual([]);
      await page.locator('.quadrant.mirrored').click({ position: { x: 300, y: 70 } });
      await expect.poll(() => slot.getAttribute('data-hand-state')).toBe('tucked');
      await page.close();
    });

    it('opens the hand when it is drawn up, short or long, and a quick second tap plays nothing', async () => {
      for (const up of [40, 120]) {
        const page = await browser.newPage({ viewport: { width: w, height: h } });
        const posts: string[] = [];
        page.on('request', (r) => { if (r.url().includes('/intent')) posts.push(r.url()); });
        await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=7`);
        const slot = page.locator('[data-hand-slot]');
        await expect.poll(() => slot.getAttribute('data-hand-state')).toBe('tucked');
        await page.addStyleTag({ content: '[data-hot-panel] { display: none !important; }' });
        await page.waitForTimeout(300); // the first layout has settled
        const face = (await slot.locator('.face').nth(1).boundingBox())!;
        await page.mouse.move(face.x + 10, face.y + 20);
        await page.mouse.down();
        await page.mouse.move(face.x + 10, face.y + 20 - up, { steps: 5 });
        await page.mouse.up();
        await expect.poll(() => slot.getAttribute('data-hand-state')).toBe('open');
        await page.mouse.click(face.x + 10, face.y + 20);
        expect(posts).toEqual([]);
        await page.close();
      }
    });

    it('shows both players\' hand, library, graveyard and exile round the life total, and opens a pile from its number', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=7`);
      await page.addStyleTag({ content: '[data-hot-panel] { display: none !important; }' });
      await page.waitForTimeout(300); // the first layout has settled
      for (const [seat, want] of [[0, ['7', '24', '0', '1']], [1, ['4', '21', '0', '1']]] as const) {
        const plate = page.locator(`[data-seat-box="${seat}"]`);
        const count = (zone: string) => plate.locator(`[data-count="${zone}"]`);
        expect(await Promise.all(['hand', 'library', 'graveyard', 'exile'].map((z) => count(z).innerText()))).toEqual(want);
        const box = (await plate.boundingBox())!;
        for (const zone of ['hand', 'library', 'graveyard', 'exile']) {
          const b = (await count(zone).boundingBox())!;
          expect(b.x).toBeGreaterThanOrEqual(box.x);
          expect(b.x + b.width).toBeLessThanOrEqual(box.x + box.width);
        }
        await count('exile').evaluate((e) => e.addEventListener('click', () => ((window as { opened?: string }).opened = e.getAttribute('title')!)));
        const b = (await count('exile').boundingBox())!;
        await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
        expect(await page.evaluate(() => (window as { opened?: string }).opened)).toMatch(/exile/);
        await page.evaluate(() => delete (window as { opened?: string }).opened);
      }
      await page.close();
    });

    it('names the phase by the Pass button, whole: all five upright, the current one on its side', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=7&ask`);
      await page.waitForTimeout(300); // the first layout has settled
      const names = page.locator('[data-action-cluster] [data-turn-chip] :is(.name, .now)').filter({ visible: true });
      expect(await names.count()).toBe(w < h ? 5 : 1);
      for (const n of await names.all()) expect(await n.evaluate((e) => e.scrollWidth - e.clientWidth), await n.innerText()).toBeLessThanOrEqual(0);
      expect(await page.locator('[data-phase][data-here]').count()).toBe(1);
      const track = (await page.locator('[data-turn-chip]').boundingBox())!;
      const go = (await page.locator('[data-pass-action]').boundingBox())!;
      const life = (await page.locator('[data-seat-box="0"]').boundingBox())!;
      expect(go.y - (track.y + track.height)).toBeGreaterThanOrEqual(0);
      expect(go.y - (track.y + track.height)).toBeLessThan(12);
      const as = (b: { x: number; y: number; width: number; height: number }): Box => ({ left: b.x, right: b.x + b.width, top: b.y, bottom: b.y + b.height }) as Box;
      expect(meet(as(track), as(life))).toBe(false);
      await page.close();
    });

    it('opens a pile, by its number, to all its cards on the screen, and closes it again', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3`);
      const pile = page.locator('[data-zone-row="creatures"] .stacked, [data-zone-row="lands"] .stacked').last();
      await pile.locator('[data-stack-count]').first().click();
      await page.waitForTimeout(200);
      const m = await pile.evaluate((e) => {
        const box = (x: Element) => { const r = x.getBoundingClientRect(); return { left: r.left, right: r.right }; };
        return { open: e.getAttribute('aria-expanded'), ids: (e.getAttribute('data-obj-group') ?? '').split(','), counts: e.querySelectorAll('[data-stack-count]').length, pile: box(e), row: box(e.closest('[data-zone-row]')!), tiles: [...e.querySelectorAll('.card-tile')].map(box) };
      });
      expect(m.open).toBe('true');
      expect(m.tiles).toHaveLength(m.ids.length);
      expect(m.counts).toBe(0);
      expect(m.pile.right).toBeLessThanOrEqual(w);
      for (const t of m.tiles) expect(t.right).toBeLessThanOrEqual(w);
      await pile.locator('[data-stack-close]').click();
      expect(await pile.getAttribute('aria-expanded')).toBe('false');
      await page.close();
    });

    it('keeps Undo by the menu at every step, clear of the board, and a press reaches it with the stack open', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      const undo = page.locator('[data-cluster-undo]');
      for (const q of ['&ask', '&ask&sheet', '&respond', '&respond&counters', '&fight', '&fight=2']) {
        await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3${q}`);
        await page.evaluate(() => document.fonts.ready);
        await page.waitForTimeout(150); // the rows settle after the first drawing
        const b = (await undo.boundingBox())!;
        const cog = (await page.locator('[data-table-menu]').boundingBox())!;
        expect(Math.abs(b.y + b.height / 2 - (cog.y + cog.height / 2)), q).toBeLessThanOrEqual(1);
        expect(b.x + b.width, q).toBeLessThanOrEqual(cog.x);
        expect(await undo.evaluate((e, [x, y]) => e.contains(document.elementFromPoint(x, y)), [b.x + b.width / 2, b.y + b.height / 2]), `${q}: nothing covers it`).toBe(true);
        const u = { left: b.x, right: b.x + b.width, top: b.y, bottom: b.y + b.height };
        const others = await page.locator('[data-obj], [data-lives]').evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; }));
        for (const o of others) expect(meet(u, o), q).toBe(false);
      }
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&respond`);
      await page.locator('button[data-floating-stack]').click();
      await page.waitForSelector('[data-sheet]');
      const b = (await undo.boundingBox())!;
      await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
      await expect.poll(() => page.evaluate(() => (window as unknown as { __posted: string[] }).__posted.filter((u) => u.includes('/undo')).length)).toBe(1);
      expect(await page.locator('[data-sheet]').count(), 'the stack stays open').toBe(1);
      await page.close();
    }, 40_000);

    it("keeps the menu level with the opponent's life total, and clear of it", async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&counters`);
      const lives = (await page.locator('[data-lives] .life').first().boundingBox())!;
      const plate = (await page.locator('[data-lives]').boundingBox())!;
      const cog = (await page.locator('[data-table-menu]').boundingBox())!;
      expect(Math.abs(lives.y + lives.height / 2 - (cog.y + cog.height / 2))).toBeLessThanOrEqual(1.5);
      expect(plate.x + plate.width).toBeLessThanOrEqual(cog.x);
      await page.close();
    });

    it('keeps the combat buttons on the screen and off your life total and creatures', async () => {
      const m = await measure(w, h, 'hand=3&fight');
      expect(m.combat).toBeDefined();
      expect(meet(m.combat, m.ownSeat)).toBe(false);
      for (const t of m.tiles) expect(meet(m.combat, t)).toBe(false);
      for (const b of [...m.buttons, m.ownSeat]) {
        expect(b.left).toBeGreaterThanOrEqual(0);
        expect(b.right).toBeLessThanOrEqual(w);
        expect(b.top).toBeGreaterThanOrEqual(0);
        expect(b.bottom).toBeLessThanOrEqual(h);
      }
    });

    it('keeps power and toughness at the right edge and what the card does at the left', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3`);
      await page.waitForSelector('.quadrant .card-tile .kw-icons');
      const cards = await page.evaluate(() => [...document.querySelectorAll('.quadrant .card-tile:not(.tapped)')].flatMap((t) => {
        const at = (sel: string) => t.querySelector(sel)?.getBoundingClientRect();
        const [card, pt, marks] = [t.getBoundingClientRect(), at('.stats'), at('.marks')];
        return pt && marks ? [{ left: marks.left - card.left, right: card.right - pt.right, apart: pt.left - marks.right, low: card.bottom - pt.bottom }] : [];
      }));
      expect(cards.length).toBeGreaterThan(0);
      for (const c of cards) {
        for (const gap of [c.left, c.right, c.low]) expect(gap).toBeLessThan(5);
        expect(c.apart).toBeGreaterThan(0);
      }
      await page.close();
    });

    it('opens a question over the hand, whole and on the screen', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&ask`);
      await page.waitForTimeout(300);
      const dock = (await page.locator('.prompt-dock').boundingBox())!;
      expect(dock.y).toBeGreaterThanOrEqual(0);
      expect(dock.y + dock.height).toBeLessThanOrEqual(h);
      await page.close();
    });

    it('draws cards in play at a readable size, on the screen', async () => {
      const m = await measure(w, h, 'hand=3');
      for (const t of m.tiles) {
        expect(t.left).toBeGreaterThanOrEqual(0);
        expect(t.right).toBeLessThanOrEqual(w);
      }
      expect(Math.max(...m.tiles.map((t) => t.right - t.left))).toBeGreaterThanOrEqual(64);
    });

    it('keeps three kinds of counter on the screen and off the life total', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&counters&ask`);
      await page.locator('[data-dock-fold]').click(); // this fixture's question stands over the board
      await page.addStyleTag({ content: '[data-own-counters] { pointer-events: auto !important; }' }); // taps pass through it, so elementFromPoint would too
      const yours = page.locator('[data-own-counters]');
      expect(await yours.locator('.counter').count()).toBe(3);
      const life = (await page.locator('[data-seat-box="0"]').boundingBox())!;
      for (const el of await yours.locator('.counter').all()) {
        const b = (await el.boundingBox())!;
        expect(b.x).toBeGreaterThanOrEqual(0);
        expect(b.x + b.width).toBeLessThanOrEqual(w);
        expect(b.y + b.height).toBeLessThanOrEqual(life.y);
        expect(await el.evaluate((e, [x, y]) => e.contains(document.elementFromPoint(x, y)), [b.x + b.width / 2, b.y + b.height / 2]), 'nothing covers it').toBe(true);
      }
      await page.close();
    });

    it("shows a planeswalker's loyalty dark on light", async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&walker`);
      const light = await page.locator('.stats__loyalty').first().evaluate((e) => {
        const css = getComputedStyle(e);
        const sum = (c: string) => (c.match(/\d+/g) ?? []).slice(0, 3).reduce((n, v) => n + Number(v), 0);
        return [sum(css.backgroundColor), sum(css.color)];
      });
      expect(light[0] - light[1]).toBeGreaterThan(400);
      await page.close();
    });

    it('leaves Paused free to tap, on the screen, while something is on the stack', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&ask&paused`);
      await page.locator('[data-dock-fold]').click();
      const paused = page.locator('[data-play-mode="paused"]');
      const b = (await paused.boundingBox())!;
      expect(b.x).toBeGreaterThanOrEqual(0);
      // Upright the stack box takes up to 66% of the same line, 8px in from the right (FloatingStack).
      expect(b.x + b.width).toBeLessThanOrEqual(w < h ? w * 0.34 - 8 : w);
      const free = await paused.evaluate((el, r) => [0.1, 0.5, 0.9].every((f) => el.contains(document.elementFromPoint(r.x + r.width * f, r.y + r.height / 2))), b);
      expect(free, 'nothing covers it').toBe(true);
      const tiles = await page.locator('[data-obj]').evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); const row = e.closest('.region[data-over]')?.getBoundingClientRect(); return { left: row ? Math.max(r.left, row.left) : r.left, right: row ? Math.min(r.right, row.right) : r.right, top: r.top, bottom: r.bottom }; }).filter((t) => t.right > t.left));
      for (const t of tiles) expect(meet({ left: b.x, right: b.x + b.width, top: b.y, bottom: b.y + b.height }, t), 'no card under it').toBe(false);
      await page.close();
    });

    it('lets a tap on a blocker\'s badge through to the card', async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?hand=3&fight=2`);
      const badge = page.locator('.badge[data-action-icon="block"]').first();
      await badge.waitFor({ timeout: 5000 });
      // The fixture mounts no combat bar logic, so the list of actions opens over the board; a real table keeps it shut.
      await page.addStyleTag({ content: '[data-hot-panel] { display: none !important; }' });
      const hit = await badge.evaluate((el) => {
        const r = el.getBoundingClientRect();
        const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return { badge: el.contains(top), card: !!top?.closest('[data-obj]') };
      });
      expect(hit).toEqual({ badge: false, card: true });
      await page.close();
    });
  });
}
