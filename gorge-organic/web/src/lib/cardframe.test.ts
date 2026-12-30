import { describe, expect, it } from 'vitest';
import { cardColours, cardFrame, normaliseManaCost } from './cardframe';

describe('cardframe', () => {
  it('parses both Forge space-separated and Scryfall braced mana costs', () => {
    expect(normaliseManaCost('{1}{U}{B}')).toBe('1 U B');
    expect(cardColours('1 U B', 'Creature', 'Dreadwing Scavenger')).toEqual(['U', 'B']);
    expect(cardColours('{2}{W}{U}{B}', 'Legendary Creature', 'Arna Kennerüd, Skycaptain')).toEqual(['W', 'U', 'B']);
    expect(cardColours('2 C', 'Creature', 'Glaring Fleshraker')).toEqual([]);
  });

  it('infers basic land colours and hybrid colours', () => {
    expect(cardColours('', 'Basic Land — Island', 'Island')).toEqual(['U']);
    expect(cardColours('W/U', 'Creature', 'Hybrid Test')).toEqual(['W', 'U']);
  });

  it('gives a devoid card the plain colourless border, whatever its cost', () => {
    const f = cardFrame('2 R G', 'Creature — Eldrazi Drone', 'Writhing Chrysalis', true);
    expect(f.colours).toEqual(['R', 'G']);
    expect(f.isMulti).toBe(false);
    const plain = cardFrame('3', 'Artifact Creature', 'Steel Golem');
    expect(f.vectorStyle).toBe(plain.vectorStyle);
    expect(f.tileBorder).toBe(plain.tileBorder);
  });

  it('runs a multicoloured border from left to right', () => {
    expect(cardFrame('1 U B', 'Creature', 'Dreadwing Scavenger').tileBorder).toMatch(/^linear-gradient\(90deg, /);
  });
});
