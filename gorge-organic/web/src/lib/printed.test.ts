import { expect, it } from 'vitest';
import type { CardView } from '../protocol';
import { printedCard } from './printed';

const look = (name: string) => ({ name, oracle_text: `catalog: ${name}` });
const card = (over: Partial<CardView>) => ({ name: 'Fish Token', ...over }) as CardView;

it('a token brings its own words and never asks the catalog', () => {
  const asked: string[] = [];
  const fish = printedCard(card({ is_token: true, printed_pt: '3/3', rules_text: 'When this token dies, …' }), (n) => (asked.push(n), null));
  expect(fish).toEqual({ name: 'Fish Token', power: '3', toughness: '3', oracle_text: 'When this token dies, …' });
  expect(asked).toEqual([]);
});

it('any other card is the catalog\'s', () => {
  expect(printedCard(card({ name: 'Reef Worm' }), look)).toEqual({ name: 'Reef Worm', oracle_text: 'catalog: Reef Worm' });
});
