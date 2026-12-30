import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';
import type { CardView, Decision, PlayerView, View } from '../../protocol';
import { SeatPanelState } from '../../lib/seatpanel.svelte';
import MulliganPrompt from './MulliganPrompt.svelte';

vi.mock('../../lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/api')>()),
  postIntent: vi.fn(),
  fetchPending: vi.fn(),
}));

const ctx = { seat: 0, token: 'tok' };

const card = (id: number, name: string): CardView => ({
  id, name, types: 'Land', printing: { name }, token: '', tapped: false,
  power: 0, toughness: 0, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false,
});

const openingHand = Array.from({ length: 7 }, (_, i) => card(100 + i, `Card ${i + 1}`));

const player = (seat: number, hand: CardView[]): PlayerView => ({
  seat, name: seat === 0 ? 'You' : 'Bot', life: 20, lost: false,
  spells_cast_this_turn: 0, life_gained_this_turn: 0, life_lost_this_turn: 0, tokens_created_this_turn: 0,
  library_size: 53, hand_size: hand.length, graveyard_size: 0, completed_dungeons: 0,
  hand, battlefield: [], graveyard: [], exile: [], pool: {}, command: [], commanders: [], commander_casts: [],
});

const makeView = (d: Decision, active: number, hand = openingHand): View => ({
  viewer: 0, visibility: 'seat', turn: 1, round: 1, step: 'pregame', phase: '',
  active, priority: 0, over: false, draw: false, winner: null,
  players: [player(0, hand), player(1, [])],
  stack: [], pending: [], decision: d,
} as View);

const keepDecision: Decision = {
  seq: 1, player: 0, kind: 'mulligan', prompt: 'Keep or mulligan?', min: 1, max: 1,
  options: [
    { index: 0, player: 0, kind: 'keep', label: 'Keep' },
    { index: 1, player: 0, kind: 'mulligan', label: 'Mulligan' },
  ],
};

const bottomDecision: Decision = {
  seq: 2, player: 0, kind: 'mulligan', prompt: 'Put 1 card on the bottom', min: 1, max: 1,
  options: openingHand.map((c, i) => ({ index: i, player: 0, kind: 'bottom', obj: c.id, label: c.name })),
};

describe('MulliganPrompt', () => {
  it('after a mulligan the keep button says what keeping costs', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(keepDecision);
    const at = (taken: number) => render(MulliganPrompt, { props: { decision: keepDecision, view: makeView(keepDecision, 0), logic, seat: 0, taken } }).html;
    expect(at(0)).toContain('Keep This Hand');
    expect(at(1)).toContain('Keep and Bottom 1 Card<');
    expect(at(2)).toContain('Keep and Bottom 2 Cards');
  });

  it('keep phase: renders Opening Hand, on the play indicator, all 7 cards, and Keep/Mulligan buttons', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(keepDecision);
    const { html } = render(MulliganPrompt, {
      props: { decision: keepDecision, view: makeView(keepDecision, 0), logic, seat: 0 },
    });
    expect(html).toContain('data-mulligan-context');
    expect(html).toContain('Opening Hand');
    expect(html).toContain('On the play');
    expect(html).toContain('data-card-count="7"');
    for (const c of openingHand) {
      expect(html).toContain(`aria-label="${c.name}"`);
    }
    expect(html).toContain('Keep This Hand');
    expect(html).toContain('Mulligan');
  });

  it('keep phase: shows "On the draw" when opponent is active', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(keepDecision);
    const { html } = render(MulliganPrompt, {
      props: { decision: keepDecision, view: makeView(keepDecision, 1), logic, seat: 0 },
    });
    expect(html).toContain('On the draw');
  });

  it('bottom phase: renders bottom count prompt, picked count, toggleable cards, and disabled submit button when unpicked', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(bottomDecision);
    const { html } = render(MulliganPrompt, {
      props: { decision: bottomDecision, view: makeView(bottomDecision, 0), logic, seat: 0 },
    });
    expect(html).toContain('data-bottom-hint');
    expect(html).toContain('Put 1 card on the bottom of your library');
    expect(html).toContain('0 of 1 chosen');
    expect(html).toContain('aria-pressed="false"');
    expect(html).toMatch(/<button[^>]*data-submit[^>]*disabled/);
    expect(html).toContain('Bottom 1 Card');
  });

  it('bottom phase: shows picked state and enables submit button once required count is picked', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(bottomDecision);
    logic.picked = [2];
    const { html } = render(MulliganPrompt, {
      props: { decision: bottomDecision, view: makeView(bottomDecision, 0), logic, seat: 0 },
    });
    expect(html).toContain('1 of 1 chosen');
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain('>Bottom</span>');
    expect(html).not.toMatch(/<button[^>]*data-submit[^>]*disabled/);
  });
});
