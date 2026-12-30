import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';
import type { CardView, PlayerView } from '../protocol';
import type { CardOptions } from '../lib/cardoptions';
import { optionsByObj, optionsByPlayer } from '../lib/cardoptions';
import { PLAY_CARD_WIDTH } from '../lib/handfan';
import HandFan from './HandFan.svelte';

// SSR via svelte/server, the repo's component-test pattern: no DOM, no
// $effect, no pointer/hover lifecycle. The fan's per-card `left` is derived
// from the pure handFanLayout over the `width` prop, so overlap (second card's
// left < card width) is observable in the rendered HTML without a browser.
// The options affordance is reached by the same seed CardTile uses
// (`open0`): the harness cannot click a badge to open a menu, so the test
// drives the menu's own state by hand.

const card = (id: number, name: string, types = 'Instant'): CardView => ({
  id, name, types, mana_cost: 'U',
  printing: { name }, token: '', tapped: false, power: 0, toughness: 0,
  damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false,
});

const player = (hand: CardView[] | null): PlayerView => ({
  seat: 0, name: 'You', life: 40, lost: false, spells_cast_this_turn: 0, life_gained_this_turn: 0, life_lost_this_turn: 0, tokens_created_this_turn: 0, library_size: 60, hand_size: hand?.length ?? 0,
  graveyard_size: 0, hand: hand as CardView[], battlefield: [], graveyard: [], exile: [],
  completed_dungeons: 0,
  pool: {}, command: [], commanders: [], commander_casts: [],
});

const hand = (n: number): CardView[] => Array.from({ length: n }, (_, i) => card(i + 1, `Card ${i + 1}`));

// The room a fan must fit: a typical 1440px board minus the rail. Same number
// the pure layout tests use, so the component's overlap observation agrees.
const BOARD_W = 1180;
const CARD_W = PLAY_CARD_WIDTH;

function lefts(html: string): number[] {
  // the rendered inline style ends with a `;`, so the match stops at `px`
  return [...html.matchAll(/style="left:\s*([0-9.]+)px/g)].map((m) => parseFloat(m[1]));
}

describe('HandFan — the seated player\'s own hand', () => {
  it('an empty hand renders nothing (no fan, no cards, no crash)', () => {
    const { html } = render(HandFan, { props: { player: player([]), width: BOARD_W } });
    // an empty array is a real empty hand: no fan container, no card faces
    // (Svelte 5 SSRs empty blocks as comment markers, so assert on content)
    expect(html).not.toContain('handfan');
    expect(html).not.toContain('data-obj');
  });

  it('a null hand (a Go nil slice, literal JSON null) renders nothing and does not throw', () => {
    // The shape that once broke the whole client (see e2e/smoke.spec.ts). A
    // member of a public spectator's view is exactly this: `hand: null`.
    expect(() =>
      render(HandFan, { props: { player: player(null as unknown as CardView[]), width: BOARD_W } }),
    ).not.toThrow();
    const { html } = render(HandFan, { props: { player: player(null as unknown as CardView[]), width: BOARD_W } });
    expect(html).not.toContain('handfan');
    expect(html).not.toContain('data-obj');
  });

  it('a 7-card hand renders all seven card faces, side by side (no overlap on a wide board)', () => {
    const { html } = render(HandFan, { props: { player: player(hand(7)), width: BOARD_W } });
    expect(lefts(html)).toHaveLength(7);
    for (let i = 0; i < 7; i++) {
      expect(html).toContain(`data-obj="${i + 1}"`);
    }
    // second face starts at card width + gutter — spaced, not overlapped
    const l = lefts(html);
    expect(l[1]).toBeGreaterThanOrEqual(CARD_W);
  });

  it('a large (12+) hand engages overlap: the row still fits the room and later faces slide under', () => {
    const { html } = render(HandFan, { props: { player: player(hand(12)), width: BOARD_W } });
    const l = lefts(html);
    expect(l).toHaveLength(12);
    // overlap engaged: the second face begins before a full card width
    expect(l[1]).toBeLessThan(CARD_W);
    expect(l[1]).toBeGreaterThan(l[0]);
    // the fan is monotonically stepped and bounded by the card width
    for (let i = 1; i < l.length; i++) expect(l[i]).toBeGreaterThan(l[i - 1]);
  });
});

// ---------------------------------------------------------------------------
// The hand gets the same options index a board tile does. One mechanism
// (cardoptions.ts), one index, one post path. The suite asserts the
// affordance RENDERS, driven via the open0 seed (a badge click cannot happen
// in an SSR harness); the real click->menu->index path is guarded end-to-end
// in web/e2e/smoke.spec.ts.
// ---------------------------------------------------------------------------
function bundle(over: Partial<CardOptions> = {}): CardOptions {
  const decisions = {
    seq: 1, player: 0, kind: 'priority', prompt: 'main1', min: 1, max: 1,
    options: [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 8, kind: 'cast', label: 'Cast Eldrazi Mimic', obj: 17, player: 0 },
    ],
  };
  return {
    byObj: optionsByObj(decisions as never),
    byPlayer: optionsByPlayer(decisions as never),
    picked: [],
    tone: 'offered',
    post: vi.fn(),
    ...over,
  };
}

const ballistaHand = player([card(16, 'Walking Ballista')]);

describe('HandFan options affordance', () => {
  it('one hand-card cast option is a direct CAST chip with the wire label as its accessible name when showChips is true', () => {
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: bundle(), open0: 16, showChips: true } });
    expect(html).toContain('data-solo-cast="3"');
    expect(html).toContain('aria-label="Cast Walking Ballista"');
    expect(html).toContain('>Cast</button>');
    expect(html).not.toContain('data-single-action');
    expect(html).not.toContain('aria-haspopup');
    expect(html).not.toContain('role="menu"');
    expect(html).not.toContain('badge__n');
  });

  it('a card that may be discarded is picked by its face: no badge over the next card', () => {
    const one = bundle();
    one.byObj.set(16, [{ index: 2, kind: 'discard', label: 'Discard Walking Ballista', obj: 16, player: 0 }]);
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: one } });
    expect(html).toContain('title="Discard Walking Ballista"');
    expect(html).toMatch(/class="card[^"]*direct-play/);
    expect(html).not.toContain('data-single-action');
    expect(html).not.toMatch(/class="card[^"]*can-drag/);
  });

  it('a direct target badge names the scenario, not just the candidate', () => {
    const one = bundle();
    one.byObj.set(16, [{ index: 5, kind: 'permanent', label: 'Wasteland (Ari)', obj: 16, player: 0 }]);
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: one, open0: 16 } });
    expect(html).toContain('data-single-action');
    expect(html).toContain('data-action-icon="target"');
    expect(html).toContain('aria-label="Target Wasteland (Ari)"');
    expect(html).toContain('title="Target Wasteland (Ari)"');
    expect(html).not.toContain('aria-label="Wasteland (Ari)"');
    expect(html).not.toContain('title="Wasteland (Ari)"');
  });

  it('two options keep the count badge and popout, each row named as a player would say it', () => {
    const two = bundle();
    two.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 11, kind: 'ability', label: 'Walking Ballista: remove a counter', obj: 16, player: 0 },
    ]);
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: two, open0: 16 } });
    expect(html).toContain('aria-haspopup');
    expect(html).toContain('2 actions for Walking Ballista');
    expect(html).toContain('Cast Walking Ballista');
    expect(html).toContain('remove a counter');
    expect(html).toContain('role="menu"');
    expect(html).toContain('role="menuitem"');
    // cast + ability is a genuinely MIXED list: no scenario icon is claimed
    expect(html).not.toContain('data-action-icon');
  });

  it('a same-scenario option list wears the scenario icon on the count badge', () => {
    // two cast options (alternate costs): every option agrees on the scenario,
    // so the count badge carries the cast icon and names it "plays".
    const two = bundle();
    two.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 11, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
    ]);
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: two, open0: 16 } });
    expect(html).toContain('aria-haspopup');
    expect(html).toContain('data-action-icon="cast"');
    expect(html).toContain('badge__icon');
    expect(html).toContain('\u2726'); // the cast glyph itself is what the player sees
    expect(html).toContain('2 plays for Walking Ballista');
  });

  it('a card with no options offer renders no badge and no menu (the no-mark state)', () => {
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: null } });
    expect(html).not.toContain('aria-haspopup');
    expect(html).not.toContain('tile-actions');
  });

  it('puts a direct PLAY action on a land card instead of hiding it in ACTIONS when showChips is true', () => {
    const land = player([card(16, 'Swamp')]);
    const one = bundle();
    one.byObj.set(16, [{ index: 7, kind: 'play_land', label: 'Play Swamp', obj: 16, player: 0 }]);
    const { html } = render(HandFan, { props: { player: land, width: BOARD_W, options: one, showChips: true } });
    expect(html).toContain('data-play-land="7"');
    expect(html).toContain('>Play</button>');
    expect(html).not.toContain('data-single-action');
  });

  it('a hand land with the land drop spent dims with a tooltip instead of staying a bare face', () => {
    const swamp = card(16, 'Swamp', 'Basic Land Swamp');
    const spent = { ...player([swamp]), land_drop_spent: true };
    const noOffer = bundle();
    noOffer.byObj.delete(16);
    expect(spent.land_drop_spent).toBe(true);
    expect(noOffer.byObj.has(16)).toBe(false);
    const { html } = render(HandFan, { props: { player: spent, width: BOARD_W, options: noOffer } });
    expect(html).toContain('data-obj="16"');
    expect(html).not.toContain('data-play-land');
    expect(html).toContain('spent-land');
    expect(html).toContain('title="No land drop left this turn"');
  });

  it('does not explain a spent land drop when the view omits the flag', () => {
    const swamp = card(16, 'Swamp', 'Basic Land Swamp');
    const fresh = player([swamp]);
    const noOffer = bundle();
    noOffer.byObj.delete(16);
    expect(fresh.land_drop_spent).toBeUndefined();
    expect(noOffer.byObj.has(16)).toBe(false);
    const { html } = render(HandFan, { props: { player: fresh, width: BOARD_W, options: noOffer } });
    expect(html).toContain('data-obj="16"');
    expect(html).not.toContain('spent-land');
    expect(html).not.toContain('No land drop left this turn');
  });

  it('the PLAY button wins over the spent-drop hint when the server offers the land', () => {
    const swamp = card(16, 'Swamp', 'Basic Land Swamp');
    const spent = { ...player([swamp]), land_drop_spent: true };
    const one = bundle();
    one.byObj.set(16, [{ index: 7, kind: 'play_land', label: 'Play Swamp', obj: 16, player: 0 }]);
    expect(spent.land_drop_spent).toBe(true);
    expect(one.byObj.get(16)?.[0]?.kind).toBe('play_land');
    const { html } = render(HandFan, { props: { player: spent, width: BOARD_W, options: one, showChips: true } });
    expect(html).toContain('data-obj="16"');
    expect(html).toContain('data-play-land="7"');
    expect(html).not.toContain('spent-land');
    expect(html).not.toContain('No land drop left this turn');
  });

  it('the mark wears the decision tone: initiative for a blocked decision, offered for an open window', () => {
    const two = bundle();
    two.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 11, kind: 'ability', label: 'Walking Ballista: remove a counter', obj: 16, player: 0 },
    ]);
    const initiative = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: { ...two, tone: 'initiative' } } });
    expect(initiative.html).toContain('data-tone="initiative"');
    expect(initiative.html).toContain('badge--initiative');

    const offered = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: { ...two, tone: 'offered' } } });
    expect(offered.html).toContain('data-tone="offered"');
    expect(offered.html).toContain('badge--offered');
  });

  it('a picked option is visibly selected on the hand card with its pick order', () => {
    const two = bundle();
    two.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 11, kind: 'ability', label: 'Walking Ballista: remove a counter', obj: 16, player: 0 },
    ]);
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: { ...two, picked: [3] } } });
    expect(html).toContain('data-selected="1"');
    expect(html).toContain('class="sel data');
  });
});

describe('HandFan — layout profile sizing', () => {
  it('the fan publishes its peek (the default half-visible, rising hand) and face width', () => {
    const { html } = render(HandFan, { props: { player: player(hand(2)), width: BOARD_W } });
    const fan = html.match(/<div class="handfan[^"]*"[^>]*>/)?.[0] ?? '';
    expect(fan).toContain('data-peek="hover"');
    expect(fan).toContain('data-align="center"');
    expect(fan).toContain(`--card-w: ${CARD_W}px`);
    expect(fan).toContain('--peek: 0.5');
  });

  it('the face width feeds the layout math: bigger faces, wider steps', () => {
    const plain = render(HandFan, { props: { player: player(hand(3)), width: BOARD_W } }).html;
    expect(lefts(plain)).toEqual([0, CARD_W + 10, (CARD_W + 10) * 2]);
    const w = Math.round(CARD_W * 1.2);
    const scaled = render(HandFan, { props: { player: player(hand(3)), width: BOARD_W, cardWidth: w } }).html;
    expect(lefts(scaled)).toEqual([0, w + 10, (w + 10) * 2]);
  });

  it('visible and raise name the three peek readings', () => {
    const peek = (props: Record<string, unknown>) =>
      render(HandFan, { props: { player: player(hand(2)), width: BOARD_W, ...props } }).html.match(/data-peek="(\w+)"/)?.[1];
    expect(peek({ visible: 1 })).toBe('always');
    expect(peek({ visible: 0.6, raise: false })).toBe('never');
    expect(peek({ visible: 0.72 })).toBe('hover');
  });
});

describe('HandFan — Auto Mana shortcut', () => {
  it('replaces only its matching legacy cast badge and leaves other offers reachable', () => {
    const two = bundle();
    two.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Walking Ballista', obj: 16, player: 0 },
      { index: 11, kind: 'ability', label: 'Walking Ballista: remove a counter', obj: 16, player: 0 },
    ]);
    const payment = {
      id: 'pay-ballista', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3,
      label: 'Cast Walking Ballista', plans: [{ id: 'plan', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] }],
    };
    const { html } = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: two, paymentActions: [payment as never], showChips: true } });
    expect(html).toContain('data-payment-card="pay-ballista"');
    expect(html).toContain('Walking Ballista: remove a counter');
    expect(html).not.toContain('2 actions for Walking Ballista');
    expect(html).not.toContain('Cast Walking Ballista</button>');
  });

  const plan = { id: 'plan', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] };

  it('a castable modal DFC keeps its land back face as a PLAY chip beside CAST (Boggart Trawler)', () => {
    const trawler = player([card(16, 'Boggart Trawler', 'Creature Goblin')]);
    const opts = bundle();
    opts.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Boggart Trawler', obj: 16, player: 0 },
      { index: 4, kind: 'play_land', label: 'Play Boggart Bog', obj: 16, player: 0, mode: 'modal_land' },
    ]);
    const payment = { id: 'pay-trawler', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Boggart Trawler', plans: [plan] };
    const { html } = render(HandFan, { props: { player: trawler, width: BOARD_W, options: opts, paymentActions: [payment as never] } });
    expect(html).toContain('data-payment-card="pay-trawler"');
    expect(html).toContain('data-play-land="4"');
    expect(html).toContain('title="Play Boggart Bog"');
    expect(html).not.toContain('aria-haspopup');
    expect(html).not.toContain('data-single-action');
  });

  it('an alternative-cost cast gets its own Other cost chip beside CAST (Flare of Malice)', () => {
    const flare = player([card(16, 'Flare of Malice')]);
    const opts = bundle();
    opts.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Flare of Malice', obj: 16, player: 0 },
      { index: 5, kind: 'cast', label: 'Flare of Malice (alternative cost)', obj: 16, player: 0, alt_cost_index: 1 },
    ]);
    const payment = { id: 'pay-flare', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Flare of Malice', plans: [plan] };
    const { html } = render(HandFan, { props: { player: flare, width: BOARD_W, options: opts, paymentActions: [payment as never] } });
    expect(html).toContain('data-payment-card="pay-flare"');
    expect(html).toContain('data-cast-variant="alt_cost"');
    expect(html).toContain('>Other cost</button>');
    expect(html).not.toContain('data-single-action');
  });

  it('an alternative-cost cast alone (the mana unaffordable) is an Other cost chip, not a bare CAST', () => {
    const flare = player([card(16, 'Flare of Malice')]);
    const opts = bundle();
    opts.byObj.set(16, [{ index: 5, kind: 'cast', label: 'Flare of Malice (alternative cost)', obj: 16, player: 0, alt_cost_index: 1 }]);
    const { html } = render(HandFan, { props: { player: flare, width: BOARD_W, options: opts } });
    expect(html).toContain('data-solo-cast="5"');
    expect(html).toContain('>Other cost</button>');
  });
});

describe('HandFan — ways that cannot be paid for', () => {
  const name = 'Expel the Unworthy';
  const plan = { id: 'plan', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] };
  const payment = (label = name) => ({ id: 'pay-expel', cast: { object: 18, face: 0, origin: 'hand' }, label, plans: [plan] });
  const kicked = { kind: 'cast', obj: 18, mode: 'kicked', label: `Cast ${name} (kicked)`, payable: false, cost: '3 W W', missing: '1' };
  const seat = (...potential: object[]): PlayerView => ({ ...player([card(18, name)]), potential_actions: potential as never });
  const show = (p: PlayerView, label?: string, open0: number | null = 18) =>
    render(HandFan, { props: { player: p, width: BOARD_W, options: bundle(), paymentActions: [payment(label) as never], open0, onCastPayment: () => {}, showChips: true } }).html;

  it('stand greyed out in the menu, with the reason, beside the one that can', () => {
    const html = show(seat(kicked));
    expect(html).toContain('data-hand-choice-menu');
    expect(html.match(/role="menuitem"/g)).toHaveLength(2);
    expect(html).toMatch(/aria-disabled="true"[^>]*data-unpaid/);
    expect(html).toContain('with Kicker');
    expect(html).toContain('Needs 1 More Mana');
  });

  it('make a click open the menu instead of casting', () => {
    expect(show(seat(kicked), name, null)).toContain('Click or drag to choose how to play');
    expect(show(seat(), name, null)).not.toContain('Click or drag to choose how to play');
  });

  it('leave a card with no way open now alone', () => {
    const { html } = render(HandFan, { props: { player: seat(kicked), width: BOARD_W, options: bundle(), open0: 18 } });
    expect(html).not.toContain('data-unpaid');
    expect(html).not.toContain('data-hand-choice-menu');
  });

  it('names a planned cast by its way: the only cast open can be the evoked one', () => {
    const html = show(seat(), `${name} (evoked)`, null);
    expect(html).toContain('>Evoke</button>');
    expect(html).toContain(`Cast ${name} with Evoke with suggested mana`);
  });
});

describe('HandFan — tucked away on a phone', () => {
  const plan = { id: 'plan', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] };
  const pay = { id: 'pay', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Card', plans: [plan] } as never;
  const cast = { index: 3, kind: 'cast', label: 'Card', obj: 16, player: 0 };
  // One offer for each button a card can wear.
  const offers: [string, object[], never[], string][] = [
    ['one ability', [{ index: 2, kind: 'ability', label: 'Card: Cycling {2}', obj: 16, player: 0 }], [], 'data-single-action'],
    ['a cost variant alone', [{ ...cast, index: 5, alt_cost_index: 1 }], [], 'data-solo-cast'],
    ['a payment and a variant', [cast, { ...cast, index: 5, mode: 'kicked' }], [pay], 'data-cast-variant'],
    ['a cast and a land', [cast, { index: 4, kind: 'play_land', label: 'Play Card', obj: 16, player: 0, mode: 'modal_land' }], [pay], 'data-play-land'],
    ['several abilities', [2, 3].map((index) => ({ index, kind: 'ability', label: `Card: ${index}`, obj: 16, player: 0, ability: index })), [], 'class="badge'],
  ];
  it.each(offers)('draws no button for %s, so a tap can only open the hand', (_, list, payments, hook) => {
    const opts = bundle();
    opts.byObj.set(16, list as never);
    const props = { player: player([card(16, 'Card')]), width: BOARD_W, options: opts, paymentActions: payments, showChips: true };
    expect(render(HandFan, { props }).html).toContain(hook);
    const tucked = render(HandFan, { props: { ...props, onOpen: () => {} } }).html;
    for (const b of ['data-single-action', 'data-solo-cast', 'data-payment-card', 'data-cast-variant', 'data-play-land', 'class="badge']) expect(tucked).not.toContain(b);
  });
});

describe('HandFan — play chip visibility & drag-to-battlefield defaults', () => {
  const plan = { id: 'plan', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] };

  it('hides plain CAST and PLAY chips by default while keeping card faces direct-play', () => {
    const opts = bundle();
    const castRes = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: opts } });
    expect(castRes.html).not.toContain('data-solo-cast');
    expect(castRes.html).not.toContain('>Cast</button>');
    expect(castRes.html).toContain('direct-play');

    const land = player([card(16, 'Swamp', 'Basic Land Swamp')]);
    const landOpts = bundle();
    landOpts.byObj.set(16, [{ index: 7, kind: 'play_land', label: 'Play Swamp', obj: 16, player: 0 }]);
    const landRes = render(HandFan, { props: { player: land, width: BOARD_W, options: landOpts } });
    expect(landRes.html).not.toContain('data-play-land');
    expect(landRes.html).not.toContain('>Play</button>');
    expect(landRes.html).toContain('direct-play');
  });

  it('renders explicit CAST and PLAY chips when showChips={true}', () => {
    const castRes = render(HandFan, { props: { player: ballistaHand, width: BOARD_W, options: bundle(), showChips: true } });
    expect(castRes.html).toContain('data-solo-cast="3"');
    expect(castRes.html).toContain('>Cast</button>');

    const land = player([card(16, 'Swamp', 'Basic Land Swamp')]);
    const landOpts = bundle();
    landOpts.byObj.set(16, [{ index: 7, kind: 'play_land', label: 'Play Swamp', obj: 16, player: 0 }]);
    const landRes = render(HandFan, { props: { player: land, width: BOARD_W, options: landOpts, showChips: true } });
    expect(landRes.html).toContain('data-play-land="7"');
    expect(landRes.html).toContain('>Play</button>');
  });

  it('keeps multi-variant cast chips (kicked, MDFC landChip) visible even when showChips is false', () => {
    const kickedCard = player([card(16, 'Burst Lightning', 'Instant')]);
    const kickedOpts = bundle();
    kickedOpts.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Burst Lightning', obj: 16, player: 0 },
      { index: 5, kind: 'cast', label: 'Burst Lightning (kicked)', obj: 16, player: 0, mode: 'kicked' },
    ]);
    const payment = { id: 'pay-burst', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Burst Lightning', plans: [plan] };
    const kickedRes = render(HandFan, { props: { player: kickedCard, width: BOARD_W, options: kickedOpts, paymentActions: [payment as never], showChips: false } });
    expect(kickedRes.html).toContain('data-payment-card="pay-burst"');
    expect(kickedRes.html).toContain('data-cast-variant="kicked"');
    expect(kickedRes.html).toContain('>Kicker</button>');

    const trawler = player([card(16, 'Boggart Trawler', 'Creature Goblin')]);
    const trawlerOpts = bundle();
    trawlerOpts.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Boggart Trawler', obj: 16, player: 0 },
      { index: 4, kind: 'play_land', label: 'Play Boggart Bog', obj: 16, player: 0, mode: 'modal_land' },
    ]);
    const trawlerPay = { id: 'pay-trawler', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Boggart Trawler', plans: [plan] };
    const trawlerRes = render(HandFan, { props: { player: trawler, width: BOARD_W, options: trawlerOpts, paymentActions: [trawlerPay as never], showChips: false } });
    expect(trawlerRes.html).toContain('data-payment-card="pay-trawler"');
    expect(trawlerRes.html).toContain('data-play-land="4"');
  });

  it('a card with only a Cycling ability renders clear CYCLE button text instead of a cryptic glyph', () => {
    const jolted = player([card(16, 'Jolted Awake', 'Sorcery')]);
    const opts = bundle();
    opts.byObj.set(16, [{ index: 9, kind: 'ability', label: 'Jolted Awake: Cycling 2', obj: 16, player: 0 }]);
    const { html } = render(HandFan, { props: { player: jolted, width: BOARD_W, options: opts } });
    expect(html).toContain('data-single-action');
    expect(html).toContain('action-word');
    expect(html).toContain('>Cycle</span>');
  });

  it('a card with both a Cast payment and a Cycling ability opens the choice menu with both options when open0 is set', () => {
    const jolted = player([card(16, 'Jolted Awake', 'Sorcery')]);
    const opts = bundle();
    opts.byObj.set(16, [
      { index: 3, kind: 'cast', label: 'Cast Jolted Awake', obj: 16, player: 0 },
      { index: 9, kind: 'ability', label: 'Jolted Awake: Cycling 2', obj: 16, player: 0 },
    ]);
    const payment = { id: 'pay-jolted', cast: { object: 16, face: 0, origin: 'hand' }, base_option_index: 3, label: 'Cast Jolted Awake', plans: [plan] };
    const { html } = render(HandFan, {
      props: {
        player: jolted,
        width: BOARD_W,
        options: opts,
        paymentActions: [payment as never],
        onCastPayment: vi.fn(),
        open0: 16,
      },
    });
    expect(html).toContain('data-hand-choice-menu');
    expect(html).toContain('Cast Jolted Awake');
    // the card's real choices and nothing else: how a cast is paid for is no choice of the card's
    const rows = html.split('role="menuitem"').slice(1).map((row) => row.slice(row.indexOf('>') + 1, row.indexOf('</button>')).replace(/<!--.*?-->/g, '').replace(/<[^>]+>/g, '').trim());
    expect(rows).toEqual(['Cast Jolted Awake', 'Cycling 2']);
  });
});
