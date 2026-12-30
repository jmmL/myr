import type { CardView, Decision, View } from '../protocol';
import { cardFromPick } from './arrange';
import { findCardAnywhere } from './board';

/**
 * cardpicks.ts recognises the other questions whose options are cards you read
 * before you choose: a look at the top of a library, a reveal, a card out of a
 * graveyard, whether targeted or not. Scry, discard and search have layouts of
 * their own. What stands on the battlefield or the stack is chosen there.
 */

/** the option kinds that offer a card itself; any other kind offers something to do with one */
const CARD_KINDS = new Set([
  'dig', 'dig_bottom', 'digmultiple', 'hidden_pick', 'manifest_dread', 'reveal', 'revealcost', 'hand_move', 'hideaway_pick',
  'opening_exile', 'imprint', 'card', 'evidence', 'exile', 'exilecost', 'top', 'bottom', 'permanent',
]);

/** the option's label without the words round the card's name; null where it names none */
function nameIn(label: string): string | null {
  const name = /^Reveal (.+)$/.exec(label)?.[1] ?? /^Put (.+) on bottom$/.exec(label)?.[1] ?? label;
  return name === '' || name === 'a card' ? null : name;
}

/** cardPicks is the card each option offers, in the options' order, or null when the question is not of this kind. */
export function cardPicks(d: Decision, view: View): CardView[] | null {
  if (!['choose', 'modes', 'target'].includes(d.kind) || d.divide_total) return null;
  const options = d.options.filter((o) => o.kind !== 'concede');
  const objs = new Set(options.map((o) => o.obj));
  // One card offered several times is a question about where it goes.
  if (options.length === 0 || objs.size < options.length) return null;
  const inPlay = new Set([...view.players.flatMap((p) => p.battlefield.map((c) => c.id)), ...view.stack.flatMap((s) => [s.id, s.card?.id])]);
  const cards: CardView[] = [];
  for (const o of options) {
    if (!o.obj || !CARD_KINDS.has(o.kind) || inPlay.has(o.obj)) return null;
    const seen = findCardAnywhere(view, o.obj);
    // A target the view does not show is no card to draw from its label.
    const name = seen ? seen.name : o.kind === 'permanent' ? null : nameIn(o.label);
    if (!name) return null;
    cards.push(seen ?? cardFromPick(d, o, name));
  }
  return cards;
}
