import { beforeEach, describe, expect, it } from 'vitest';
import type { CardView, DamageDivision, Decision, View } from '../../protocol';
import { optionsByObj } from '../cardoptions';
import { forgetAttackers } from './combat';
import { damageStatus, damageWords, giveLethal, giveRest, isDamageDivision, isLegal, marks, splitAt, step, suggest, tints, type Shares } from './damage';
import { renderedOrder } from './order';
import { rendererFor } from './renderer';

// An attacker keeps its letter until combat ends, and each test is a new combat.
beforeEach(forgetAttackers);

/** creature is one recipient on a set-up board: power, toughness and what is lethal to it now. */
interface Creature { name?: string; p: number; t: number; lethal?: number; marked?: number; keywords?: string[] }

/** every way to put `n` points on `k` creatures. */
function ways(n: number, k: number): number[][] {
  if (k === 1) return [[n]];
  return Array.from({ length: n + 1 }, (_, i) => ways(n - i, k - 1).map((r) => [i, ...r])).flat();
}

/** board is the ask the engine poses for this combat: every legal split, the tramples first. */
function board(total: number, creatures: Creature[], over: Partial<DamageDivision> = {}): { d: Decision & { damage_division: DamageDivision }; view: View } {
  const recipients = creatures.map((c, i) => ({ obj: 10 + i, lethal: c.lethal ?? c.t - (c.marked ?? 0) }));
  const spill = over.trample
    ? ways(total, creatures.length + 1).map((s) => s.slice(0, -1)).filter((s) => s.reduce((a, b) => a + b, 0) < total && s.every((n, i) => n >= recipients[i].lethal))
    : [];
  const splits = [...spill, ...ways(total, creatures.length)];
  const div: DamageDivision = { total, recipients, splits, defender_player: 1, ...over };
  const d = {
    seq: 1, player: 0, kind: 'choose', prompt: 'Choose', min: 1, max: 1, source: 1, damage_division: div,
    options: splits.map((_, index) => ({ index, kind: 'division', label: '', obj: 1, player: 0 })),
  } as unknown as Decision & { damage_division: DamageDivision };
  const card = (id: number, c: Creature) => ({ id, name: c.name ?? `C${id}`, power: c.p, toughness: c.t, damage: c.marked ?? 0, types: 'Creature', keywords: c.keywords }) as unknown as CardView;
  const player = (seat: number, name: string, battlefield: CardView[]) => ({ seat, name, battlefield, graveyard: [], exile: [], hand: [], command: [] });
  const attacker = { ...card(1, { name: 'Wurm', p: total, t: 6 }), attacking: true };
  const view = { viewer: 0, stack: [], players: [player(0, 'Ann', [attacker]), player(1, 'Bot', creatures.map((c, i) => card(10 + i, c)))] } as unknown as View;
  return { d, view };
}

const bear = { p: 2, t: 2 };

describe('the damage prompt is chosen by the wire field', () => {
  const { d } = board(4, [bear, bear, bear]);
  it('renders as counters, with no numbered rows and no menu on the attacker', () => {
    expect(rendererFor(d)).toBe('damage');
    expect(renderedOrder(d, { filter: '' })).toBeNull();
    expect(optionsByObj(d).size).toBe(0);
  });
  it('leaves a division without the field, or with one that does not match its options, to the list', () => {
    expect(isDamageDivision({ ...d, damage_division: undefined } as Decision)).toBe(false);
    expect(isDamageDivision({ ...d, options: d.options.slice(1) })).toBe(false);
  });
});

describe('the opening split', () => {
  const opens = (total: number, cs: Creature[], over: Partial<DamageDivision> = {}): Shares => {
    const { d, view } = board(total, cs, over);
    const s = suggest(d, view);
    expect(splitAt(d.damage_division, s)).toBeGreaterThanOrEqual(0);
    return s;
  };
  it('kills everything when it can', () => expect(opens(6, [bear, { p: 1, t: 1 }, { p: 3, t: 3 }])).toEqual([2, 1, 3]));
  it('kills the bigger creature rather than the first', () => expect(opens(4, [bear, { p: 1, t: 1 }, { p: 4, t: 4 }])).toEqual([0, 0, 4]));
  it('prefers two kills worth the same as one', () => expect(opens(4, [{ p: 4, t: 4 }, bear, bear])).toEqual([0, 2, 2]));
  it('gives each blocker exactly lethal and tramples the rest over', () => expect(opens(9, [bear, bear, { p: 1, t: 3 }], { trample: true })).toEqual([2, 2, 3]));
  it('tramples nothing over when the blockers soak it all', () => expect(opens(4, [bear, bear, bear], { trample: true }).reduce((a, b) => a + b, 0)).toBe(4));
  it('spends one a creature with deathtouch', () => {
    const dt = [5, 6, 7].map((t) => ({ p: t, t, lethal: 1 }));
    expect(opens(5, dt, { trample: true })).toEqual([1, 1, 1]);
    expect(opens(2, dt)).toEqual([0, 1, 1]);
  });
  it('counts damage already marked', () => expect(opens(3, [{ p: 5, t: 5, marked: 3 }, { p: 1, t: 1 }, bear])).toEqual([2, 1, 0]));
  it('does not spend damage on an indestructible creature while another can die', () =>
    expect(opens(4, [{ p: 4, t: 4, keywords: ['Indestructible'] }, bear, bear])).toEqual([0, 2, 2]));
  it('puts what is left on a survivor', () => expect(opens(4, [{ p: 3, t: 3 }, { p: 1, t: 5 }])).toEqual([3, 1]));
});

describe('moving damage', () => {
  const { d: { damage_division: div } } = board(6, [bear, bear, { p: 3, t: 3 }]);
  it('steps only with damage to move', () => {
    expect(step(div, [2, 2, 2], 0, 1)).toEqual([2, 2, 2]);
    expect(step(div, [2, 2, 2], 0, -1)).toEqual([1, 2, 2]);
    expect(step(div, [0, 2, 2], 0, -1)).toEqual([0, 2, 2]);
    expect(step(div, [1, 2, 2], 2, 1)).toEqual([1, 2, 3]);
  });
  it('gives lethal from what is left, then overkill, then partial damage, then another kill', () => {
    expect(giveLethal(div, [0, 0, 0], 2)).toEqual([0, 0, 3]);
    expect(giveLethal(div, [5, 1, 0], 2)).toEqual([2, 1, 3]);
    expect(giveLethal(div, [2, 1, 3], 1)).toEqual([2, 2, 2]);
    expect(giveLethal(div, [3, 0, 3], 1)).toEqual([2, 2, 2]);
    expect(giveLethal(div, [2, 2, 2], 2)).toEqual([2, 1, 3]);
  });
  it('gives the rest to one creature', () => expect(giveRest(div, [2, 0, 1], 0)).toEqual([5, 0, 1]));
});

describe('only a legal split can be sent', () => {
  it('needs all the damage assigned without trample', () => {
    const { d, view } = board(4, [bear, bear, bear]);
    expect(splitAt(d.damage_division, [2, 1, 0])).toBe(-1);
    expect(damageStatus(d.damage_division, [2, 1, 0], view)).toBe('1 left to assign');
    expect(d.damage_division.splits[splitAt(d.damage_division, [2, 1, 1])]).toEqual([2, 1, 1]);
  });
  it('tramples over only past lethal to every blocker', () => {
    const { d, view } = board(7, [bear, bear, bear], { trample: true });
    expect(splitAt(d.damage_division, [2, 2, 1])).toBe(-1);
    expect(damageStatus(d.damage_division, [2, 2, 1], view)).toMatch(/^2 left to assign, or give every blocker lethal/);
    expect(splitAt(d.damage_division, [2, 2, 2])).toBeGreaterThanOrEqual(0);
    expect(damageStatus(d.damage_division, [2, 2, 2], view)).toBe('1 tramples over to Bot');
    expect(splitAt(d.damage_division, [7, 0, 0])).toBeGreaterThanOrEqual(0);
  });
  it('names a planeswalker, and says when it is gone', () => {
    const { d, view } = board(5, [bear, bear], { trample: true, defender_obj: 99 });
    expect(damageStatus(d.damage_division, [2, 2], view)).toBe('1 left over (what it attacked is gone)');
    view.players[1].battlefield.push({ id: 99, name: 'Ajani' } as CardView);
    expect(damageStatus(d.damage_division, [2, 2], view)).toBe('1 tramples over to Ajani');
    d.damage_division.defender_gone = true;
    expect(damageStatus(d.damage_division, [2, 2], view)).toBe('1 left over (what it attacked is gone)');
  });
});

describe('words', () => {
  it('numbers creatures that share a name', () => {
    const { d, view } = board(4, [{ ...bear, name: 'Bear' }, { ...bear, name: 'Elf' }, { ...bear, name: 'Bear' }]);
    expect(marks(d.damage_division, view)).toEqual(['#1', null, '#2']);
    expect(tints(d.damage_division, view)).toEqual([null, null, null]);
  });
  it('uses the letters and colours the declared blocks have on the board', () => {
    const { d, view } = board(4, [{ ...bear, name: 'Bear' }, { ...bear, name: 'Bear' }]);
    const [wurm] = view.players[0].battlefield;
    wurm.blocked_by = [10, 11];
    view.players[0].battlefield.unshift({ ...wurm, id: 0, name: 'Elf', blocked_by: [] });
    expect(marks(d.damage_division, view)).toEqual(['#1', '#2']);
    expect(tints(d.damage_division, view)).toEqual(['var(--block-1)', 'var(--block-1)']);
    expect(damageWords(d, view).title).toBe("Assign B's 4 damage");
  });
  it('letters the attackers a creature blocks', () => {
    const { d, view } = board(4, [{ ...bear, name: 'Bear' }, { ...bear, name: 'Bear' }]);
    view.players[0].battlefield[0].attacking = false;
    for (const c of view.players[1].battlefield) Object.assign(c, { attacking: true, blocked_by: [1] });
    expect(marks(d.damage_division, view)).toEqual(['A', 'B']);
    expect(tints(d.damage_division, view)).toEqual(['var(--block-0)', 'var(--block-1)']);
    expect(damageWords(d, view).title).toBe('Assign 4 damage');
  });
  it('says who fights whom, and which damage step', () => {
    const { d, view } = board(4, [bear, bear, bear], { trample: true, first_strike: true });
    expect(damageWords(d, view)).toEqual({ title: 'Assign 4 first-strike damage', plain: 'Wurm is blocked by 3 creatures. Extra damage tramples over.' });
    view.players[0].battlefield[0].attacking = false;
    expect(damageWords(d, view).plain).toContain('Wurm blocks 3 attackers.');
  });
  it('words and opens a sole blocker with lethal there and the rest over', () => {
    const { d, view } = board(4, [bear], { trample: true });
    expect(damageWords(d, view).plain).toBe('Wurm is blocked by one creature. Extra damage tramples over.');
    expect(suggest(d, view)).toEqual([2]);
  });
});

describe('an open division, with too many splits to list', () => {
  /** open is the ask with only the engine's own split offered. */
  function open(total: number, creatures: Creature[], auto: number[], over: Partial<DamageDivision> = {}) {
    const { d, view } = board(1, creatures.map((c) => ({ ...c })));
    Object.assign(d.damage_division, { total, splits: [auto], open: true, ...over });
    d.options = d.options.slice(0, 1);
    return { d, view, div: d.damage_division };
  }
  const ogre = { p: 5, t: 5 };
  it('is still shown as counters', () => expect(rendererFor(open(8, [bear, bear, bear, ogre], [2, 2, 2, 2]).d)).toBe('damage'));
  it('takes any split of the whole damage and nothing else', () => {
    const { div } = open(8, [bear, bear, bear, ogre], [2, 2, 2, 2]);
    expect(isLegal(div, [3, 0, 0, 5])).toBe(true);
    expect(isLegal(div, [2, 2, 2, 1])).toBe(false);
    expect(isLegal(div, [2, 2, 2, 3])).toBe(false);
  });
  it('tramples over only past lethal to every blocker', () => {
    const { div, view } = open(20, [bear, bear, bear, ogre], [2, 2, 2, 5], { trample: true });
    expect(isLegal(div, [2, 2, 2, 5])).toBe(true);
    expect(isLegal(div, [1, 2, 2, 5])).toBe(false);
    expect(damageStatus(div, [2, 2, 2, 5], view)).toBe('9 tramples over to Bot');
  });
  it('opens on the split that kills the most', () => {
    const a = open(8, [bear, bear, bear, ogre], [2, 2, 2, 2]);
    const kills = suggest(a.d, a.view).filter((n, i) => n >= a.div.recipients[i].lethal).length;
    expect(suggest(a.d, a.view)[3]).toBeGreaterThanOrEqual(5);
    expect(kills).toBe(2);
    const b = open(20, [bear, bear, bear, ogre], [2, 2, 2, 5], { trample: true });
    expect(suggest(b.d, b.view)).toEqual([2, 2, 2, 5]);
    expect(isLegal(a.div, suggest(a.d, a.view))).toBe(true);
  });
});
