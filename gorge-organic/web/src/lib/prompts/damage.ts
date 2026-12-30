import type { CardView, DamageDivision, Decision, View } from '../../protocol';
import { findCardAnywhere } from '../board';
import { declaredCombatTags } from './combat';

/**
 * damage.ts is the pure half of the combat damage prompt (DamagePrompt): one
 * creature's damage divided among the creatures it fights. The engine offers
 * every legal split as an option and says what each deals
 * (Decision.damage_division), so the player sets one number per creature and
 * the answer is the option with those numbers. A split the engine did not
 * offer has no option and cannot be sent.
 *
 * With too many splits to list the division is open: its one option is the
 * engine's own assignment, the numbers themselves are the answer, and
 * isLegal holds them to the rule the engine checks them by.
 */

/** Shares is the damage given to each recipient, in the division's order. */
export type Shares = readonly number[];

type DamageAsk = Decision & { damage_division: DamageDivision };

/** isDamageDivision reports a combat damage division the prompt can show whole. */
export function isDamageDivision(d: Decision): d is DamageAsk {
  const div = d.damage_division;
  return !!div && d.min === 1 && d.max === 1 && div.recipients.length > 0 && div.splits.length === d.options.length;
}

const sum = (shares: Shares): number => shares.reduce((a, b) => a + b, 0);

/** left is the damage no creature has been given: it tramples over, or is still to assign. */
export function left(div: DamageDivision, shares: Shares): number {
  return div.total - sum(shares);
}

/** isLethal reports that recipient i has at least lethal damage. */
export function isLethal(div: DamageDivision, shares: Shares, i: number): boolean {
  return shares[i] >= div.recipients[i].lethal;
}

/** isLegal reports shares the engine takes: all the damage is assigned, or the rest tramples over past lethal to every recipient. */
export function isLegal(div: DamageDivision, shares: Shares): boolean {
  if (!div.open) return splitAt(div, shares) >= 0;
  const n = left(div, shares);
  return shares.every((x) => x >= 0) && (n === 0 || (n > 0 && !!div.trample && shares.every((_, i) => isLethal(div, shares, i))));
}

/** splitAt is the place of these shares among the offered splits, -1 when they are not one of them. */
export function splitAt(div: DamageDivision, shares: Shares): number {
  return div.splits.findIndex((s) => s.length === shares.length && s.every((n, i) => n === shares[i]));
}

/** step moves one point onto (+1) or off (-1) recipient i; unchanged when there is none to move. */
export function step(div: DamageDivision, shares: Shares, i: number, delta: 1 | -1): Shares {
  if (delta === 1 ? left(div, shares) <= 0 : shares[i] <= 0) return shares;
  return shares.map((n, j) => (j === i ? n + delta : n));
}

/** giveRest puts all the damage left on recipient i. */
export function giveRest(div: DamageDivision, shares: Shares, i: number): Shares {
  const n = left(div, shares);
  return n <= 0 ? shares : shares.map((have, j) => (j === i ? have + n : have));
}

/**
 * giveLethal raises recipient i to lethal damage. It spends what is left
 * first, then takes from the others what does them least good: damage beyond
 * lethal, then damage short of lethal, and only then a lethal share, always
 * from the bottom row up.
 */
export function giveLethal(div: DamageDivision, shares: Shares, i: number): Shares {
  let need = Math.min(div.recipients[i].lethal, div.total) - shares[i];
  if (need <= 0) return shares;
  const out = [...shares];
  const spare = Math.min(need, Math.max(left(div, shares), 0));
  out[i] += spare;
  need -= spare;
  const takeable = [
    (j: number) => Math.max(out[j] - div.recipients[j].lethal, 0),
    (j: number) => (out[j] < div.recipients[j].lethal ? out[j] : 0),
    (j: number) => out[j],
  ];
  for (const of of takeable) {
    for (let j = out.length - 1; j >= 0 && need > 0; j--) {
      if (j === i) continue;
      const n = Math.min(of(j), need);
      out[j] -= n;
      out[i] += n;
      need -= n;
    }
  }
  return out;
}

const indestructible = (c: CardView | null): boolean => (c?.keywords ?? []).some((k) => /^indestructible$/i.test(k));

/** MOST_CHOSEN bounds the kill choices tried for an open division: 2^12 sets of creatures. */
const MOST_CHOSEN = 12;

/**
 * openings is the splits suggest picks from: the offered ones, or for an open
 * division each set of creatures the damage can kill, with what is left
 * trampling over or on one of the others.
 */
function openings(div: DamageDivision): Shares[] {
  const n = div.recipients.length;
  if (!div.open || n > MOST_CHOSEN) return div.splits;
  const out: Shares[] = [];
  for (let set = 0; set < 1 << n; set++) {
    const kill = div.recipients.map((r, i) => (set & (1 << i) ? r.lethal : 0));
    const spare = left(div, kill);
    if (spare < 0) continue;
    if (isLegal(div, kill)) out.push(kill);
    if (spare > 0) for (let j = 0; j < n; j++) out.push(giveRest(div, kill, j));
  }
  return out;
}

/**
 * suggest is the split the prompt opens with: the legal split that kills the
 * most power and toughness, then the most creatures, then tramples over the
 * most, then does the most towards killing a survivor. An indestructible
 * creature counts as no kill.
 */
export function suggest(d: DamageAsk, view: View): Shares {
  const div = d.damage_division;
  const cards = div.recipients.map((r) => findCardAnywhere(view, r.obj));
  const score = (s: Shares): number[] => {
    let worth = 0;
    let kills = 0;
    let closest = 0;
    s.forEach((n, i) => {
      const c = cards[i];
      const need = div.recipients[i].lethal;
      if (indestructible(c)) return;
      if (n >= need) {
        worth += Math.max(c?.power ?? 0, 0) + Math.max(c?.toughness ?? 0, 0);
        kills += 1;
      } else closest = Math.max(closest, n / need);
    });
    return [worth, kills, left(div, s), closest];
  };
  const from = openings(div);
  let best = from[0];
  let bestScore = score(best);
  for (const s of from.slice(1)) {
    const sc = score(s);
    const at = sc.findIndex((x, i) => x !== bestScore[i]);
    if (at >= 0 && sc[at] > bestScore[at]) [best, bestScore] = [s, sc];
  }
  return best;
}

/**
 * marks is what each recipient wears besides its name. An attacker keeps the
 * letter its declared block has on the board (combat.declaredCombatTags);
 * other creatures that share a name are numbered by row, because a letter
 * always means an attacker. Null where the name is enough.
 */
export function marks(div: DamageDivision, view: View): (string | null)[] {
  const tags = declaredCombatTags(view);
  const names = div.recipients.map((r) => findCardAnywhere(view, r.obj)?.name ?? null);
  let next = 0;
  return div.recipients.map((r, i) => {
    const tag = tags.get(r.obj);
    if (tag?.role === 'attacker') return tag.letter;
    return names.filter((m) => m === names[i]).length > 1 ? `#${++next}` : null;
  });
}

/** tints is the colour of the block each recipient is in, as on the board; null while the board colours none. */
export function tints(div: DamageDivision, view: View): (string | null)[] {
  const tags = declaredCombatTags(view);
  return div.recipients.map((r) => {
    const tag = tags.get(r.obj);
    return tag ? `var(--block-${tag.tint})` : null;
  });
}

/** defenderName is who a trampling creature's extra damage goes to; null when what it attacked has left. */
export function defenderName(div: DamageDivision, view: View): string | null {
  if (div.defender_gone) return null;
  if (div.defender_obj) {
    return view.players.flatMap((p) => p.battlefield).find((c) => c.id === div.defender_obj)?.name ?? null;
  }
  if (div.defender_player === view.viewer) return 'you';
  return view.players.find((p) => p.seat === div.defender_player)?.name ?? 'the player';
}

/** damageStatus is the footer's line: where the damage left goes, or why the split cannot be sent. */
export function damageStatus(div: DamageDivision, shares: Shares, view: View): string {
  const n = left(div, shares);
  if (n === 0) return 'All assigned';
  if (!div.trample) return `${n} left to assign`;
  if (!isLegal(div, shares)) return `${n} left to assign, or give every blocker lethal to trample over`;
  const to = defenderName(div, view);
  return to === null ? `${n} left over (what it attacked is gone)` : `${n} tramples over to ${to}`;
}

/** damageWords is the prompt's title and plain line. */
export function damageWords(d: Decision, view: View): { title: string; plain: string } {
  const div = d.damage_division;
  if (!div) return { title: d.prompt, plain: '' };
  const source = d.source === undefined ? null : findCardAnywhere(view, d.source);
  const n = div.recipients.length;
  const who = source?.name ?? 'This creature';
  const tag = source ? declaredCombatTags(view).get(source.id) : undefined;
  const whose = tag?.role === 'attacker' ? `${tag.letter}'s ` : '';
  const fight = source && !source.attacking ? `${who} blocks ${n} attackers.` : `${who} is blocked by ${n === 1 ? 'one creature' : `${n} creatures`}.`;
  return {
    title: `Assign ${whose}${div.total} ${div.first_strike ? 'first-strike ' : ''}damage`,
    plain: `${fight}${div.trample ? ' Extra damage tramples over.' : ''}`,
  };
}
