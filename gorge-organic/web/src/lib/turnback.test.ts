import { describe, expect, it } from 'vitest';
import type { EventBody } from '../protocol';
import { turnStops, worstTurn } from './turnback';

const ev = (seq: number, kind: string, player: number, more: object = {}) => ({ line: '', event: { seq, kind, player, ...more } }) as EventBody;

describe('turnStops', () => {
  it('takes the seat\'s own turns, each from its first main phase', () => {
    const events = [
      ev(1, 'turn', 0, { amount: 1 }), ev(2, 'step', 0, { step: 'upkeep' }), ev(3, 'step', 0, { step: 'main1' }), ev(4, 'step', 0, { step: 'main2' }),
      ev(5, 'turn', 1, { amount: 2 }), ev(6, 'step', 1, { step: 'main1' }),
      ev(7, 'turn', 0, { amount: 3 }), ev(8, 'step', 0, { step: 'main1' }),
    ];
    expect(turnStops(events, 0)).toEqual([{ turn: 1, seq: 3 }, { turn: 3, seq: 8 }]);
    expect(turnStops(events, 1)).toEqual([{ turn: 2, seq: 6 }]);
  });
  it('opens a turn without a main phase at its beginning', () => {
    expect(turnStops([ev(1, 'turn', 0, { amount: 1 }), ev(2, 'turn', 1, { amount: 2 }), ev(3, 'step', 1, { step: 'main1' })], 0)).toEqual([{ turn: 1, seq: 1 }]);
  });
});

describe('worstTurn', () => {
  const stops = [1, 3, 5].map((turn) => ({ turn, seq: turn }));
  const chances = (...w: number[]) => w.map((win, i) => ({ turn: 2 * i + 1, win }));
  it('is the turn after which the chance fell most, the end of the game included', () => {
    expect(worstTurn(stops, chances(0.6, 0.3, 0.25), false)).toBe(1);
    expect(worstTurn(stops, chances(0.5, 0.55, 0.5), false)).toBe(5);
    expect(worstTurn(stops, chances(0.15, 0.1, 0.05), false)).toBeNull();
  });
  it('waits until every turn is counted', () => {
    expect(worstTurn(stops, chances(0.6, 0.3), false)).toBeNull();
  });
  it('leaves out a turn without a chance once no more are to come', () => {
    expect(worstTurn(stops, chances(0.35, 0.3), true)).toBe(3);
  });
});
