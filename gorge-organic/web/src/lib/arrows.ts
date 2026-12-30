import type { StackView, View } from '../protocol';
import { visibleHand } from './board';
import type { CardOptions } from './cardoptions';

export type End = { obj: number } | { seat: number };
export interface Arrow { from: End; to: End; kind: 'source' | 'target' | 'target-preview' | 'target-hover' | 'block'; /** a stack item's target belongs to another player than the item does */ theirs?: boolean }

/** Pending decisions name legal candidates but have not resolved a target
 * relationship yet. Expose those board anchors as proposed arrows; the DOM
 * layer remains responsible for silently dropping anchors not on screen. */
export function previewArrowsFor(options: CardOptions | null): Arrow[] {
  if (options === null || options.source === undefined) return [];
  const source = options.source;
  const out: Arrow[] = [];
  for (const obj of options.byObj.keys()) {
    if (obj === source) continue;
    out.push({ from: { obj: source }, to: { obj }, kind: 'target-preview' });
  }
  for (const seat of options.byPlayer.keys()) {
    out.push({ from: { obj: source }, to: { seat }, kind: 'target-preview' });
  }
  return out;
}

export type Zone = 'battlefield' | 'stack' | 'hand' | 'graveyard' | 'exile';
/** Where a card is and whose zone that is; null when it has left every zone this viewer can see. */
export function placeOf(view: View, obj: number): { zone: Zone; seat: number } | null {
  const onStack = view.stack.find((s) => s.id === obj);
  if (onStack) return { zone: 'stack', seat: onStack.controller };
  for (const p of view.players) {
    const zones: [Zone, { id: number }[]][] = [['battlefield', p.battlefield], ['hand', visibleHand(p) ?? []], ['graveyard', p.graveyard], ['exile', p.exile]];
    for (const [zone, cards] of zones) if (cards.some((c) => c.id === obj)) return { zone, seat: p.seat };
  }
  return null;
}

/** A stack item's source and targets. A spell is its own source, so it has none to point at. */
export function stackLinks(s: StackView): { source: End | null; targets: End[] } {
  const targets: End[] = [];
  const seen = new Set<string>();
  for (const t of s.targets) {
    const end: End | null = t.is_player ? { seat: t.player } : t.obj !== undefined ? { obj: t.obj } : null;
    if (end === null || seen.has(JSON.stringify(end))) continue;
    seen.add(JSON.stringify(end));
    targets.push(end);
  }
  return { source: s.kind !== 'spell' && s.source !== undefined && s.source !== s.id ? { obj: s.source } : null, targets };
}

/** Whether a stack item's target is another player's: that player, or something in a zone or under the control of theirs. */
export function isTheirs(view: View, s: StackView, target: End): boolean {
  const seat = 'seat' in target ? target.seat : placeOf(view, target.obj)?.seat;
  return seat !== undefined && seat !== s.controller;
}

/** The lines to a stack item's targets. */
function targetArrows(view: View, s: StackView): Arrow[] {
  return stackLinks(s).targets.map((to) => ({ from: { obj: s.id }, to, kind: 'target', ...(isTheirs(view, s, to) ? { theirs: true } : {}) }));
}

/**
 * nextLinks are the lines nobody has to ask for, for the item that resolves
 * next: from the permanent an ability came from to that ability, and on to
 * each of its targets. A spell, or an ability whose source is not on the
 * battlefield, has only its targets.
 */
export function nextLinks(view: View): Arrow[] {
  const next = view.stack.at(-1);
  if (!next) return [];
  const { source } = stackLinks(next);
  const onBoard = source !== null && 'obj' in source && placeOf(view, source.obj)?.zone === 'battlefield';
  return [...(onBoard ? [{ from: source, to: { obj: next.id }, kind: 'source' } satisfies Arrow] : []), ...targetArrows(view, next)];
}

/**
 * arrowsFor reads relationships the server already resolved; it decides
 * nothing about legality. Declared blocks are always drawn; attacks are
 * lib/attacktrails.ts.
 * A stack item's targets are drawn for `stackTargets`: every item ('all',
 * the historic behaviour), only the item with that id (the table passes the
 * HOVERED stack item: arrows only for the pending
 * decision, the hovered stack item or declared blocks, never XMage's
 * spaghetti), or none (null).
 */
export function arrowsFor(view: View, stackTargets: 'all' | number | null = 'all'): Arrow[] {
  const out: Arrow[] = [];
  for (const s of view.stack) {
    if (stackTargets !== 'all' && stackTargets !== s.id) continue;
    const { source } = stackLinks(s);
    if (source && stackTargets !== 'all') out.push({ from: source, to: { obj: s.id }, kind: 'source' });
    out.push(...targetArrows(view, s));
  }
  for (const p of view.players) {
    for (const c of [...p.battlefield].sort((a, b) => a.id - b.id)) {
      for (const b of c.blocked_by ?? []) out.push({ from: { obj: b }, to: { obj: c.id }, kind: 'block' });
    }
  }
  return out;
}

/**
 * hoverArrowFor is the prompt dock's one hover arrow
 * (arrows are drawn for the pending decision, and a hovered option draws its
 * own): from the hovered option's own start (a blocker, an attacker) or else
 * the decision's source, to what it points at. Null when nothing is hovered
 * or the arrow has no start.
 */
export function hoverArrowFor(options: CardOptions | null, link: { from: End | null; to: End } | null): Arrow | null {
  if (link === null) return null;
  const from = link.from ?? (options?.source !== undefined && options.source !== 0 ? { obj: options.source } : null);
  if (from === null) return null;
  return { from, to: link.to, kind: 'target-hover' };
}
