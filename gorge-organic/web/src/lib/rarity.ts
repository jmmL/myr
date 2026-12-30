/**
 * How rare a card is in the sets we deal, for the mark at the right end of its
 * type line, where a printed card has its set symbol. The mark is our own
 * shape: Wizards' set symbols are trademarks, which its Fan Content Policy
 * does not let us use.
 */
import type { CardView } from '../protocol';
import { BY_RARITY } from './rarity-table';

export type Rarity = keyof typeof BY_RARITY;

export const RARITY_NAMES: Record<Rarity, string> = { C: 'Common', U: 'Uncommon', R: 'Rare', M: 'Mythic' };

const table = new Map<string, Rarity>(
  (Object.keys(BY_RARITY) as Rarity[]).flatMap((r) => BY_RARITY[r].split('|').map((n) => [n, r] as const)),
);

/** rarityOf is null for a token and for a card none of our sets holds. */
export function rarityOf(card: Pick<CardView, 'name' | 'card_name' | 'is_token'>): Rarity | null {
  if (card.is_token) return null;
  // A back face or half is listed under the card's printed name.
  return table.get(card.card_name || card.name) ?? null;
}
