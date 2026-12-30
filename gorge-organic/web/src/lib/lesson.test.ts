import { describe, expect, it } from 'vitest';
import type { LessonLines, LessonStep, View } from '../protocol';
import { type LessonPlace, percent, sayStep, stepBy, stillLost } from './lesson';

const view = (own: string[], bot: string[]) =>
  ({ turn: 19, players: [own, bot].map((names, seat) => ({ seat, battlefield: names.map((name) => ({ id: `${seat}${name}`, name })) })) }) as unknown as View;
const step = (seat: number, say: string[], own: string[], bot: string[]): LessonStep => ({ seat, say, win: 0.5, view: view(own, bot) });

describe('percent', () => {
  it('keeps certainty for a game that is over', () => {
    expect([percent(1), percent(0.001), percent(0.318), percent(1, true), percent(0, true)]).toEqual(['99%', '1%', '32%', '100%', '0%']);
  });
});

describe('sayStep', () => {
  it('begins with the turn', () => {
    expect(sayStep([step(0, [], [], [])], 0, 0)).toEqual({ play: 'Turn 19', more: [] });
  });
  it('adds what left the board unsaid, but no sacrifice twice and not the card that was played', () => {
    const steps = [
      step(0, [], ['Chthonian Nightmare', 'Reef Worm'], ['Witch Enchanter', 'Forest']),
      step(0, ['Chthonian Nightmare', 'X = 2', 'Sacrifice Reef Worm'], ['Fish Token'], ['Forest']),
    ];
    expect(sayStep(steps, 1, 0)).toEqual({ play: 'Chthonian Nightmare', more: ['X = 2', 'Sacrifice Reef Worm', 'Bot Loses Witch Enchanter'] });
  });
  it('lists attackers together and says when one dies', () => {
    const steps = [step(0, [], ['Fish Token', 'Kami'], []), step(0, ['Attack', 'Fish Token', 'Kami'], ['Kami'], [])];
    expect(sayStep(steps, 1, 0)).toEqual({ play: 'Attack', more: ['Fish, Kami', 'You Lose Fish'] });
  });
});

describe('stillLost', () => {
  const ends = (end: Partial<View>): LessonLines => ({ turn: 19, own_win: 0.22, best_win: 0.55, own: [], best: [step(0, [], [], []), { ...step(0, [], [], []), view: { ...view([], []), ...end } }] });
  it('speaks only when the better line ends lost', () => {
    expect(stillLost(ends({ over: true, winner: 1 }), 0)).toBe('Lost with these cards, but over many deals this line wins 55% and yours 22%.');
    expect([ends({ over: true, winner: 0 }), ends({ over: true, draw: true }), ends({ over: false }), { ...ends({}), best: [] }].map((l) => stillLost(l, 0))).toEqual([null, null, null, null]);
  });
});

describe('stepBy', () => {
  const s = step(0, [], [], []);
  const lesson: LessonLines = { turn: 19, own_win: 0.3, best_win: 0.9, own: [s, s], best: [s, s, s] };
  const all: LessonPlace[] = [{ line: 'own', at: 0 }, { line: 'own', at: 1 }, { line: 'best', at: 0 }, { line: 'best', at: 1 }, { line: 'best', at: 2 }];
  it('goes through what was played, then the better line, and stays at either end', () => {
    all.forEach((p, i) => {
      expect(stepBy(lesson, p, 1)).toEqual(all[Math.min(i + 1, all.length - 1)]);
      expect(stepBy(lesson, p, -1)).toEqual(all[Math.max(i - 1, 0)]);
    });
  });
});
