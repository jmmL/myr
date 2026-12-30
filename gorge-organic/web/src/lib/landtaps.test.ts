import { afterEach, describe, expect, it, vi } from 'vitest';
import captured from '../fixtures/dirac-priority.json';
import type { Decision, Option, View } from '../protocol';
import { landTaps } from './landtaps.svelte';
import { manualManaHidden, tapsByObj } from './manualmana';
import { PRESETS } from './playsettings';
import { orderedOptions } from './prompts/order';
import { SeatPanelState } from './seatpanel.svelte';

const option = (index: number, kind: string, label: string, obj?: number): Option => ({ index, player: 0, kind, label, obj });
const priority = (options: Option[]): Decision => ({ seq: 9, player: 0, kind: 'priority', prompt: '', min: 1, max: 1, options });

const swamp = option(2, 'activate', 'Tap Swamp for mana', 11);
const cove = [option(3, 'activate', 'Tap Tranquil Cove (W) for mana', 12), option(4, 'activate', 'Tap Tranquil Cove (U) for mana', 12)];
const window = priority([option(0, 'pass', 'Pass'), option(1, 'ability', 'Bear: Pump', 13), swamp, ...cove]);

afterEach(() => landTaps.clear());

describe('lands tapped by a click', () => {
  it('reads the taps and nothing else', () => {
    expect([...tapsByObj(window).keys()]).toEqual([11, 12]);
    expect(tapsByObj(null).size).toBe(0);
  });

  it('taps the first land of a pile that can be tapped', () => {
    const post = vi.fn();
    landTaps.install(window, post);
    expect(landTaps.click([10, 11])).toBe(true);
    expect(post).toHaveBeenCalledWith(2);
    expect(landTaps.click([13])).toBe(false);
  });

  it('asks which mana when the land makes several kinds', () => {
    const post = vi.fn();
    landTaps.install(window, post);
    expect(landTaps.click([12])).toBe(true);
    expect(post).not.toHaveBeenCalled();
    expect(landTaps.choosing).toBe(12);
  });

  it('outlines the sources only while a cast is paid for', () => {
    landTaps.install(window, () => {});
    expect(landTaps.usable([11])).toBe(false);
    landTaps.install({ ...priority([option(0, 'mana', 'Add B', 11)]), kind: 'choose', mana_payment: { autofill: [11] } } as unknown as Decision, () => {});
    expect(landTaps.usable([11])).toBe(true);
    expect(landTaps.usable([12])).toBe(false);
  });

  it('outlines the lands that pay an asked cost, and keeps them off the rows', () => {
    const ask: Decision = { ...priority([option(0, 'trigger_cost_pay', 'Pay {R}'), option(1, 'trigger_cost_decline', "Don't pay"), swamp]), kind: 'choose' };
    landTaps.install(ask, () => {});
    expect(landTaps.usable([11])).toBe(true);
    expect(orderedOptions(ask, { filter: '' })?.map((o) => o.index)).toEqual([0, 1]);
  });

  it('leaves the taps off the lists, whatever else the window offers', () => {
    expect(manualManaHidden(window, null, 0, true)).toBe(false); // the ability might need them
    expect(manualManaHidden(window, null, 0, 'always')).toBe(true);
  });
});

describe('mana floated by hand', () => {
  const empty = { ...(captured.pending as unknown as Decision), options: [option(0, 'pass', 'Pass')], payment_actions: [] };
  const seen = (pool: Record<string, number>): View => {
    const v = structuredClone(captured.view) as unknown as View;
    v.decision = empty;
    v.stack = [];
    for (const p of v.players) if (p.seat === 0) { p.pool = pool; p.hand = []; p.potential_actions = []; }
    return v;
  };
  const passes = (pool: Record<string, number>, byClick: boolean) => {
    const p = new SeatPanelState('t1', 1, { seat: 0, name: 'p' } as never, null);
    p.setAutoManaAvailable(true);
    p.setNoManualMana(byClick);
    p.settings = { ...PRESETS.casual, autoPass: false };
    p.pending = empty;
    return (p as unknown as { derivePass(v: View): { act: string } | null }).derivePass(seen(pool))?.act === 'pass';
  };

  it('stops an empty window from passing by itself, since the mana would be lost', () => {
    expect(passes({}, true)).toBe(true);
    expect(passes({ B: 1 }, true)).toBe(false);
    expect(passes({ B: 1 }, false)).toBe(true); // an engine paid by hand keeps its own rule
  });
});
