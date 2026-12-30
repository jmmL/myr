import { describe, expect, it } from 'vitest';
import { rarityOf } from './rarity';

describe('rarityOf', () => {
  it('knows cards of both sets, a basic land as common', () => {
    expect(rarityOf({ name: 'Llanowar Elves' })).toBe('C');
    expect(rarityOf({ name: 'Forest' })).toBe('C');
    expect(rarityOf({ name: 'Aether Revolt' })).toBe('R');
  });

  it('reads a back face by the name printed on the card', () => {
    expect(rarityOf({ name: 'Some Back Face', card_name: 'Llanowar Elves' })).toBe('C');
  });

  it('marks no token and no card outside our sets', () => {
    expect(rarityOf({ name: 'Llanowar Elves', is_token: true })).toBeNull();
    expect(rarityOf({ name: 'Black Lotus' })).toBeNull();
  });
});
