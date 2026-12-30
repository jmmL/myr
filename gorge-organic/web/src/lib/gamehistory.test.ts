import { describe, expect, it } from 'vitest';
import { ALL, botNames, choices, colours, matches, tally, type PlayedGame } from './gamehistory';

const game = (over: Partial<PlayedGame> = {}): PlayedGame => ({
  id: 'a', set: 'mh3', ended: '2026-12-26T19:00:00Z', by: 'person', result: 'lost', conceded: false, onPlay: true, turns: 9, mulligans: 0,
  deck: 'MH3_all_d37baca5b8ebb0_WU', botDeck: 'MH3_all_9ad3ca7b1f5fb0_URpW', bot: 'mh3-po', botName: 'K2', ...over,
});

describe('the game history', () => {
  it('counts wins with a range that suits few games, and leaves draws out of the rate', () => {
    const t = tally([...Array(5).fill(game({ result: 'won' })), ...Array(12).fill(game()), game({ result: 'draw' }), game({ conceded: true })]);
    expect(t).toMatchObject({ games: 19, won: 5, lost: 13, drawn: 1, conceded: 1 });
    expect(t.rate).toBeCloseTo(5 / 18);
    expect(t.least).toBeCloseTo(0.125, 2);
    expect(t.most).toBeCloseTo(0.509, 2);
    const one = tally([game()]);
    expect(one.least).toBe(0);
    expect(one.most).toBeGreaterThan(0.7);
    expect(tally([])).toMatchObject({ games: 0, rate: 0, least: 0, most: 1 });
  });
  it('reads colours from a deck name', () => {
    expect(colours('MH3_all_9ad3ca7b1f5fb0_URpW')).toBe('URw');
    expect(colours('FDN_top_00001_WB')).toBe('WB');
    expect(colours('my deck')).toBe('');
  });
  it('tells apart two networks under one name, and a bot with a time limit', () => {
    const a = game({ net: 'f8a592f76457' }), b = game({ net: 'b44552489923' }), slow = game({ net: a.net, limit: 5 });
    expect([a, slow].map(botNames([a, slow]))).toEqual(['K2', 'K2, 5 s limit']);
    expect([a, b].map(botNames([a, b]))).toEqual(['K2 f8a592', 'K2 b44552']);
    expect(botNames([a])(game({ botName: undefined }))).toBe('mh3-po');
  });
  it('narrows, and offers only what differs', () => {
    const a = game(), b = game({ set: 'fdn', onPlay: false, deck: 'FDN_top_00001_WB' }), bot = botNames([a, b]);
    expect([a, b].filter((g) => matches(g, ALL, bot))).toHaveLength(2);
    expect([a, b].filter((g) => matches(g, { ...ALL, first: 'draw' }, bot))).toEqual([b]);
    expect([a, b].filter((g) => matches(g, { ...ALL, deck: 'WU', set: 'mh3' }, bot))).toEqual([a]);
    expect(choices([a, b], (g) => g.set)).toEqual(['fdn', 'mh3']);
    expect(choices([a, b], bot)).toEqual([]);
  });
});
