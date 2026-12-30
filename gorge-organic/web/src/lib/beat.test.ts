import { describe, expect, it } from 'vitest';
import type { CardView, StackView, View } from '../protocol';
import { Beats } from './beat';
import type { Play } from './plays.svelte';
import { stackYieldKey } from './yields';

const none = new Set<string>();
const spell = (id: number, name: string, text = '', over: Partial<StackView> = {}): StackView => ({ id, kind: 'spell', name, text, controller: 1, targets: [], optional: false, ...over });
const creature = (id: number, over: Partial<CardView> = {}): CardView => ({ id, name: `C${id}`, types: 'Creature Bear', tapped: false, attacking: false, ...over }) as CardView;
const view = (over: { stack?: StackView[]; step?: string; active?: number; turn?: number; life?: number; mine?: CardView[]; theirs?: CardView[] } = {}): View =>
  ({ turn: over.turn ?? 4, step: over.step ?? 'main1', active: over.active ?? 1, stack: over.stack ?? [],
    players: [{ seat: 0, life: over.life ?? 20, battlefield: over.mine ?? [] }, { seat: 1, life: 20, battlefield: over.theirs ?? [] }] }) as unknown as View;
/** a cast card is on its way from the hand before it can be read */
const FLIGHT = 450;
const RULES = 'Destroy target creature with power 4 or greater.';

describe('the wait for an opponent’s play', () => {
  it('grows with its words, within limits', () => {
    const b = new Beats();
    const ms = (text: string) => b.next(view({ stack: [spell(9, 'X', text)] }), 0, 'normal', none).ms;
    expect(ms('')).toBe(FLIGHT + 1200);
    expect(ms(RULES)).toBe(FLIGHT + 1200 + 16 * RULES.length);
    expect(ms('a'.repeat(900))).toBe(FLIGHT + 4000);
    expect(b.next(view({ stack: [spell(9, 'X', '', { kind: 'triggered' })] }), 0, 'normal', none).ms).toBe(1200);
  });
  it('comes once for each time a play is on the stack, and is shorter for one read before', () => {
    const b = new Beats();
    const v = view({ stack: [spell(9, 'Rebuke', RULES)] });
    b.done(v, 0);
    expect(b.next(v, 0, 'normal', none)).toEqual({ ms: 0, plays: [], lands: [] });
    b.done(view(), 0); // it resolved
    const again = b.next(v, 0, 'normal', none);
    expect(again.ms).toBe(FLIGHT + 1200);
    expect(again.plays).toHaveLength(1);
  });
  it('adds up plays that came together, the next to resolve first', () => {
    const b = new Beats();
    const { ms, plays } = b.next(view({ stack: [spell(8, 'A'), spell(9, 'B')] }), 0, 'normal', none);
    expect(plays.map((p) => p.name)).toEqual(['B', 'A']);
    expect(ms).toBe(FLIGHT + 2400);
  });
  it('leaves out the player’s own spells, plays they always pass for, and everything when off', () => {
    const b = new Beats();
    expect(b.next(view({ stack: [spell(9, 'Mine', RULES, { controller: 0 })] }), 0, 'normal', none).ms).toBe(0);
    const theirs = spell(9, 'Yielded', 'x', { kind: 'triggered' });
    expect(b.next(view({ stack: [theirs] }), 0, 'normal', none).ms).toBeGreaterThan(0);
    expect(b.next(view({ stack: [theirs] }), 0, 'normal', new Set([stackYieldKey(theirs)])).ms).toBe(0);
    expect(b.next(view({ stack: [theirs] }), 0, 'off', none).ms).toBe(0);
  });
  it('scales with the setting', () => {
    const v = view({ stack: [spell(9, 'X')] });
    expect(new Beats().next(v, 0, 'quick', none).ms).toBe((FLIGHT + 1200) * 0.5);
    expect(new Beats().next(v, 0, 'slow', none).ms).toBe(Math.round((FLIGHT + 1200) * 1.75));
  });
});

describe('the wait for what is on the board', () => {
  it('an attack is shown once, for less time when a question who blocks can follow', () => {
    const b = new Beats();
    const theirs = [creature(5, { attacking: true })];
    const v = view({ step: 'declare-attackers', theirs });
    expect(b.next(v, 0, 'normal', none).ms).toBe(1200);
    expect(b.next(view({ step: 'declare-attackers', theirs, mine: [creature(6)] }), 0, 'normal', none).ms).toBe(500);
    b.done(v, 0);
    expect(b.next(v, 0, 'normal', none).ms).toBe(0);
    expect(b.next(view({ step: 'declare-attackers', theirs, turn: 6 }), 0, 'normal', none).ms).toBe(1200);
  });
  it('a loss of life or of a creature is shown, a quiet step is not', () => {
    const b = new Beats();
    b.done(view({ mine: [creature(6)] }), 0);
    expect(b.next(view({ mine: [creature(6)] }), 0, 'normal', none).ms).toBe(0);
    expect(b.next(view({ mine: [creature(6)], life: 17 }), 0, 'normal', none).ms).toBe(900);
    expect(b.next(view(), 0, 'normal', none).ms).toBe(900);
  });
  it('a land played is shown once, for longer when it did not come from the hand', () => {
    const land = (key: number, from: Play['from'] = null): Play => ({ key, turn: 4, name: 'Swamp', kind: 'Land', text: '', card: null, targets: [], from, obj: 30, changes: [] });
    const b = new Beats();
    expect(b.next(view(), 0, 'normal', none, [land(1)])).toMatchObject({ ms: 900, lands: [{ name: 'Swamp' }] });
    expect(b.next(view(), 0, 'normal', none, [land(1, 'exile')]).ms).toBe(1500);
    // The land and the spell cast after it reach the player together.
    expect(b.next(view({ stack: [spell(9, 'X')] }), 0, 'normal', none, [land(1, 'exile')])).toMatchObject({ ms: FLIGHT + 2700, lands: [{ key: 1 }], plays: [{ name: 'X' }] });
    b.done(view(), 0, [land(1, 'exile')]);
    expect(b.next(view(), 0, 'normal', none, [land(1, 'exile')]).ms).toBe(0);
    expect(b.next(view(), 0, 'normal', none, [land(1, 'exile'), land(2)]).ms).toBe(900);
    expect(b.next(view(), 0, 'off', none, [land(3)]).ms).toBe(0);
  });
});
