import { describe, expect, it } from 'vitest';
import type { CardView, PlayerView } from '../protocol';
import { regionRows, slotUnits } from './boardregions';
import { defaultProfile } from './layoutprofile';
import { heldWidth, tuckedCards } from './tucked';

const perm = (id: number, over: Partial<CardView> = {}): CardView =>
  ({ id, name: 'Bear', types: 'Creature', printing: { name: 'Bear' }, token: '', tapped: false, power: 2, toughness: 2,
     damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false, ...over }) as CardView;
const seat = (n: number, battlefield: CardView[], exile: CardView[] = []): PlayerView => ({ seat: n, battlefield, exile }) as unknown as PlayerView;
const under = (t: ReturnType<typeof tuckedCards>, id: number) => t.under.get(id)?.map((x) => [x.card.id, x.how]);
const drawn = (p: PlayerView, tucked: ReturnType<typeof tuckedCards>) =>
  regionRows(p.battlefield, defaultProfile(), { stacking: true, tucked }).flat().flatMap((s) => s.groups.map((g) => g.cards.map((c) => c.id)));

describe('tuckedCards', () => {
  it('puts several attachments under one permanent, in id order, and gives them no slot', () => {
    const p = seat(0, [perm(1), perm(5, { types: 'Artifact Equipment', attached_to: 1 }), perm(3, { types: 'Enchantment Aura', attached_to: 1 })]);
    const t = tuckedCards([p]);
    expect(under(t, 1)).toEqual([[3, 'attached'], [5, 'attached']]);
    expect(drawn(p, t)).toEqual([[1]]);
  });

  it("puts my Aura under the other player's permanent, not in my row", () => {
    const mine = seat(0, [perm(2, { types: 'Enchantment Aura', attached_to: 9 })]);
    const theirs = seat(1, [perm(9, { controller: 1 })]);
    const t = tuckedCards([mine, theirs]);
    expect(under(t, 9)).toEqual([[2, 'attached']]);
    expect(drawn(mine, t)).toEqual([]);
    expect(drawn(theirs, t)).toEqual([[9]]);
  });

  it('keeps an enchanted creature out of a pile of its twins', () => {
    const p = seat(0, [perm(1), perm(2), perm(3)]);
    const t = tuckedCards([p, seat(1, [perm(8, { types: 'Enchantment Aura', attached_to: 2, controller: 1 })])]);
    expect(drawn(p, t)).toEqual([[1, 3], [2]]);
  });

  it("finds a held card in either player's exile, and drops one that has left exile or is hidden", () => {
    const prison = perm(4, { types: 'Enchantment', exiled_cards: [20, 21, 22] });
    const t = tuckedCards([seat(0, [prison], [perm(21)]), seat(1, [], [perm(20, { owner: 1 })])]);
    expect(under(t, 4)).toEqual([[20, 'exiled'], [21, 'exiled']]);
  });

  it('gathers a chain under its last host: an Aura on the creature and the card that Aura exiled', () => {
    const aura = perm(2, { types: 'Enchantment Aura', attached_to: 1, exiled_cards: [30] });
    const t = tuckedCards([seat(0, [perm(1), aura]), seat(1, [], [perm(30, { owner: 1 })])]);
    expect(under(t, 1)).toEqual([[2, 'attached'], [30, 'exiled']]);
    expect(t.under.get(1)?.[1].by?.id).toBe(2);
  });

  it('leaves a permanent in its own row when its host is gone or the links loop', () => {
    const p = seat(0, [perm(2, { types: 'Enchantment Aura', attached_to: 99 }), perm(6, { attached_to: 7 }), perm(7, { attached_to: 6 })]);
    const t = tuckedCards([p]);
    expect(t.placed.size).toBe(0);
    expect(drawn(p, t).flat().sort()).toEqual([2, 6, 7]);
  });

  it("keeps an Aura in its own row when its host's seat draws only creatures", () => {
    const mine = seat(0, [perm(2, { types: 'Enchantment Aura', attached_to: 9 }), perm(3, { types: 'Enchantment Aura', attached_to: 8 })]);
    const t = tuckedCards([mine, seat(1, [perm(9, { types: 'Land' }), perm(8)])], new Set([1]));
    expect(drawn(mine, t)).toEqual([[2]]);
    expect(under(t, 8)).toEqual([[3, 'attached']]);
  });

  it('gives a held card room in the row, and an attachment none', () => {
    const p = seat(0, [perm(1, { exiled_cards: [20] }), perm(2, { types: 'Enchantment Aura', attached_to: 1 })], [perm(20)]);
    const t = tuckedCards([p]);
    const slot = regionRows(p.battlefield, defaultProfile(), { stacking: true, tucked: t }).flat().find((s) => s.key === 'creatures')!;
    expect(slotUnits(slot, t)).toBeCloseTo(1.7);
    expect(heldWidth(undefined)).toBe(0);
  });
});
