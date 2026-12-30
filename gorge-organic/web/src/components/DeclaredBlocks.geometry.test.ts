import { type Browser, type Page } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import type { CardView, PlayerView, SeatInfo, View } from '../protocol';
import { browserURL, sharedBrowser } from '../test/browser';

/**
 * Declared blocks on the REAL route (Arrows.geometry's fixture page: the
 * production Table and nothing else). The board is a game of 24 Dec 2026 whose
 * same-coloured block arrows crossed and were read the wrong way round, plus a
 * second Eldrazi Spawn on the other attacker: identical blockers of different
 * attackers must not hide in one pile.
 */
let browser: Browser;
beforeAll(async () => { browser = await sharedBrowser(); });

const card = (id: number, name: string, controller: number, extra: Partial<CardView> = {}): CardView => ({
  id, name, types: 'Creature', tapped: false, power: 1, toughness: 1, damage: 0, attacking: false, controller, owner: controller,
  summon_sick: false, printing: { name }, token: `#${id}`, ...extra,
});
const attacks = (blocked_by: number[]): Partial<CardView> => ({ attacking: true, attacking_player: 1, tapped: true, blocked_by });
const player = (seat: number, battlefield: CardView[]): PlayerView => ({
  seat, name: `Player ${seat + 1}`, life: 20, lost: false, spells_cast_this_turn: 0, life_gained_this_turn: 0, life_lost_this_turn: 0,
  tokens_created_this_turn: 0, library_size: 20, hand_size: 0, graveyard_size: 0, hand: [], battlefield, graveyard: [], exile: [], pool: {},
  completed_dungeons: 0, command: [], commanders: [], commander_casts: [],
});
const players = [
  player(0, [card(1, 'Basking Broodscale', 0, attacks([80, 95, 85])), card(38, "Titans' Vanguard", 0, attacks([51, 48, 96]))]),
  player(1, [card(48, 'Evolution Witness', 1), card(51, 'Fetid Gargantua', 1), card(80, 'Wurmcoil Larva', 1), card(85, 'Phyrexian Wurm Token', 1), card(95, 'Eldrazi Spawn Token', 1), card(96, 'Eldrazi Spawn Token', 1)]),
];
const seats: SeatInfo[] = players.map((p) => ({ name: p.name, deck: 'fixture', colour: p.seat === 0 ? '#e5484d' : '#22c55e' }));
const view: View = {
  viewer: 255, visibility: 'omniscient', turn: 16, round: 8, step: 'declare-blockers', phase: 'combat',
  active: 0, priority: 0, over: false, draw: false, winner: null, stack: [], pending: [], players,
};

const frame = (t: string, body: unknown, extra: Record<string, unknown> = {}) => `event: ${t}\ndata: ${JSON.stringify({ v: 1, t, seq: 0, ...extra, body })}\n\n`;

async function open(viewport: { width: number; height: number }): Promise<Page> {
    const page = await browser.newPage({ viewport });
    let attempts = 0;
    await page.route('**/api/stream', (route) => route.fulfill({
      status: 200, contentType: 'text/event-stream',
      // the first connection only sets the retry, so the route is listening when the snapshot comes (see Arrows.geometry.test.ts)
      body: ++attempts === 1 ? 'retry: 200\n\n'
        : frame('hello', { session: 'blocks-fixture', tables: [] }) + frame('snapshot', { view, turn_starts: [], head: 0, seats }, { table: 'arrows-fixture', match: 1 }) + 'retry: 60000\n\n',
    }));
    for (const ep of ['**/api/subscribe', '**/api/unsubscribe']) await page.route(ep, (route) => route.fulfill({ status: 200, contentType: 'application/json', body: '{}' }));
    await page.goto(`${browserURL}src/components/Arrows.geometry.html`);
    await page.waitForFunction(() => document.querySelectorAll('.arrows line.line--block').length > 0, undefined, { timeout: 60_000 });
    return page;
}

/** ends pairs every block arrow with the centres of the two cards it must join, in arrowsFor's order. */
const ends = (page: Page, pairs: [number, number][]) => page.evaluate((want) => {
  const base = document.querySelector('.arrows')!.getBoundingClientRect();
  const at = (id: number) => { const r = document.querySelector(`[data-obj="${id}"]`)!.getBoundingClientRect(); return [r.left + r.width / 2 - base.left, r.top + r.height / 2 - base.top]; };
  const lines = [...document.querySelectorAll('.arrows line.line--block')];
  return want.map(([blocker, attacker], i) => {
    const l = ['x1', 'y1', 'x2', 'y2'].map((a) => Number(lines[i]?.getAttribute(a)));
    return Math.max(...[...at(blocker), ...at(attacker)].map((v, k) => Math.abs(v - l[k])));
  });
}, pairs);

describe('declared blocks on the table', () => {
  for (const viewport of [{ width: 1440, height: 860 }, { width: 402, height: 778 }]) {
    it(`draws each arrow between its own two cards once the cards have settled (${viewport.width} wide)`, async () => {
      const page = await open(viewport);
      await page.waitForTimeout(600); // past the cards' 140 ms size transitions
      const off = await ends(page, [[80, 1], [95, 1], [85, 1], [51, 38], [48, 38], [96, 38]]);
      await page.close();
      expect(Math.max(...off)).toBeLessThanOrEqual(1);
    });
  }

  it('letters every blocker with its attacker, in the colour of its arrow, one arrow per blocker', async () => {
    const page = await open({ width: 1440, height: 860 });
    const got = await page.evaluate(() => {
      const stroke = (e: Element) => getComputedStyle(e).stroke;
      const lines = [...document.querySelectorAll('.arrows line.line--block')];
      return {
        arrows: lines.length,
        tags: Object.fromEntries([...document.querySelectorAll('[data-obj]')].flatMap((e) => {
          const tag = e.querySelector('[data-combat-tag]');
          return tag ? [[e.getAttribute('data-obj'), tag.getAttribute('data-combat-tag')]] : [];
        })),
        badge: getComputedStyle(document.querySelector('[data-obj="48"] .combat-tag') ?? document.body).backgroundColor,
        colours: [...new Set(lines.map(stroke))],
      };
    });
    await page.close();
    expect(got.arrows).toBe(6);
    expect(got.tags).toEqual({ 1: 'A', 80: 'A', 85: 'A', 95: 'A', 38: 'B', 48: 'B', 51: 'B', 96: 'B' });
    expect(got.colours).toHaveLength(2);
    expect(got.colours).toContain(got.badge);
  });
});
