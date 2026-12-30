import { describe, expect, it } from 'vitest';
import { counterMark, counterTitle } from './playercounters';

describe('counters on a permanent', () => {
  it('writes power and toughness counters the way a card does', () => {
    expect(counterMark('P1P1', 1)).toBe('+1/+1');
    expect(counterMark('P1P1', 3)).toBe('+1/+1 ×3');
    expect(counterMark('M1M1', 1)).toBe('−1/−1');
    expect(counterMark('P2P0', 1)).toBe('+2/+0');
  });
  it('writes the others as their word', () => {
    expect(counterMark('STUN', 1)).toBe('stun');
    expect(counterMark('CHARGE', 2)).toBe('charge ×2');
    expect(counterTitle('STUN', 1)).toBe('1 stun counter');
    expect(counterTitle('P1P1', 2)).toBe('2 +1/+1 counters');
  });
});
