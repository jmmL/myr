import type { CardView, PlayerView } from '../protocol';

/**
 * tucked works out which cards lie UNDER a permanent rather than in a row of
 * their own: the Auras and Equipment attached to it, whoever controls them,
 * and the cards it holds in exile (Banishing Light). It reads the links the
 * view carries (attached_to, exiled_cards) and decides nothing about rules.
 *
 * Everything lies under the permanent at the bottom of its chain: an Aura on
 * an Equipment on a creature is under the creature, and so is the card that
 * Aura exiled. A card whose host is not on any battlefield keeps its own
 * place, so nothing on the table is ever left undrawn.
 */
export interface Tucked {
  card: CardView;
  how: 'attached' | 'exiled';
  /** the permanent that exiled it, which may itself be tucked */
  by?: CardView;
}

export interface TuckedCards {
  /** host id -> what lies under it: attachments in id order, then exiled cards */
  under: ReadonlyMap<number, Tucked[]>;
  /** the attachments drawn under a host, which take no slot of their own */
  placed: ReadonlySet<number>;
}

/**
 * heldWidth is the extra room, in card widths, a permanent takes for the cards
 * it holds in exile. An attachment shows its name above its host; an exiled
 * card is out of play and gone from the table, so it lies to the left with
 * most of its picture showing. A second and later one shows an edge.
 */
export function heldWidth(tucked: readonly Tucked[] | undefined): number {
  const n = tucked?.filter((t) => t.how === 'exiled').length ?? 0;
  return n === 0 ? 0 : 0.7 + 0.2 * (n - 1);
}

/**
 * creaturesOnly names the seats drawn as a side strip, which shows no lands or
 * other permanents: a card under one of those would not be drawn at all, so
 * it keeps its own place.
 */
export function tuckedCards(players: readonly PlayerView[], creaturesOnly?: ReadonlySet<number>): TuckedCards {
  const undrawn = new Set<number>();
  const onBoard = new Map<number, CardView>();
  const exile = new Map<number, CardView>();
  for (const p of players) {
    for (const c of p.battlefield ?? []) {
      onBoard.set(c.id, c);
      if (creaturesOnly?.has(p.seat) && !c.types.split(' ').includes('Creature')) undrawn.add(c.id);
    }
    for (const c of p.exile ?? []) exile.set(c.id, c);
  }
  /** the permanent the chain of attachments ends at; null for a loop */
  const rootOf = (c: CardView): CardView | null => {
    const seen = new Set<number>();
    let at = c;
    for (;;) {
      if (seen.has(at.id)) return null;
      seen.add(at.id);
      const host = at.attached_to ? onBoard.get(at.attached_to) : undefined;
      if (!host) return at;
      at = host;
    }
  };
  const under = new Map<number, Tucked[]>();
  const placed = new Set<number>();
  const add = (host: number, t: Tucked) => {
    const list = under.get(host);
    if (list) list.push(t);
    else under.set(host, [t]);
  };
  const cards = [...onBoard.values()].sort((a, b) => a.id - b.id);
  for (const c of cards) {
    const root = rootOf(c);
    if (!root || root.id === c.id || undrawn.has(root.id)) continue;
    placed.add(c.id);
    add(root.id, { card: c, how: 'attached' });
  }
  for (const c of cards) {
    for (const id of c.exiled_cards ?? []) {
      const x = exile.get(id);
      if (x) add((rootOf(c) ?? c).id, { card: x, how: 'exiled', by: c });
    }
  }
  return { under, placed };
}
