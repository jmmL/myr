import { describe, expect, it } from 'vitest';
import type { Option, PotentialAction } from '../protocol';
import { abilityCost, abilityRows, restingAbilities } from './abilityrows';

const option = (index: number, label: string, cost: string, kind = 'ability'): Option => ({ index, kind, label, obj: 1, player: 0, cost });

describe('abilityCost', () => {
  it('reads mana, the tap and a sacrifice', () => {
    expect(abilityCost('1 T Sac<1/CARDNAME>')).toEqual({ mana: '1', tap: true, loyalty: null, words: ['Sacrifice this'] });
    expect(abilityCost('3 G')).toMatchObject({ mana: '3 G', tap: false, words: [] });
  });
  it('words an argument that holds spaces', () => {
    expect(abilityCost('1 Sac<1/Creature.Other/another creature>').words).toEqual(['Sacrifice another creature']);
    expect(abilityCost('Sac<2/Mountain>').words).toEqual(['Sacrifice two mountains']);
  });
  it('reads a loyalty cost', () => {
    expect(abilityCost('AddCounter<1/LOYALTY>').loyalty).toBe('+1');
    expect(abilityCost('SubCounter<3/LOYALTY>').loyalty).toBe('−3');
  });
  it('names a cost it does not know instead of hiding it', () => {
    expect(abilityCost('Behold<1/Elf>').words).toEqual(['Another cost']);
    expect(abilityCost(undefined)).toMatchObject({ mana: '', words: [] });
  });
});

describe('abilityRows', () => {
  it('is null for a tile that offers something else', () => {
    expect(abilityRows({ list: [option(0, 'Attack', '', 'attack')] })).toBeNull();
    expect(abilityRows({ list: [option(0, 'Add G', '', 'activate')] })).toBeNull();
  });
  it('lists a sacrifice for mana, once for a pile of Spawns', () => {
    const rows = abilityRows({ list: [option(0, 'Sacrifice Eldrazi Spawn: add {C}', '', 'activate'), option(1, 'Sacrifice Eldrazi Spawn: add {C}', '', 'activate')] })!;
    expect(rows).toMatchObject([{ text: 'Add {C}', cost: { words: ['Sacrifice this'], tap: false }, option: { index: 0 } }]);
  });
  it('lists an exert for mana beside the plain tap', () => {
    const rows = abilityRows({ list: [option(0, 'Exert Arena of Glory: add {R}{R} (haste for a creature)', '', 'activate'), option(1, 'Tap Arena of Glory for mana', '', 'activate')] })!;
    expect(rows).toMatchObject([
      { text: 'Add {R}{R} (haste for a creature)', cost: { mana: 'R', tap: true, words: ['Exert this'] }, option: { index: 0 } },
      { text: 'Tap for mana', cost: { mana: '', tap: true, words: [] }, option: { index: 1 } },
    ]);
  });
  it('gives copies in a pile one row, and drops the card name', () => {
    const rows = abilityRows({ list: [option(0, 'Cathar Commando: Destroy target artifact.', '1'), option(1, 'Cathar Commando: Destroy target artifact.', '1')] })!;
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ text: 'Destroy target artifact.', option: { index: 0 } });
  });
  it('keeps an ability that needs mana first as a row with no option', () => {
    const later: PotentialAction = { kind: 'ability', obj: 1, label: 'Mount Doom: Deal 1 damage.' };
    expect(abilityRows({ list: [], later: [later] })![0]).toMatchObject({ option: null, later });
  });
});

describe('restingAbilities', () => {
  const ARCANIS = "{T}: Draw three cards.\n{2}{U}{U}: Return Arcanis to its owner's hand.";
  const name = 'Arcanis the Omnipotent';
  const draw = abilityRows({ list: [option(0, `${name}: Draw three cards.`, 'T')] })!;
  const back = abilityRows({ list: [option(0, `${name}: Return ${name} to its owner's hand.`, '2 U U')] })!;

  it('lists the printed ability that is not offered', () => {
    expect(restingAbilities(name, ARCANIS, draw)).toMatchObject([{ text: "Return Arcanis to its owner's hand.", option: null, cost: { mana: '2 U U', tap: false } }]);
    expect(restingAbilities(name, ARCANIS, back)).toMatchObject([{ text: 'Draw three cards.', cost: { tap: true } }]);
    expect(restingAbilities(name, ARCANIS, [...draw, ...back])).toEqual([]);
  });
  it('matches "this creature" and a reduced cost by the words', () => {
    const text = 'Flying\n{2}: This creature gets +1/+0 until end of turn.\n{X}: Destroy it.';
    const offered = abilityRows({ list: [option(0, 'Steel Hellkite: Steel Hellkite gets +1/+0 until end of turn.', '1')] })!;
    expect(restingAbilities('Steel Hellkite', text, offered)).toMatchObject([{ text: 'Destroy it.', cost: { mana: 'X' } }]);
  });
  it('says nothing when an offered ability is not the card\'s own', () => {
    const granted = abilityRows({ list: [option(0, `${name}: Gain 1 life.`, 'G')] })!;
    expect(restingAbilities(name, ARCANIS, granted)).toEqual([]);
    expect(restingAbilities(name, undefined, draw)).toEqual([]);
  });
  it('a keyword ability with no mana in its cost never stands in for another line', () => {
    const crew = abilityRows({ list: [option(0, 'Bespoke Battlewagon: Crew 4', 'tapXType<Any/Creature>')] })!;
    expect(restingAbilities('Bespoke Battlewagon', 'Pay {E}{E}{E}{E}: This Vehicle becomes an artifact creature.\nCrew 4', crew)).toEqual([]);
  });
  it('leaves out mana taps and abilities used from the hand or graveyard', () => {
    const text = '{T}: Add {G}.\n{T}: Draw a card.\n{1}{B}: Return this card from your graveyard to the battlefield tapped.\n{2}, Discard this card: Draw a card.\nWhen this creature dies, choose one: gain 1 life.';
    const offered = abilityRows({ list: [option(0, 'Elf: Draw a card.', 'T')] })!;
    expect(restingAbilities('Elf', text, offered)).toEqual([]);
  });
});
