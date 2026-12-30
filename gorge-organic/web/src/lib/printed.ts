import type { CardView } from '../protocol';
import { oracle, type OracleCard } from './oracle';

/**
 * printedCard is what stands printed on a card. A card's words are the
 * catalog's, by name (`look`). A token brings its own (CardView.rules_text):
 * the catalog has no "Fish Token", and more than one Fish.
 */
export function printedCard(
  card: CardView,
  look: (name: string) => OracleCard | null | Promise<OracleCard | null> = oracle.text,
): OracleCard | null | Promise<OracleCard | null> {
  if (!card.is_token) return look(card.name);
  const [power, toughness] = (card.printed_pt ?? '').split('/');
  return { name: card.name, oracle_text: card.rules_text, ...(toughness === undefined ? {} : { power, toughness }) };
}
