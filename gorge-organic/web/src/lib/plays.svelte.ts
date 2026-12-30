import type { CardView, View } from '../protocol';
import { changesIn, counted, MAX_CHANGES, plain, targetsOf } from './changes';
import { placeOf, stackLinks } from './arrows';
import type { ModelEvent } from './clientmodel/types';

export type From = 'exile' | 'graveyard';

/** One thing the opponent did, and what it changed. */
export interface Play {
  key: number;
  turn: number;
  name: string;
  /** Ability, for one: what the name alone does not say */
  kind: string | null;
  text: string;
  card: CardView | null;
  targets: string[];
  /** where the card was, when that was not the hand */
  from: From | null;
  /** the card or the stack object it was */
  obj: number | null;
  changes: string[];
}

const MAX = 12;

/** cameFrom is where the card was in the view before it was played, if in the open. */
function cameFrom(prev: View, id: number): From | null {
  const zone = placeOf(prev, id)?.zone;
  return zone === 'exile' || zone === 'graveyard' ? zone : null;
}

/**
 * RecentPlays remembers what the opponent did: spells, abilities, lands and
 * attacks, each with what changed when it was over. It reads the boards the
 * page paints, one after the other. An Undo starts it again.
 */
export class RecentPlays {
  /** oldest first */
  list = $state.raw<Play[]>([]);
  /** the latest play the player has put away, or answered with a play of their own */
  private away = $state(0);
  private next = 1;
  /** plays still on the stack, or an attack still going on: object id (0 for the attack) to play */
  // eslint-disable-next-line svelte/prefer-svelte-reactivity -- private bookkeeping, never rendered; `list` is what is shown
  private open = new Map<number, number>();

  constructor(private seat: number) {}

  /** the latest play while it is news */
  get news(): Play | null {
    const p = this.list.at(-1) ?? null;
    return p !== null && p.key > this.away ? p : null;
  }

  putAway(): void {
    this.away = this.next - 1;
  }

  see(e: ModelEvent): void {
    if (e.type === 'reset') {
      this.list = [];
      this.open.clear();
      return;
    }
    const { prev, next } = e;
    const here = next.stack.map((s) => s.id);
    const was = prev.stack.map((s) => s.id);

    // What has just resolved comes before what is new: the one led to the other.
    // One at a time: with two gone in one view nobody can say which did what,
    // but for a spell gone with the one aimed at it, which countered it.
    const over = prev.stack.filter((s) => !here.includes(s.id));
    // A land that arrived as something resolved is its doing if its words put cards there, and a play if not.
    const fetched = over.some((s) => /(onto|to) the battlefield/i.test(s.text));
    const had = prev.players.flatMap((q) => q.battlefield.map((c) => c.id));
    const lands = next.players.flatMap((p) =>
      p.seat === this.seat ? [] : p.battlefield.filter((c) => c.types.includes('Land') && !c.is_token && !had.includes(c.id) && (!fetched || cameFrom(prev, c.id) === 'exile')));
    const own = [...over, ...lands].map((x) => x.id);
    if (over.length === 1) this.close(over[0].id, changesIn(prev, next, this.seat, own));
    else if (over.length === 2 && stackLinks(over[1]).targets.some((t) => 'obj' in t && t.obj === over[0].id) && placeOf(next, over[0].id)?.zone !== 'battlefield') {
      const what = plain(over[0].name || 'Ability');
      this.close(over[0].id, ['Countered']);
      this.close(over[1].id, [`${over[0].controller === this.seat ? `Your ${what}` : what} Countered`, ...changesIn(prev, next, this.seat, own)]);
    }
    for (const s of over) this.open.delete(s.id);
    if (over.length === 0 && this.open.has(0) && next.step !== 'declare-attackers') this.close(0, changesIn(prev, next, this.seat, own));
    if (this.open.has(0) && (next.active === this.seat || !/attack|block|damage|combat/.test(next.step))) this.open.delete(0);
    for (const c of lands) this.add(next, { name: c.name, kind: 'Land', text: '', card: c, targets: [], from: cameFrom(prev, c.id), obj: c.id, changes: [] });

    for (const p of next.players) {
      if (p.seat === this.seat) continue;
      const attackers = p.battlefield.filter((c) => c.attacking);
      const before = prev.players.some((q) => q.seat === p.seat && q.battlefield.some((c) => c.attacking));
      if (attackers.length > 0 && !before) {
        this.open.set(0, this.add(next, { name: counted(attackers.map((c) => c.name)), kind: 'Attack', text: '', card: attackers[0], targets: [], from: null, obj: null, changes: [] }));
      }
    }
    for (const s of next.stack) {
      if (was.includes(s.id)) continue;
      if (s.controller === this.seat) this.putAway();
      else this.open.set(s.id, this.add(next, { name: plain(s.name || s.card?.name || 'Ability'), kind: s.kind === 'spell' ? null : 'Ability', text: s.text, card: s.card ?? null, targets: targetsOf(next, s, this.seat), from: s.kind === 'spell' ? cameFrom(prev, s.card?.id ?? s.id) : null, obj: s.id, changes: [] }));
    }
  }

  private add(view: View, p: Omit<Play, 'key' | 'turn'>): number {
    const key = this.next++;
    this.list = [...this.list, { key, turn: view.turn, ...p }].slice(-MAX);
    return key;
  }

  private close(id: number, changes: string[]): void {
    const key = this.open.get(id);
    if (key === undefined || changes.length === 0) return;
    this.list = this.list.map((p) => (p.key === key ? { ...p, changes: [...p.changes, ...changes].slice(0, MAX_CHANGES) } : p));
  }
}
