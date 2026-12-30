import { describe, expect, it } from 'vitest';
import type { CardView, PlayerView, StackView, View } from '../protocol';
import { RecentPlays } from './plays.svelte';

const card = (id: number, name: string, over: Partial<CardView> = {}): CardView => ({
  id, name, types: 'Creature', printing: { name }, token: `#${id}`, tapped: false, power: 2, toughness: 2, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false, ...over,
});
const theirs = (id: number, name: string, over: Partial<CardView> = {}) => card(id, name, { controller: 1, owner: 1, ...over });
const player = (seat: number, over: Partial<PlayerView> = {}): PlayerView => ({
  seat, name: seat ? 'Bot' : 'You', life: 20, lost: false, library_size: 30, hand_size: 4, graveyard_size: 0, hand: seat ? null : [], battlefield: [], graveyard: [], exile: [], command: [], pool: {}, ...over,
}) as unknown as PlayerView;
const view = (me: Partial<PlayerView>, bot: Partial<PlayerView>, over: Partial<View> = {}): View =>
  ({ viewer: 0, turn: 4, step: 'main1', active: 1, stack: [], players: [player(0, me), player(1, bot)], decision: null, ...over }) as unknown as View;
const spell = (id: number, name: string, over: Partial<StackView> = {}): StackView =>
  ({ id, kind: 'spell', name, text: 'Words.', controller: 1, targets: [], card: theirs(id, name), optional: false, ...over });
const watch = (...views: View[]): RecentPlays => {
  const r = new RecentPlays(0);
  for (let i = 1; i < views.length; i++) r.see({ type: 'step', prev: views[i - 1], next: views[i], transitions: [] });
  return r;
};

describe('RecentPlays', () => {
  it('says what a spell aimed at and what it took', () => {
    const angel = card(5, 'Serra Angel');
    const before = view({ battlefield: [angel] }, {});
    const cast = view({ battlefield: [angel] }, { hand_size: 3 }, { stack: [spell(9, 'Rebuke', { targets: [{ is_player: false, player: 0, obj: 5 }] as StackView['targets'] })] });
    const after = view({ graveyard: [angel] }, { hand_size: 3, graveyard: [theirs(9, 'Rebuke')] });
    const r = watch(before, cast, after);
    expect(r.list).toHaveLength(1);
    expect(r.news).toMatchObject({ name: 'Rebuke', turn: 4, targets: ['Your Serra Angel'], changes: ['You Lose Serra Angel'] });
  });

  it('counts tokens, life, damage and new sizes, and does not mention the play itself', () => {
    const cast = view({ battlefield: [card(5, 'Bear')] }, { battlefield: [theirs(6, 'Hawk')] }, { stack: [spell(9, 'Lots')] });
    const after = view({ life: 17, battlefield: [card(5, 'Bear', { damage: 1 })] },
      { battlefield: [theirs(6, 'Hawk', { power: 4, toughness: 4 }), theirs(9, 'Lots'), theirs(21, 'Goblin Token'), theirs(22, 'Goblin Token')] });
    expect(watch(view({ battlefield: [card(5, 'Bear')] }, { battlefield: [theirs(6, 'Hawk')] }), cast, after).news?.changes)
      .toEqual(['You Lose 3 Life', 'Opponent Gets Goblin ×2', 'Bear Takes 1 Damage', 'Hawk Is 4/4']);
  });

  it('keeps several plays in a row, lands too', () => {
    const land = theirs(30, 'Plains', { types: 'Basic Land' });
    const r = watch(
      view({}, {}),
      view({}, { hand_size: 3, battlefield: [land] }),
      view({}, { hand_size: 2, battlefield: [land] }, { stack: [spell(9, 'One')] }),
      view({}, { hand_size: 2, battlefield: [land, theirs(9, 'One')] }),
      view({}, { hand_size: 1, battlefield: [land, theirs(9, 'One')] }, { stack: [spell(10, 'Two')] }),
    );
    expect(r.list.map((p) => p.name)).toEqual(['Plains', 'One', 'Two']);
  });

  it('a land played as an ability resolves is its own play', () => {
    const tutor = spell(9, 'Tutor', { kind: 'triggered', text: 'Search your library for a card, put it into your hand.' });
    const land = theirs(30, 'Archive', { types: 'Land' });
    const r = watch(view({}, { hand_size: 0 }), view({}, { hand_size: 0 }, { stack: [tutor] }), view({}, { hand_size: 0, battlefield: [land] }));
    expect(r.list.map((p) => [p.name, p.changes])).toEqual([['Tutor', []], ['Archive', []]]);
    const fetch = { ...tutor, text: 'Search your library for a basic land card, put it onto the battlefield.' };
    const f = watch(view({}, {}), view({}, {}, { stack: [fetch] }), view({}, { battlefield: [land] }));
    expect(f.list.map((p) => p.changes)).toEqual([['Opponent Gets Archive']]);
  });

  it('says where a card was played from when not the hand: a Swamp exiled by Unstable Amulet', () => {
    const swamp = theirs(30, 'Swamp', { types: 'Basic Land — Swamp' });
    const amulet = spell(9, 'Unstable Amulet', { kind: 'activated', text: 'Exile the top card of your library. You may play it until you exile another card with this artifact.' });
    const r = watch(view({}, {}), view({}, {}, { stack: [amulet] }), view({}, { exile: [swamp] }), view({}, { battlefield: [swamp] }));
    expect(r.list.map((p) => [p.kind, p.name, p.from, p.changes])).toEqual([['Ability', 'Unstable Amulet', null, ['Swamp Exiled']], ['Land', 'Swamp', 'exile', []]]);
    const cast = watch(view({}, { graveyard: [theirs(8, 'Bat')] }), view({}, {}, { stack: [spell(8, 'Bat')] }));
    expect(cast.news).toMatchObject({ name: 'Bat', from: 'graveyard' });
    const drew = watch(view({}, { hand_size: 4 }), view({}, { hand_size: 4, battlefield: [swamp] }));
    expect(drew.news).toMatchObject({ kind: 'Land', from: null });
  });

  it('a land already seen in exile is a play even as something else puts cards onto the battlefield, and no attack’s doing', () => {
    const swamp = theirs(30, 'Swamp', { types: 'Land' });
    const raise = spell(9, 'Raise', { text: 'Return target creature card from your graveyard to the battlefield.' });
    const r = watch(view({}, { exile: [swamp] }, { stack: [raise] }), view({}, { battlefield: [swamp] }));
    expect(r.list.map((p) => [p.name, p.from])).toEqual([['Swamp', 'exile']]);
    const hawk = theirs(6, 'Hawk', { attacking: true });
    const a = watch(view({}, { exile: [swamp] }, { step: 'begin-combat' }), view({}, { exile: [swamp], battlefield: [hawk] }, { step: 'declare-attackers' }), view({}, { battlefield: [{ ...hawk, attacking: false }, swamp] }, { step: 'main2' }));
    expect(a.list.map((p) => [p.kind, p.changes])).toEqual([['Attack', []], ['Land', []]]);
  });

  it('a counterspell and the spell it countered say so; two that went together claim nothing', () => {
    const bear = spell(8, 'Bear');
    const counter = (controller: number) => spell(9, 'Absorb', { controller, targets: [{ is_player: false, player: 0, obj: 8 }] as StackView['targets'] });
    const mine = watch(view({}, {}), view({}, {}, { stack: [bear] }), view({}, {}, { stack: [bear, counter(0)] }), view({ life: 23 }, {}));
    expect(mine.list.map((p) => [p.name, p.changes])).toEqual([['Bear', ['Countered']]]);
    const yours = { ...bear, controller: 0 };
    const it = watch(view({}, {}), view({}, {}, { stack: [yours] }), view({}, {}, { stack: [yours, counter(1)] }), view({}, {}));
    expect(it.list.map((p) => [p.name, p.changes])).toEqual([['Absorb', ['Your Bear Countered']]]);
    const two = watch(view({}, {}), view({}, {}, { stack: [bear, spell(9, 'Shock')] }), view({ life: 18 }, {}));
    expect(two.list.map((p) => p.changes)).toEqual([[], []]);
  });

  it('a token that dies goes nowhere, and sizes that wear off at the turn’s end are no news', () => {
    const token = card(5, 'Goblin Token', { is_token: true });
    const r = watch(view({ battlefield: [token] }, {}), view({ battlefield: [token] }, {}, { stack: [spell(9, 'Shock')] }), view({}, { hand_size: 5 }));
    expect(r.news?.changes).toEqual(['You Lose Goblin']);
    const at = (attacking: boolean, step: string, power: number) => view({}, { battlefield: [theirs(6, 'Hawk', { attacking, power })] }, { step });
    const a = watch(at(false, 'begin-combat', 4), at(true, 'declare-attackers', 4), at(false, 'cleanup', 2));
    expect(a.news?.changes).toEqual([]);
  });

  it('an attack takes the life lost to it', () => {
    const at = (attacking: boolean, step: string, life: number) => view({ life }, { battlefield: [theirs(6, 'Hawk', { attacking }), theirs(7, 'Hawk', { attacking })] }, { step });
    const r = watch(at(false, 'begin-combat', 20), at(true, 'declare-attackers', 20), at(true, 'combat-damage', 16), at(false, 'main2', 16));
    expect(r.list).toHaveLength(1);
    expect(r.news).toMatchObject({ kind: 'Attack', name: 'Hawk ×2', changes: ['You Lose 4 Life'] });
  });

  it('stops being news once put away or answered, and stays on the list', () => {
    const cast = view({}, {}, { stack: [spell(9, 'One')] });
    const r = watch(view({}, {}), cast, view({}, {}));
    expect(r.news).not.toBeNull();
    r.see({ type: 'step', prev: view({}, {}), next: view({}, {}, { stack: [spell(3, 'Mine', { controller: 0 })] }), transitions: [] });
    expect(r.news).toBeNull();
    expect(r.list).toHaveLength(1);
    r.see({ type: 'reset' });
    expect(r.list).toHaveLength(0);
  });
});
