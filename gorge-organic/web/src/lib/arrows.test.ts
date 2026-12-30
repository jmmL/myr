import { describe, expect, it } from 'vitest';
import { arrowsFor, hoverArrowFor, nextLinks, placeOf, previewArrowsFor, stackLinks } from './arrows';
import type { CardView, StackView, View } from '../protocol';
import type { CardOptions } from './cardoptions';

const card = (id: number, extra: Partial<CardView> = {}): CardView => ({ id, name: `c${id}`, types: 'Creature', tapped: false, power: 1, toughness: 1, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false, printing: { name: `c${id}` }, token: `#${id}`, ...extra });

describe('arrowsFor', () => {
  it('draws target and block arrows in a fixed order', () => {
    const view = {
      players: [
        { seat: 0, battlefield: [card(1, { attacking: true, attacking_player: 1, blocked_by: [2] })], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [card(2)], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [{ id: 9, kind: 'spell', name: 'Bolt', text: '', controller: 1, targets: [{ player: 0, is_player: true, label: 'any' }, { obj: 1, player: 0, is_player: false }] }],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([
      { from: { obj: 9 }, to: { seat: 0 }, kind: 'target', theirs: true },
      { from: { obj: 9 }, to: { obj: 1 }, kind: 'target', theirs: true },
      { from: { obj: 2 }, to: { obj: 1 }, kind: 'block' },
    ]);
  });

  it('a counterspell on the stack targets the spell beneath it — the stack-to-stack pair the rail renders', () => {
    // view.stack lists bottom first, so the bolt (890) sits BELOW the
    // counterspell (900) in the rail; the arrow runs from the upper tile to
    // the lower one. No new wire or target projection was needed for the
    // arrow: it was always computed — the defect was the overlay's clipped
    // host (pinned by Arrows.geometry.test.ts).
    const view = {
      players: [
        { seat: 0, battlefield: [], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [
        { id: 890, kind: 'spell', name: 'Lightning Bolt', text: '', controller: 1, targets: [] },
        { id: 900, kind: 'spell', name: 'Counterspell', text: '', controller: 0, targets: [{ obj: 890, player: 1, is_player: false }] },
      ],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([
      { from: { obj: 900 }, to: { obj: 890 }, kind: 'target', theirs: true },
    ]);
  });

  it('returns no arrows for an empty stack and no combat', () => {
    const view = {
      players: [
        { seat: 0, battlefield: [card(1)], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [card(2)], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([]);
  });

  it('emits one target arrow per target on a spell with several targets, players and objects mixed', () => {
    const view = {
      players: [
        { seat: 0, battlefield: [card(1)], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [card(2)], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [{
        id: 9, kind: 'spell', name: 'Chain Lightning', text: '', controller: 0,
        targets: [
          { player: 1, is_player: true, label: 'any' },
          { obj: 1, player: 0, is_player: false },
          { obj: 2, player: 1, is_player: false },
        ],
      }],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([
      { from: { obj: 9 }, to: { seat: 1 }, kind: 'target', theirs: true },
      { from: { obj: 9 }, to: { obj: 1 }, kind: 'target' },
      { from: { obj: 9 }, to: { obj: 2 }, kind: 'target', theirs: true },
    ]);
  });

  it('emits one block arrow per blocker when an attacker has several', () => {
    const view = {
      players: [
        { seat: 0, battlefield: [card(1, { attacking: true, attacking_player: 1, blocked_by: [2, 3, 4] })], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [card(2), card(3), card(4)], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([
      { from: { obj: 2 }, to: { obj: 1 }, kind: 'block' },
      { from: { obj: 3 }, to: { obj: 1 }, kind: 'block' },
      { from: { obj: 4 }, to: { obj: 1 }, kind: 'block' },
    ]);
  });

  it('emits no block arrows when there is no combat', () => {
    const view = {
      players: [
        { seat: 0, battlefield: [card(1)], hand: null, graveyard: [], exile: [], pool: null },
        { seat: 1, battlefield: [card(2)], hand: null, graveyard: [], exile: [], pool: null },
      ],
      stack: [{ id: 9, kind: 'spell', name: 'Bolt', text: '', controller: 0, targets: [{ obj: 2, player: 1, is_player: false }] }],
      pending: [],
    } as unknown as View;
    expect(arrowsFor(view)).toEqual([
      { from: { obj: 9 }, to: { obj: 2 }, kind: 'target', theirs: true },
    ]);
  });
});

describe('previewArrowsFor', () => {
  const options = (source?: number): CardOptions => ({
    source,
    byObj: new Map([
      [9, [{ index: 4, kind: 'permanent', label: 'Self', obj: 9, player: 0 }]],
      [12, [{ index: 8, kind: 'permanent', label: 'Bear', obj: 12, player: 1 }]],
    ]),
    byPlayer: new Map([
      [1, [{ index: 15, kind: 'player', label: 'Ari', player: 1 }]],
    ]),
    picked: [], tone: 'initiative', post: () => {},
  });

  it('emits object and player candidate arrows from a named decision source', () => {
    expect(previewArrowsFor(options(9))).toEqual([
      { from: { obj: 9 }, to: { obj: 12 }, kind: 'target-preview' },
      { from: { obj: 9 }, to: { seat: 1 }, kind: 'target-preview' },
    ]);
  });

  it('emits none without a source', () => {
    expect(previewArrowsFor(options())).toEqual([]);
  });

  it('skips the source object itself instead of making a zero-length arrow', () => {
    const onlySelf = options(9);
    onlySelf.byObj = new Map([[9, onlySelf.byObj.get(9)!]]);
    onlySelf.byPlayer = new Map();
    expect(previewArrowsFor(onlySelf)).toEqual([]);
  });
});

describe('arrowsFor — stack targets only for the hovered item', () => {
  it('draws one stack item\'s targets when named, none for null, and combat always', async () => {
    const { arrowsFor } = await import('./arrows');
    const v = {
      stack: [
        { id: 1, targets: [{ is_player: true, player: 1 }] },
        { id: 2, targets: [{ is_player: false, obj: 9 }] },
      ],
      players: [{ seat: 0, battlefield: [{ id: 5, attacking: true, attacking_player: 1, blocked_by: [6] }], hand: [], graveyard: [], exile: [] }],
    } as unknown as import('../protocol').View;
    expect(arrowsFor(v).filter((a) => a.kind === 'target')).toHaveLength(2);
    expect(arrowsFor(v, 2).filter((a) => a.kind === 'target')).toEqual([{ from: { obj: 2 }, to: { obj: 9 }, kind: 'target' }]);
    expect(arrowsFor(v, null).map((a) => a.kind)).toEqual(['block']);
  });
});

describe('hoverArrowFor', () => {
  const opts = { source: 7, byObj: new Map(), byPlayer: new Map(), picked: [], tone: 'initiative', post: () => {} } as unknown as CardOptions;
  it('draws from the decision source to the hovered end, or from the option\'s own start', () => {
    expect(hoverArrowFor(opts, { from: null, to: { obj: 9 } })).toEqual({ from: { obj: 7 }, to: { obj: 9 }, kind: 'target-hover' });
    expect(hoverArrowFor(null, { from: { obj: 3 }, to: { seat: 1 } })).toEqual({ from: { obj: 3 }, to: { seat: 1 }, kind: 'target-hover' });
  });
  it('draws nothing with no hover or no start', () => {
    expect(hoverArrowFor(opts, null)).toBeNull();
    expect(hoverArrowFor(null, { from: null, to: { obj: 9 } })).toBeNull();
  });
});

describe('a stack item\'s source and targets', () => {
  const item = (over: Partial<StackView>): StackView => ({ id: 20, kind: 'trigger', name: 'x', text: '', controller: 0, targets: [], optional: false, ...over });
  const v = (stack: StackView[]): View => ({
    stack,
    players: [
      { seat: 0, battlefield: [card(1)], hand: [card(2)], graveyard: [card(3)], exile: [] },
      { seat: 1, battlefield: [], hand: null, graveyard: [], exile: [card(4)] },
    ],
  }) as unknown as View;

  it('a trigger or an ability has a source; a spell is its own', () => {
    expect(stackLinks(item({ source: 1 })).source).toEqual({ obj: 1 });
    expect(stackLinks(item({ kind: 'ability', source: 3 })).source).toEqual({ obj: 3 });
    expect(stackLinks(item({ kind: 'spell' })).source).toBeNull();
  });

  it('names each target once', () => {
    const targets = [{ obj: 1, player: 0, is_player: false }, { obj: 1, player: 0, is_player: false }, { player: 1, is_player: true }];
    expect(stackLinks(item({ targets })).targets).toEqual([{ obj: 1 }, { seat: 1 }]);
  });

  it('the line from the source is drawn for the item looked at only', () => {
    const view = v([item({ source: 1, targets: [{ player: 1, is_player: true }] })]);
    expect(arrowsFor(view, 20)).toEqual([{ from: { obj: 1 }, to: { obj: 20 }, kind: 'source' }, { from: { obj: 20 }, to: { seat: 1 }, kind: 'target', theirs: true }]);
    expect(arrowsFor(view, null)).toEqual([]);
  });

  it('finds a card in every zone, and nowhere once it has left', () => {
    const view = v([item({})]);
    expect([1, 2, 3, 4, 20, 99].map((id) => placeOf(view, id))).toEqual([
      { zone: 'battlefield', seat: 0 }, { zone: 'hand', seat: 0 }, { zone: 'graveyard', seat: 0 }, { zone: 'exile', seat: 1 }, { zone: 'stack', seat: 0 }, null,
    ]);
  });
});

describe('nextLinks', () => {
  const card = (id: number): CardView => ({ id }) as CardView;
  const item = (id: number, over: Partial<StackView>): StackView => ({ id, kind: 'trigger', name: '', text: '', controller: 0, targets: [], optional: false, ...over }) as StackView;
  const table = (stack: StackView[], graveyard: CardView[] = []): View => ({ stack, players: [{ seat: 0, battlefield: [card(5), card(6)], graveyard, exile: [], hand: [] }, { seat: 1, battlefield: [card(7)], graveyard: [card(8)], exile: [], hand: null }] }) as unknown as View;

  it('links only the item that resolves next to the permanent it came from', () => {
    expect(nextLinks(table([item(50, { source: 5 }), item(51, { source: 6 })]))).toEqual([{ from: { obj: 6 }, to: { obj: 51 }, kind: 'source' }]);
  });

  it('has nothing to link for a spell, a source that has left the battlefield, or an empty stack', () => {
    expect(nextLinks(table([item(50, { source: 5 }), item(51, { kind: 'spell' })]))).toEqual([]);
    expect(nextLinks(table([item(50, { source: 9 })], [card(9)]))).toEqual([]);
    expect(nextLinks(table([]))).toEqual([]);
  });

  it("tells the controller's own targets from another player's, whoever controls the item", () => {
    const at = (controller: number, ends: ({ obj: number } | { player: number })[]) => {
      const targets = ends.map((e) => ('obj' in e ? { ...e, player: 0, is_player: false } : { ...e, is_player: true }));
      return nextLinks(table([item(40, { controller: 1 }), item(50, { kind: 'spell', controller, targets })])).map((a) => a.theirs === true);
    };
    const all = [{ obj: 5 }, { obj: 7 }, { obj: 8 }, { obj: 40 }, { player: 0 }, { player: 1 }];
    expect(at(0, all)).toEqual([false, true, true, true, false, true]);
    expect(at(1, all)).toEqual([true, false, false, false, true, false]);
  });
});
