import type { CardView, View } from '../protocol';
import type { CardOptions } from './cardoptions';
import type { End } from './arrows';
import { pickedCombatPairs } from './prompts/combat';

/** What one or more creatures attack together, declared or picked but not yet confirmed. */
export interface Attack {
  /** the player, or the planeswalker or battle */
  to: End;
  attackers: { obj: number; /** something blocks it, so it does not reach what it attacks */ blocked: boolean }[];
  /** the printed-and-changed power of the attackers nothing blocks */
  power: number;
}

/**
 * attacks groups this combat's attackers by what they attack. An attacker
 * whose planeswalker or battle has left the battlefield attacks nothing any
 * more (CR 506.4c) and is left out.
 */
export function attacks(view: View, options: CardOptions | null = null): Attack[] {
  const board = new Map<number, CardView>(view.players.flatMap((p) => p.battlefield).map((c) => [c.id, c]));
  const d = view.decision;
  const picked = d && options && (d.kind === 'attackers' || d.kind === 'blockers') ? pickedCombatPairs(d, options.picked) : { attacks: [], blocks: [] };
  const blocked = new Set(picked.blocks.map((b) => b.to));
  const found: { card: CardView; to: End }[] = [];
  for (const c of board.values()) {
    if (!c.attacking || c.attacking_player === undefined || c.attacking_player === null) continue;
    found.push({ card: c, to: c.attacked_permanent ? { obj: c.attacked_permanent } : { seat: c.attacking_player } });
  }
  for (const a of picked.attacks) {
    const card = board.get(a.obj);
    if (card && !card.attacking) found.push({ card, to: a.battle ? { obj: a.battle } : { seat: a.seat } });
  }
  const out = new Map<string, Attack>();
  for (const { card, to } of found.sort((a, b) => a.card.id - b.card.id)) {
    if ('obj' in to && !board.has(to.obj)) continue;
    const key = JSON.stringify(to);
    const group = out.get(key) ?? { to, attackers: [], power: 0 };
    const stopped = card.blocked === true || (card.blocked_by?.length ?? 0) > 0 || blocked.has(card.id);
    group.attackers.push({ obj: card.id, blocked: stopped });
    if (!stopped) group.power += Math.max(0, card.power);
    out.set(key, group);
  }
  return [...out.values()];
}

export type Point = [number, number];
export interface Box { left: number; right: number; top: number; bottom: number }
/** One attack on the board: a path from every attacker, all meeting at `join`, and one path on from there. */
export interface Trail {
  /** the paths of the attackers, each to the meeting point, or to the target when there is only one */
  limbs: { path: Point[]; blocked: boolean }[];
  /** from the meeting point to the target; empty with one attacker */
  trunk: Point[];
  /** where the stream meets its target */
  end: Point;
}

const middle = (b: Box): Point => [(b.left + b.right) / 2, (b.top + b.bottom) / 2];
/** how near to the attackers, and to the target, their trails may meet, px */
const CLEAR = 40;

function curve(a: Point, b: Point, c: Point, d: Point, steps = 40): Point[] {
  return Array.from({ length: steps + 1 }, (_, i) => {
    const u = i / steps;
    const v = 1 - u;
    const at = (k: 0 | 1) => v * v * v * a[k] + 3 * v * v * u * b[k] + 3 * v * u * u * c[k] + u * u * u * d[k];
    return [at(0), at(1)] as Point;
  });
}

/**
 * trail lays out one attack. The trails run apart as far as the middle of the
 * board (`midY`), so each attacker's own can be followed, and only there join.
 * Where the middle is not between the two sides, or is right beside one, they
 * meet as near to it as leaves room at both ends.
 */
export function trail(attackers: { box: Box; blocked: boolean }[], target: Box, midY: number): Trail {
  const from = attackers.map((a) => middle(a.box));
  const x = from.reduce((s, p) => s + p[0], 0) / from.length;
  const y = from.reduce((s, p) => s + p[1], 0) / from.length;
  const up = middle(target)[1] < y;
  const dir = up ? -1 : 1;
  const end: Point = [middle(target)[0], up ? target.bottom : target.top];
  const front = up ? Math.min(...attackers.map((a) => a.box.top)) : Math.max(...attackers.map((a) => a.box.bottom));
  if (attackers.length === 1) {
    const [s] = from;
    const far = end[1] - s[1];
    return { limbs: [{ path: curve(s, [s[0], s[1] + far * 0.45], [end[0], end[1] - far * 0.4], end), blocked: attackers[0].blocked }], trunk: [], end };
  }
  const near = front + dir * CLEAR;
  const last = end[1] - dir * CLEAR;
  const room = (last - near) * dir > 0;
  const joinY = room ? (up ? Math.max(last, Math.min(near, midY)) : Math.min(last, Math.max(near, midY))) : (front + end[1]) / 2;
  const join: Point = [x + (end[0] - x) * 0.4, joinY];
  const lead = end[1] - joinY;
  return {
    limbs: attackers.map((a, i) => {
      const s = from[i];
      return { path: curve(s, [s[0], s[1] + (joinY - s[1]) * 0.6], [join[0] - (end[0] - join[0]) * 0.15, joinY - (joinY - s[1]) * 0.35], join), blocked: a.blocked };
    }),
    trunk: curve(join, [join[0] + (end[0] - join[0]) * 0.15, joinY + lead * 0.35], [end[0], end[1] - lead * 0.4], end),
    end,
  };
}

/** One spark of a trail: how far along it is, how far beside it, and how bright, at a time in seconds. */
export interface Ember { at: number; beside: number; size: number; glow: number }
export function embers(count: number, seed: number, time: number): Ember[] {
  let s = seed * 97 + 13;
  const next = () => (s = (s * 16807) % 2147483647) / 2147483647;
  return Array.from({ length: count }, () => {
    const start = next();
    const pace = 0.26 + next() * 0.12;
    const at = (start + time * pace) % 1;
    const side = next() - 0.5;
    const phase = next();
    return { at, beside: side * (1 - at * 0.75) + Math.sin((at * 3 + phase) * Math.PI * 2) * 0.08, size: 0.8 + next() * 1.4, glow: Math.sin(at * Math.PI) };
  });
}
