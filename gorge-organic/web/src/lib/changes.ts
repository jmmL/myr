import type { StackView, View } from '../protocol';
import { isTheirs, stackLinks, placeOf } from './arrows';
import { diffViews } from './clientmodel/snapshotdiff';
import { counterText } from './motion/plan';

export const MAX_CHANGES = 5;
export const plain = (s: string) => s.replaceAll(' Token', '');

/** counted joins names: "Goblin ×2, Bear". */
export function counted(names: string[]): string {
  const n = new Map<string, number>();
  for (const x of names.map(plain)) n.set(x, (n.get(x) ?? 0) + 1);
  return [...n].map(([name, k]) => (k > 1 ? `${name} ×${k}` : name)).join(', ');
}

/** changesIn says what differs between two boards, for the player at `seat`; `skip` is the play itself, which needs no mention. */
export function changesIn(prev: View, next: View, seat: number, skip: readonly number[] = []): string[] {
  const out: string[] = [];
  const who = (s: number, you: string, they: string) => (s === seat ? `You ${you}` : `Opponent ${they}`);
  const life = new Map(prev.players.map((p) => [p.seat, p.life]));
  for (const p of next.players) {
    const d = p.life - (life.get(p.seat) ?? p.life);
    if (d < 0) out.push(`${who(p.seat, 'Lose', 'Loses')} ${-d} Life`);
    if (d > 0) out.push(`${who(p.seat, 'Gain', 'Gains')} ${d} Life`);
  }
  const lost = new Map<string, string[]>();
  const add = (k: string, name: string) => lost.set(k, [...(lost.get(k) ?? []), name]);
  const more: string[] = [];
  // A token that leaves is gone, wherever the counts say a card went.
  const tokens = new Set(prev.players.flatMap((p) => p.battlefield.filter((c) => c.is_token).map((c) => c.id)));
  const arrived = new Map<number, string[]>();
  for (const t of diffViews(prev, next)) {
    if (t.kind === 'move' && t.obj !== null && !skip.includes(t.obj) && t.name) {
      const s = t.from.seat ?? seat;
      if (t.from.zone === 'battlefield' && t.to.zone === 'battlefield') more.push(`${who(t.to.seat ?? seat, 'Take', 'Takes')} ${plain(t.name)}`);
      else if (t.from.zone === 'battlefield') {
        const to = tokens.has(t.obj) ? '' : t.to.zone === 'hand' ? 'back to Hand' : t.to.zone === 'exile' ? 'to Exile' : t.to.zone === 'library' ? 'to Library' : '';
        add(`${who(s, 'Lose', 'Loses')}|${to}`, t.name);
      } else if (t.from.zone === 'hand' && t.to.zone === 'graveyard') add(`${who(s, 'Discard', 'Discards')}|`, t.name);
      else if (t.from.zone === 'graveyard' && t.to.zone === 'exile') more.push(`${plain(t.name)} Exiled`);
      else if (t.to.zone === 'battlefield' && t.from.zone !== 'hand' && t.from.zone !== 'stack') arrived.set(t.to.seat ?? seat, [...(arrived.get(t.to.seat ?? seat) ?? []), t.name]);
    }
    if (t.kind === 'appear' && t.obj !== null && !skip.includes(t.obj) && t.to.zone === 'battlefield') {
      const s = t.to.seat ?? seat;
      arrived.set(s, [...(arrived.get(s) ?? []), t.name ?? 'a card']);
    }
    // A card turned up from a library or a hand, by the play itself: which one it was matters.
    if ((t.kind === 'appear' || (t.kind === 'move' && (t.from.zone === 'library' || t.from.zone === 'hand'))) && t.obj !== null && t.name && !skip.includes(t.obj) && t.to.zone === 'exile') more.push(`${plain(t.name)} Exiled`);
    if (t.kind === 'damage' && 'obj' in t.to) more.push(`${nameOf(next, t.to.obj)} Takes ${t.amount} Damage`);
    if (t.kind === 'counter' && 'obj' in t.on) more.push(`${nameOf(next, t.on.obj)}: ${counterText(t.counter, t.delta)}`);
  }
  for (const [k, names] of lost) {
    const [verb, to] = k.split('|');
    out.push(`${verb} ${counted(names)}${to ? ` ${to}` : ''}`);
  }
  for (const [s, names] of arrived) out.push(`${who(s, 'Get', 'Gets')} ${counted(names)}`);
  out.push(...more);
  // Past the turn's end, sizes change because effects wear off.
  if (next.turn === prev.turn && next.step !== 'cleanup') out.push(...sizes(prev, next));
  return out.length > MAX_CHANGES ? [...out.slice(0, MAX_CHANGES - 1), `${out.length - MAX_CHANGES + 1} More`] : out;
}

/** sizes is every creature that is bigger or smaller now with no counter to say so. */
function sizes(prev: View, next: View): string[] {
  const was = new Map(prev.players.flatMap((p) => p.battlefield.map((c) => [c.id, c] as const)));
  return next.players.flatMap((p) => p.battlefield).flatMap((c) => {
    const b = was.get(c.id);
    if (!b || !c.types.includes('Creature') || !b.types.includes('Creature') || (b.power === c.power && b.toughness === c.toughness)) return [];
    if (JSON.stringify(b.counters ?? {}) !== JSON.stringify(c.counters ?? {})) return [];
    return [`${plain(c.name)} Is ${c.power}/${c.toughness}`];
  });
}

function nameOf(view: View, obj: number): string {
  for (const p of view.players) for (const c of p.battlefield) if (c.id === obj) return plain(c.name);
  return 'A Creature';
}

/** targetsOf names what a spell or ability is aimed at. */
export function targetsOf(view: View, s: StackView, seat: number): string[] {
  return stackLinks(s).targets.map((end) => {
    if ('seat' in end) return end.seat === seat ? 'You' : 'Opponent';
    const at = placeOf(view, end.obj);
    const cards = at && at.zone !== 'stack' ? view.players.find((p) => p.seat === at.seat)?.[at.zone] : null;
    const name = cards?.find((c) => c.id === end.obj)?.name ?? view.stack.find((x) => x.id === end.obj)?.name ?? 'a card';
    return isTheirs(view, s, end) && at?.seat === seat ? `Your ${plain(name)}` : plain(name);
  });
}
