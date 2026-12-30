import { describe, expect, it } from 'vitest';
import captured from '../fixtures/dirac-priority.json';
import type { Decision, Option, View } from '../protocol';
import { actionables } from './autopilot';
import { isPlainManualTap } from './manualmana';
import { PRESETS } from './playsettings';
import { SeatPanelState } from './seatpanel.svelte';

const option = (index: number, kind: string, label: string, obj?: number): Option => ({ index, player: 0, kind, label, obj });
const sacrifice = option(1, 'activate', 'Sacrifice Eldrazi Spawn: add {C}', 11);
const window: Decision = { ...(captured.pending as unknown as Decision), options: [option(0, 'pass', 'Pass'), sacrifice], payment_actions: [] };

const seen = (pool: Record<string, number>): View => {
  const v = structuredClone(captured.view) as unknown as View;
  v.decision = window;
  v.stack = [];
  for (const p of v.players) if (p.seat === 0) { p.pool = pool; p.hand = []; p.potential_actions = []; }
  return v;
};

describe('a sacrifice for mana', () => {
  it('stays on the card, and is no reason to stop an automatic pass', () => {
    expect(isPlainManualTap(sacrifice)).toBe(false);
    expect(actionables(seen({}), 0, window, true)).toEqual([]);
  });

  const passes = (pool: Record<string, number>, paysForAll: boolean) => {
    const p = new SeatPanelState('t1', 1, { seat: 0, name: 'p' } as never, null);
    p.setAutoManaAvailable(true);
    p.setNoManualMana(paysForAll);
    p.settings = { ...PRESETS.casual, autoPass: false };
    p.pending = window;
    return (p as unknown as { derivePass(v: View): { act: string } | null }).derivePass(seen(pool))?.act === 'pass';
  };

  it('leaves its mana floating: an empty window no longer passes by itself, since the mana would be lost', () => {
    expect(passes({}, true)).toBe(true);
    expect(passes({ C: 1 }, true)).toBe(false);
    expect(passes({ C: 1 }, false)).toBe(true); // an engine paid by hand keeps its own rule
  });
});
