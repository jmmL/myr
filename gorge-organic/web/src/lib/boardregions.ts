import type { CardView } from '../protocol';
import { groupBattlefield, stackIdentical, type CardStackGroup } from './board';
import { SECONDARY_ROW_SCALE, TAPPED_TILE } from './cardsizing';
import { landCluster } from './landspread';
import { heldWidth, type TuckedCards } from './tucked';
import { REGION_KEYS, type Anchor, type LayoutProfile, type RegionKey, type RegionOrder } from './layoutprofile';

/**
 * boardregions projects one seat's battlefield onto the layout profile's
 * board template: each region (creatures, lands, other
 * permanents) sits on a row with a width weight, an anchor to fill from and
 * an order. It decides nothing about the rules — which region a permanent
 * belongs to is groupBattlefield's type-word reading, and what stacks is
 * stackIdentical's strict key, with the shipped lands exception (a pile of
 * lands ignores tapped and summoning sickness).
 *
 * ORDER. Every order breaks ties by ENTRY order, so equal keys never
 * reshuffle; entry order is the wire's battlefield list order (the engine
 * appends a permanent on entry — the plan's ruling, the wire carries no
 * timestamp), with the object id as the final tie-break. Only entry order
 * never moves existing cards: a name or power order can slot a newcomer
 * between two old ones, which the drawer says.
 *
 * Lands in name order stand in clusters first: basics by colour, then the rest
 * (lib/landspread, which also says which of these piles are spread out).
 *
 * An empty region is still returned, so a row keeps its weights and a
 * region that fills from the centre does not jump when a neighbour empties.
 */

export interface RegionSlot {
  key: RegionKey;
  weight: number;
  anchor: Anchor;
  order: RegionOrder;
  groups: CardStackGroup[];
  /** this region's card size against the seat's, when the form factor decides it (phoneRows) */
  scale?: number;
  /** drawn as slim tiles of a fixed size (slimRows) */
  slim?: boolean;
}

export type BoardRow = RegionSlot[];

export interface RegionOptions {
  /** stack identical permanents (the profile's cards.stacking) */
  stacking: boolean;
  /** a focus side strip draws only the creatures, on one row */
  creaturesOnly?: boolean;
  /** the table's tucked cards: attachments drawn under a host, on either side, take no slot */
  tucked?: TuckedCards;
  /** declared blockers and what each blocks (StackOptions.blocking) */
  blocking?: ReadonlyMap<number, readonly number[]>;
}

function singles(cards: CardView[]): CardStackGroup[] {
  return cards.map((c) => ({ key: '#' + c.id, render: 'r' + c.id, cards: [c] }));
}

/** orderGroups sorts groups by the region's order, ties by entry (then id). */
export function orderGroups(groups: CardStackGroup[], order: RegionOrder, entry: ReadonlyMap<number, number>): CardStackGroup[] {
  const first = (g: CardStackGroup) => Math.min(...g.cards.map((c) => entry.get(c.id) ?? Number.MAX_SAFE_INTEGER));
  const lead = (g: CardStackGroup) => g.cards[0];
  const byEntry = (a: CardStackGroup, b: CardStackGroup) => first(a) - first(b) || lead(a).id - lead(b).id;
  const sorted = [...groups];
  if (order === 'name') {
    sorted.sort((a, b) => (lead(a).name < lead(b).name ? -1 : lead(a).name > lead(b).name ? 1 : 0) || byEntry(a, b));
  } else if (order === 'power') {
    sorted.sort((a, b) => lead(b).power - lead(a).power || byEntry(a, b));
  } else {
    sorted.sort(byEntry);
  }
  return sorted;
}

/** regionRows lays a battlefield out as the template's rows, nearest-the-centre row first. */
export function regionRows(battlefield: CardView[], profile: LayoutProfile, opts: RegionOptions): BoardRow[] {
  const entry = new Map<number, number>();
  battlefield.forEach((c, i) => entry.set(c.id, i));
  const grouped = groupBattlefield(battlefield, opts.tucked?.placed);
  const hosts = opts.tucked?.under;
  const groupsFor = (k: RegionKey): CardStackGroup[] => {
    const cards = grouped[k];
    const groups = !opts.stacking
      ? singles(cards)
      : k === 'lands'
        ? stackIdentical(cards, { ignoreTapped: true, ignoreSummonSick: true, hosts })
        : stackIdentical(cards, { hosts, blocking: opts.blocking });
    const order = profile.regions[k].order;
    const sorted = orderGroups(groups, order, entry);
    return k === 'lands' && order === 'name' ? sorted.sort((a, b) => landCluster(a.cards[0]) - landCluster(b.cards[0])) : sorted;
  };
  if (opts.creaturesOnly) {
    const r = profile.regions.creatures;
    return [[{ key: 'creatures', weight: 1, anchor: r.anchor, order: r.order, groups: groupsFor('creatures') }]];
  }
  const rows: BoardRow[] = [];
  for (const k of REGION_KEYS) {
    const r = profile.regions[k];
    while (rows.length <= r.row) rows.push([]);
    rows[r.row].push({ key: k, weight: r.weight, anchor: r.anchor, order: r.order, groups: groupsFor(k) });
  }
  // Within a row, regions keep the template's fixed key order (creatures,
  // lands, others) so the drawer's table and the board agree.
  return rows.filter((row) => row.length > 0);
}

/** the room the tapped copies of a part-tapped pile take beside the untapped ones, in card widths, their gap (cardsizing GAP) apart */
export const TURNED_BESIDE = TAPPED_TILE;

export function partTapped(cards: readonly CardView[]): boolean {
  return cards.some((c) => c.tapped) && !cards.every((c) => c.tapped);
}

/** slotUnits is a region's width in card widths: a tapped face is 88/63 wide, a part-tapped pile stands as two, and a card held in exile sticks out beside its permanent. */
export function slotUnits(slot: RegionSlot, tucked?: TuckedCards): number {
  return slot.groups.reduce((n, g) => n + (g.cards.every((c) => c.tapped) ? TAPPED_TILE : 1) + (partTapped(g.cards) ? TURNED_BESIDE : 0) + heldWidth(tucked?.under.get(g.cards[0].id)), 0);
}

/**
 * shortRows is a phone on its side. Height is scarce, so the other permanents
 * stand at the side of the creatures, at their size, and the lands keep a slim
 * row of their own.
 */
export function shortRows(rows: BoardRow[]): BoardRow[] {
  const others = rows.flat().find((s) => s.key === 'others' && s.groups.length > 0);
  const front = rows.findIndex((r) => r.some((s) => s.key === 'creatures'));
  if (front < 0) return rows;
  return rows.flatMap((r, i) => {
    if (i === front) return [others && !r.includes(others) ? [...r, { ...others, anchor: 'end' as const }] : r];
    const lands = r.filter((s) => s.key !== 'others');
    return lands.length > 0 ? [lands.map((s) => ({ ...s, slim: true }))] : [];
  });
}

/**
 * splitAround parts a row in two equal halves, for the far row that has a life
 * total at its middle: lands fill in from one end, the rest from the other.
 * Where nothing stands at the middle (`shared`, a phone) each gets the room its
 * piles need instead.
 */
export function splitAround(row: BoardRow, shared = false): BoardRow {
  const slot = (key: RegionKey, anchor: Anchor): RegionSlot => ({ ...(row.find((s) => s.key === key) ?? { ...row[0], key, groups: [] }), weight: 1, anchor });
  const halves = [slot('lands', 'start'), slot('others', 'end')];
  return shared ? halves.map((s) => ({ ...s, weight: Math.max(0.01, slotUnits(s)) })) : halves;
}

/** lands against the other cards on a phone held upright, where width, not height, limits them */
export const PHONE_ROW_SCALE = 0.62;

/** phoneRows enlarges the lands: at the desktop's scale a phone's are too small to name. */
export function phoneRows(rows: BoardRow[]): BoardRow[] {
  return rows.map((r) => {
    if (r.some((s) => s.key === 'creatures')) return r;
    // An empty region would hold width the cards beside it need.
    const full = r.filter((s) => s.groups.length > 0);
    return (full.length > 0 ? full : r).map((s) => (s.key === 'lands' ? { ...s, scale: PHONE_ROW_SCALE } : s));
  });
}

/** slotScale is a region's card size against the seat's: only lands are drawn smaller. */
export function slotScale(slot: RegionSlot): number {
  return slot.key === 'lands' ? (slot.scale ?? SECONDARY_ROW_SCALE) : 1;
}

/** rowScaleOf is how tall a row's cards are: those of its tallest region that holds any. */
export function rowScaleOf(row: BoardRow): number {
  const held = row.filter((s) => s.key === 'creatures' || s.groups.length > 0);
  return held.length > 0 ? Math.max(...held.map(slotScale)) : SECONDARY_ROW_SCALE;
}
