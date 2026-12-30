import type { CardView } from '../protocol';
import type { CardStackGroup } from './board';

/**
 * landspread decides which lands lie side by side and which stand as a pile.
 * Lands are spread out while their row has the room; when it has not, whole
 * groups of alike lands become piles, one after another, until the rest fit.
 *
 * The answer must hold still. It follows from the room and from how many lands
 * there are, never from which are tapped or from measuring what was drawn, so
 * tapping moves nothing and the row cannot flicker between two answers. A pile
 * stays one (`before`) until there is more room, so one more land does not
 * collapse one colour and open another, and a land that fetches another does not
 * open a pile for as long as the search takes.
 */

const BASICS = ['Plains', 'Island', 'Swamp', 'Mountain', 'Forest'];
const OTHER_BASIC = BASICS.length;
const SPECIAL = BASICS.length + 1;

/** landCluster is a land's place in the row: the basics in colour order (WUBRG), a basic without a colour, then every other land. */
export function landCluster(c: CardView): number {
  const words = c.types.split(' ');
  if (!words.includes('Basic')) return SPECIAL;
  const i = BASICS.findIndex((b) => words.includes(b));
  return i < 0 ? OTHER_BASIC : i;
}

export interface SpreadRoom {
  /** the width the lands may take */
  room: number;
  /** the width of one land lying on its own */
  single: (c: CardView) => number;
  /** the most a pile can take, part of it tapped */
  pile: (g: CardStackGroup) => number;
  /** between two neighbours */
  gap: number;
  /** added to it between two clusters */
  clusterGap: number;
}

export interface Spread {
  groups: CardStackGroup[];
  /** the keys of the groups standing as piles */
  piles: ReadonlySet<string>;
  /** whether there is room to set the clusters apart */
  apart: boolean;
  /** what the answer was given for: the room, and how many lands there were */
  room: number;
  count: number;
}

/**
 * spreadLands takes the lands as piles, in the order they are drawn, and
 * spreads out those that fit, making the largest group a pile first. `entry`
 * orders the lands of one name, so a new one joins at the end. `before` is the
 * last answer: its piles stay. With more room than it had they open again, the
 * smallest first; with fewer lands, only if there is still room for one more.
 * Given its own answer it gives the same one.
 */
export function spreadLands(groups: readonly CardStackGroup[], r: SpreadRoom, entry: (c: CardView) => number, before: Spread | null = null): Spread {
  const bySize = groups.filter((g) => g.cards.length > 1).sort((a, b) => b.cards.length - a.cards.length);
  const count = groups.reduce((n, g) => n + g.cards.length, 0);
  const clusters = new Set(groups.map((g) => landCluster(g.cards[0]))).size;
  const fits = (piles: ReadonlySet<string>, spare = 0) => {
    let width = Math.max(0, clusters - 1) * r.clusterGap - r.gap;
    for (const g of groups) {
      if (piles.has(g.key)) width += r.pile(g) + r.gap;
      else for (const c of g.cards) width += r.single(c) + r.gap;
    }
    return width + spare <= r.room;
  };
  const piles = new Set<string>();
  for (const g of bySize) if (before?.piles.has(g.key)) piles.add(g.key);
  for (const g of bySize) {
    if (fits(piles)) break;
    piles.add(g.key);
  }
  if (before && (r.room > before.room || count < before.count)) {
    const spare = r.room > before.room || count === 0 ? 0 : r.single(groups[0].cards[0]) + r.gap + r.clusterGap;
    for (const g of [...bySize].reverse()) if (piles.delete(g.key) && !fits(piles, spare)) piles.add(g.key);
  }
  const out = groups.flatMap((g) => (g.cards.length === 1 || piles.has(g.key) ? [g] : g.cards.map((c) => ({ key: '#' + c.id, render: 'r' + c.id, cards: [c] }))));
  // Neighbours of one name lie in the order they came, whichever of them differ (another picture, an Aura).
  const first = (g: CardStackGroup) => Math.min(...g.cards.map(entry));
  for (let from = 0, to = 0; from < out.length; from = to) {
    while (to < out.length && out[to].cards[0].name === out[from].cards[0].name) to++;
    out.splice(from, to - from, ...out.slice(from, to).sort((a, b) => first(a) - first(b)));
  }
  return { groups: out, piles, apart: fits(piles), room: r.room, count };
}
