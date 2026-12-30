import type { CardView } from '../protocol';
import type { ImageFacts } from './images';

/** imageFacts reads a card's token facts off the view; undefined for every ordinary card, whose name is enough. */
export function imageFacts(card: CardView): ImageFacts | undefined {
  return card.is_token
    ? { isToken: true, types: card.types, pt: `${card.power}/${card.toughness}`, printedPt: card.printed_pt }
    : undefined;
}
