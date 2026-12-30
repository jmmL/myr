import { mount } from 'svelte';
import type { Decision, Option, PlayerView, SeatInfo, StackView, View } from '../protocol';
import { SeatPanelState } from '../lib/seatpanel.svelte';
import '../app.css';
import HotButtonStrip from './HotButtonStrip.svelte';
import ActionCluster from './ActionCluster.svelte';

/**
 * ClusterRun mounts the action cluster beside the real strip (whose SeatPanel
 * ends a run on any press) on the opponent's turn; ?stack puts an object of
 * theirs on the stack. No decision is pending until __ask() adopts one.
 */
const stacked = new URLSearchParams(location.search).has('stack');
const posts: unknown[] = [];
let asked: Decision | null = null;
window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
  const u = String(input instanceof Request ? input.url : input);
  if (init?.method === 'POST' && u.includes('/intent')) {
    posts.push(JSON.parse(String(init.body)));
    return new Response(null, { status: 200 });
  }
  if (u.includes('/pending') && asked !== null) return new Response(JSON.stringify(asked), { status: 200 });
  return new Response(JSON.stringify({ code: 'http', message: 'fixture stub' }), { status: u.includes('/pending') ? 409 : 404 });
}) as typeof window.fetch;

const player = (seat: number, name: string): PlayerView => ({
  seat, name, life: 20, lost: false, spells_cast_this_turn: 0, life_gained_this_turn: 0, life_lost_this_turn: 0, tokens_created_this_turn: 0, library_size: 53, hand_size: 0,
  graveyard_size: 0, hand: [], battlefield: [], graveyard: [], exile: [], pool: {}, completed_dungeons: 0, command: [], commanders: [], commander_casts: [],
});
const seats: SeatInfo[] = [{ name: 'Ari', deck: 'a', colour: '#e5484d', human: true }, { name: 'Bot', deck: 'b', colour: '#22c55e', human: false }];
const view: View = {
  viewer: 0, visibility: 'seat', turn: 2, round: 1, step: 'main1', phase: 'main1',
  active: 1, priority: 1, over: false, draw: false, winner: null,
  players: [player(0, 'Ari'), player(1, 'Bot')],
  stack: stacked ? [{ id: 40, kind: 'spell', controller: 1, name: 'Bolt', text: 'Bolt', targets: [] } as unknown as StackView] : [],
  pending: [],
};

const state = new SeatPanelState('fx', 1, { seat: 0, token: 'tok' }, null);
state.skipEmpty = false;
state.setAuto(false);
state.setActPass(false);
// A wait long enough to press Stop inside it.
state.settings = { ...state.settings, pacing: { stepMs: 60000, resolveMs: 60000 } };

const decision: Decision = {
  seq: 7, player: 0, kind: 'priority', prompt: 'You have priority.', min: 1, max: 1,
  options: [{ index: 9, kind: 'pass', label: 'Pass priority', player: 0 } as Option],
};
const win = window as unknown as { __state: SeatPanelState; __posts: unknown[]; __ask: () => void };
win.__state = state;
win.__posts = posts;
win.__ask = () => {
  asked = decision;
  state.adoptView(decision);
};

const ctx = { seat: 0, token: 'tok' };
mount(HotButtonStrip, { target: document.querySelector('#strip')!, props: { view, seats, state, ctx, table: 'fx', match: 1 } });
mount(ActionCluster, { target: document.querySelector('#cluster')!, props: { view, seats, state, ctx, table: 'fx', match: 1 } });
