import { beforeEach, describe, expect, it } from 'vitest';
import type { CardView, Decision, View } from '../../protocol';
import { stackIdentical } from '../board';
import { attackClick, blockedAttackers, blockTints, combatSplits, combatTags, declaredCombatTags, forgetAttackers } from './combat';

const card = (id: number, name: string, extra: Partial<CardView> = {}): CardView => ({ id, name, types: 'Creature', tapped: false, power: 1, toughness: 1, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false, printing: { name }, token: `#${id}`, ...extra });
const attacker = (id: number, name: string, blocked_by: number[] = []) => card(id, name, { attacking: true, attacking_player: 1, blocked_by });
const table = (mine: CardView[], theirs: CardView[]) => ({ viewer: 0, players: [{ seat: 0, battlefield: mine }, { seat: 1, battlefield: theirs }], stack: [] }) as unknown as View;
const letters = (v: View) => Object.fromEntries([...declaredCombatTags(v)].map(([id, t]) => [id, t.letter]));

describe('declared blocks', () => {
  beforeEach(forgetAttackers);

  // The board of a real game (24 Dec 2026, turn 16) whose crossing arrows were
  // read as Wurmcoil Larva, not Evolution Witness, blocking Titans' Vanguard.
  const real = table(
    [attacker(1, 'Basking Broodscale', [80, 95, 85]), attacker(38, "Titans' Vanguard", [51, 48]), card(39, "Titans' Vanguard")],
    [card(48, 'Evolution Witness'), card(51, 'Fetid Gargantua'), card(80, 'Wurmcoil Larva'), card(85, 'Phyrexian Wurm Token'), card(95, 'Eldrazi Spawn Token')],
  );

  it('letters each attacker and its own blockers', () => {
    expect(letters(real)).toEqual({ 1: 'A', 80: 'A', 95: 'A', 85: 'A', 38: 'B', 51: 'B', 48: 'B' });
    const tags = declaredCombatTags(real);
    expect(tags.get(38)).toMatchObject({ role: 'attacker', declared: true });
    expect(tags.get(48)).toMatchObject({ role: 'blocker', tint: blockTints(real).get(38) });
    expect(tags.get(80)?.tint).not.toBe(tags.get(48)?.tint);
  });

  it('says nothing about a lone attacker, an unblocked one or a blocker that left', () => {
    expect(letters(table([attacker(1, 'Bear', [5])], [card(5, 'Elf')]))).toEqual({});
    expect(letters(table([attacker(1, 'Bear'), attacker(2, 'Ox', [0, 5])], [card(5, 'Elf')]))).toEqual({ 2: 'B', 5: 'B' });
  });

  it('gives a blocker of two attackers both letters', () => {
    expect(letters(table([attacker(1, 'Bear', [5]), attacker(2, 'Ox', [5])], [card(5, 'Wall')]))).toEqual({ 1: 'A', 2: 'B', 5: 'AB' });
  });

  it('keeps the letters the blocks were picked with', () => {
    const v = table([attacker(1, 'Bear', [5]), attacker(2, 'Ox', [6])], [card(5, 'Elf'), card(6, 'Elf')]);
    v.viewer = 1;
    const d = { kind: 'blockers', options: [{ index: 0, kind: 'block', obj: 5, attacker: 1 }, { index: 1, kind: 'block', obj: 6, attacker: 2 }] } as unknown as Decision;
    const picked = combatTags(d, v, [0, 1], { attacker: null, blocker: null });
    for (const [id, tag] of declaredCombatTags(v)) expect(picked.get(id)).toMatchObject({ letter: tag.letter, tint: tag.tint });
  });

  it('keeps letters and colours when an attacker leaves, until no creature attacks', () => {
    const elves = [card(5, 'Elf'), card(6, 'Ape'), card(7, 'Cat')];
    const [a, b, c] = [attacker(1, 'Bear', [5]), attacker(2, 'Ox', [6]), attacker(3, 'Boar', [7])];
    const before = declaredCombatTags(table([a, b, c], elves));
    const noA = table([b, c], elves);
    expect(letters(noA)).toEqual({ 2: 'B', 6: 'B', 3: 'C', 7: 'C' });
    for (const [id, tag] of declaredCombatTags(noA)) expect(tag).toEqual(before.get(id));
    expect([blockTints(noA).get(2), blockTints(noA).get(3)]).toEqual([1, 2]);
    expect(letters(table([c], elves))).toEqual({ 3: 'C', 7: 'C' });
    expect(letters(table([], elves))).toEqual({});
    expect(letters(table([b, c], elves))).toEqual({ 2: 'A', 6: 'A', 3: 'B', 7: 'B' });
  });

  it('takes a picked blocker out of its pile, so the next copy can be clicked', () => {
    const spawn = [card(5, 'Eldrazi Spawn Token'), card(6, 'Eldrazi Spawn Token'), card(7, 'Eldrazi Spawn Token')];
    const v = table([attacker(1, 'Bear')], spawn);
    v.decision = { kind: 'blockers', options: [{ index: 0, kind: 'block', obj: 5, attacker: 1 }] } as unknown as Decision;
    const piles = (picked: number[]) => stackIdentical(spawn, { blocking: blockedAttackers(v, picked) }).map((g) => g.cards.map((c) => c.id));
    expect(piles([])).toEqual([[5, 6, 7]]);
    expect(piles([0])).toEqual([[5], [6, 7]]);
  });

  it('splits a pile of identical blockers by the attacker each blocks', () => {
    const spawn = [card(5, 'Eldrazi Spawn Token'), card(6, 'Eldrazi Spawn Token'), card(7, 'Eldrazi Spawn Token')];
    const v = table([attacker(1, 'Bear', [5, 7]), attacker(2, 'Ox', [6])], spawn);
    const piles = stackIdentical(spawn, { blocking: blockedAttackers(v) }).map((g) => g.cards.map((c) => c.id));
    expect(piles).toEqual([[5, 7], [6]]);
  });
});

describe('identical creatures while combat is declared', () => {
  const lead = (cards: CardView[], v: View, d: Decision, picked: number[], not: number[] = []) =>
    stackIdentical(cards, { blocking: combatSplits({ ...v, decision: d }, picked) }).map((g) => g.cards[0].id).filter((id) => !not.includes(id));

  it('stands identical attackers apart, so either can be blocked', () => {
    const theirs = [1, 2].map((id) => card(id, 'Goblin', { attacking: true, attacking_player: 0 }));
    const v = table([card(5, 'Wall')], theirs);
    const d = { kind: 'blockers', options: theirs.map((a, index) => ({ index, kind: 'block', obj: 5, attacker: a.id })) } as unknown as Decision;
    expect(lead(theirs, v, d, [])).toEqual([1, 2]);
  });

  it('lets each identical creature be clicked to attack', () => {
    const mine = [5, 6].map((id) => card(id, 'Soldier Token'));
    const v = table(mine, []);
    const d = { kind: 'attackers', options: mine.map((c, index) => ({ index, kind: 'attacker', obj: c.id, player: 1 })) } as unknown as Decision;
    expect(lead(mine, v, d, [])).toEqual([5]);
    expect(lead(mine, v, d, [0], [5])).toEqual([6]);
    expect(attackClick(d, [0], 6)).toBe(1);
  });
});
