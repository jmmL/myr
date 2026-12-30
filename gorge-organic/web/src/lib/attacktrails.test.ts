import { describe, expect, it } from 'vitest';
import type { CardView, Decision, View } from '../protocol';
import type { CardOptions } from './cardoptions';
import { attacks, embers, trail, type Box } from './attacktrails';

const card = (id: number, extra: Partial<CardView> = {}): CardView => ({ id, name: `c${id}`, types: 'Creature', tapped: false, power: id, toughness: 1, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false, printing: { name: `c${id}` }, token: '', ...extra });
const on = (extra: Partial<CardView> = {}): Partial<CardView> => ({ attacking: true, attacking_player: 0, ...extra });
const view = (mine: CardView[], theirs: CardView[], decision?: Partial<Decision>): View => ({ players: [{ seat: 0, battlefield: mine }, { seat: 1, battlefield: theirs }], stack: [], decision } as unknown as View);

describe('attacks', () => {
  it('groups attackers by the player or the permanent they attack, with the power that gets through', () => {
    const v = view([card(9, { types: 'Planeswalker' })], [card(1, on()), card(2, on()), card(3, on({ attacking_permanent: true, attacked_permanent: 9 })), card(4)]);
    expect(attacks(v)).toEqual([
      { to: { seat: 0 }, attackers: [{ obj: 1, blocked: false }, { obj: 2, blocked: false }], power: 3 },
      { to: { obj: 9 }, attackers: [{ obj: 3, blocked: false }], power: 3 },
    ]);
  });

  it('leaves a blocked attacker out of the power, also when its blocker is gone or only picked', () => {
    const v = view([card(7), card(8)], [card(1, on()), card(2, on({ blocked_by: [7], blocked: true })), card(3, on({ blocked: true })), card(4, on())], {
      kind: 'blockers', options: [{ index: 0, kind: 'block', label: '', obj: 8, attacker: 4, player: 0 }],
    });
    expect(attacks(v, { picked: [0] } as unknown as CardOptions)).toEqual([
      { to: { seat: 0 }, attackers: [{ obj: 1, blocked: false }, { obj: 2, blocked: true }, { obj: 3, blocked: true }, { obj: 4, blocked: true }], power: 1 },
    ]);
  });

  it('shows attackers as they are picked, and drops an attack on a permanent that has gone', () => {
    const picking = view([card(1), card(2)], [], { kind: 'attackers', options: [{ index: 0, kind: 'attacker', label: '', obj: 2, player: 1 }] });
    expect(attacks(picking, { picked: [0] } as unknown as CardOptions)).toEqual([{ to: { seat: 1 }, attackers: [{ obj: 2, blocked: false }], power: 2 }]);
    expect(attacks(view([], [card(3, on({ attacking_permanent: true, attacked_permanent: 9 }))]))).toEqual([]);
  });
});

describe('trail', () => {
  const at = (left: number, top: number): Box => ({ left, right: left + 60, top, bottom: top + 60 });
  const life: Box = { left: 0, right: 40, top: 600, bottom: 640 };
  const row = [at(0, 100), at(100, 100), at(200, 100)].map((box) => ({ box, blocked: false }));

  it('keeps every attacker on its own path as far as the middle of the board, then goes on as one', () => {
    const t = trail(row, life, 320);
    expect(t.limbs).toHaveLength(3);
    const join = t.trunk[0];
    expect(join[1]).toBe(320);
    t.limbs.forEach((l, i) => {
      expect(l.path[0]).toEqual([30 + i * 100, 130]);
      expect(l.path.at(-1)).toEqual(join);
    });
    // still well apart where they leave the cards
    const x = t.limbs.map((l) => l.path.find((p) => p[1] >= 160)![0]);
    expect(Math.min(x[1] - x[0], x[2] - x[1])).toBeGreaterThan(60);
    expect(t.trunk.at(-1)).toEqual([20, 600]);
  });

  it('works upwards, and never joins right beside the cards', () => {
    const own = [at(0, 400), at(100, 400)].map((box) => ({ box, blocked: false }));
    const t = trail(own, { left: 0, right: 40, top: 0, bottom: 30 }, 395);
    expect(t.trunk[0][1]).toBe(360);
    expect(t.end).toEqual([20, 30]);
  });

  it('takes a lone attacker straight to its target', () => {
    const t = trail(row.slice(0, 1), life, 320);
    expect(t.trunk).toEqual([]);
    expect(t.limbs[0].path.at(-1)).toEqual([20, 600]);
  });
});

it('embers drift along the whole trail and fade at both ends', () => {
  for (const time of [0, 1.7, 9000]) for (const e of embers(20, 3, time)) {
    expect(e.at).toBeGreaterThanOrEqual(0);
    expect(e.at).toBeLessThan(1);
    expect(Math.abs(e.beside)).toBeLessThan(0.7);
    expect(e.glow).toBeGreaterThanOrEqual(0);
  }
  const [a, b] = [embers(1, 3, 1)[0].at, embers(1, 3, 1.1)[0].at];
  expect((b - a + 1) % 1).toBeLessThan(0.05);
});
