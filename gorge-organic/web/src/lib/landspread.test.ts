import { describe, expect, it } from 'vitest';
import type { CardView } from '../protocol';
import { landCluster, spreadLands, type Spread, type SpreadRoom } from './landspread';
import { regionRows } from './boardregions';
import { defaultProfile } from './layoutprofile';

let id = 1;
const land = (name: string, basic = true, tapped = false) =>
  ({ id: id++, name, types: basic ? `Basic Land — ${name}` : 'Land', printing: { name }, tapped, power: 0, toughness: 0, damage: 0, controller: 0, owner: 0, attacking: false, summon_sick: false }) as unknown as CardView;
const lands = (name: string, n: number) => Array.from({ length: n }, () => land(name));
const drawn = (cards: CardView[]) => regionRows(cards, defaultProfile(), { stacking: true }).flat().find((s) => s.key === 'lands')!.groups;
/** a land is 10 wide, a pile 22; no gaps, so the sums are easy to read */
const room = (n: number): SpreadRoom => ({ room: n, single: () => 10, pile: () => 22, gap: 0, clusterGap: 0 });
const names = (s: { groups: { cards: CardView[] }[] }) => s.groups.map((g) => g.cards[0].name + (g.cards.length > 1 ? ` x${g.cards.length}` : ''));

describe('the order of the lands', () => {
  it('is the basics by colour, a basic without one, then the rest by name', () => {
    const cards = [land('Tranquil Cove', false), land('Forest'), land('Evolving Wilds', false), { ...land('Wastes'), types: 'Basic Land' }, land('Plains'), land('Mountain'), land('Swamp'), land('Island')];
    expect(drawn(cards).map((g) => g.cards[0].name)).toEqual(['Plains', 'Island', 'Swamp', 'Mountain', 'Forest', 'Wastes', 'Evolving Wilds', 'Tranquil Cove']);
  });

  it('puts a snow basic with its colour, and a dual with basic types among the rest', () => {
    expect(landCluster({ ...land('Snow-Covered Island'), types: 'Basic Snow Land — Island' })).toBe(landCluster(land('Island')));
    expect(landCluster({ ...land('Breeding Pool'), types: 'Land — Forest Island' })).toBe(landCluster(land('Evolving Wilds', false)));
  });
});

describe('spreadLands', () => {
  const entry = (c: CardView) => c.id;

  it('spreads every land out while they fit, each on its own', () => {
    const s = spreadLands(drawn([...lands('Forest', 3), ...lands('Island', 2)]), room(50), entry);
    expect(names(s)).toEqual(['Island', 'Island', 'Forest', 'Forest', 'Forest']);
    expect(s.apart).toBe(true);
  });

  it('a little short of room, piles the largest group alone', () => {
    const cards = [...lands('Forest', 5), ...lands('Island', 3), land('Evolving Wilds', false)];
    expect(names(spreadLands(drawn(cards), room(89), entry))).toEqual(['Island', 'Island', 'Island', 'Forest x5', 'Evolving Wilds']);
    expect(names(spreadLands(drawn(cards), room(55), entry))).toEqual(['Island x3', 'Forest x5', 'Evolving Wilds']);
  });

  it('answers the same whichever lands are tapped', () => {
    const cards = [...lands('Forest', 4), ...lands('Island', 3)];
    for (let r = 20; r <= 80; r++) {
      const all = names(spreadLands(drawn(cards), room(r), entry));
      for (let t = 0; t < cards.length; t++) expect(names(spreadLands(drawn(cards.map((c, i) => ({ ...c, tapped: i <= t }))), room(r), entry))).toEqual(all);
    }
  });

  it('one more land never spreads a pile out, and asked again gives the same answer', () => {
    for (let r = 20; r <= 200; r += 3) {
      const cards: CardView[] = [];
      let last: Spread | null = null;
      for (let i = 0; i < 18; i++) {
        cards.push(land(['Forest', 'Island', 'Island', 'Forest', 'Swamp'][i % 5]));
        const s = spreadLands(drawn(cards), room(r), entry, last);
        for (const p of last?.piles ?? []) expect(s.piles.has(p), `room ${r}, land ${i}`).toBe(true);
        expect(spreadLands(drawn(cards), room(r), entry, s)).toEqual(s);
        last = s;
      }
    }
  });

  it('opens the piles again when there is room, the smallest first', () => {
    const groups = drawn([...lands('Forest', 5), ...lands('Island', 3)]);
    const tight = spreadLands(groups, room(45), entry);
    expect(names(tight)).toEqual(['Island x3', 'Forest x5']);
    expect(names(spreadLands(groups, room(55), entry, tight))).toEqual(['Island', 'Island', 'Island', 'Forest x5']);
    expect(names(spreadLands(groups, room(80), entry, tight))).toHaveLength(8);
  });

  it('puts a new land at the end of its cluster, whatever its id', () => {
    const [low, a, b] = lands('Forest', 3);
    const played = [a, b, low];
    const ids = (cards: CardView[]) => spreadLands(drawn(cards), room(99), (c) => cards.findIndex((x) => x.id === c.id)).groups.map((g) => g.cards[0].id);
    expect(ids(played)).toEqual([a.id, b.id, low.id]);
    // nor does another picture move it
    const other = { ...b, printing: { name: 'Forest', number: '2' } } as unknown as CardView;
    expect(ids([a, other, low])).toEqual([a.id, b.id, low.id]);
  });

  it('keeps its piles while a land fetches another', () => {
    const forests = lands('Forest', 12);
    const islands = lands('Island', 7);
    const wilds = [land('Evolving Wilds', false), land('Evolving Wilds', false)];
    for (let r = 100; r <= 215; r += 5) {
      const full = spreadLands(drawn([...forests, ...islands, ...wilds]), room(r), entry);
      const cracked = spreadLands(drawn([...forests, ...islands, wilds[0]]), room(r), entry, full);
      const fetched = spreadLands(drawn([...forests, ...islands, wilds[0], land('Island')]), room(r), entry, cracked);
      expect(cracked.piles, `room ${r}`).toEqual(full.piles);
      for (const p of full.piles) expect(fetched.piles.has(p), `room ${r}`).toBe(true);
    }
  });
});
