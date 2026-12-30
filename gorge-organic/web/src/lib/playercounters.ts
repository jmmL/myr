import type { PlayerView } from '../protocol';

export interface PlayerCounter {
  /** the wire's kind: "ENERGY", "POISON", "Experience", "RAD" */
  kind: string;
  n: number;
  /** the word a player reads: "energy" */
  word: string;
  /** one or two characters for the disc */
  mark: string;
}

const KNOWN: Record<string, { word: string; mark: string }> = {
  ENERGY: { word: 'energy', mark: 'E' },
  POISON: { word: 'poison', mark: '☠' },
  EXPERIENCE: { word: 'experience', mark: 'XP' },
  RAD: { word: 'rad', mark: '☢' },
};

/**
 * playerCounters lists the counters a player has, energy first and then by
 * name, so the order never depends on the wire's map. A kind this list does
 * not know is still shown, by its own name. Zero is no counter.
 */
export function playerCounters(p: PlayerView): PlayerCounter[] {
  const rank = (k: string) => (k.toUpperCase() === 'ENERGY' ? 0 : 1);
  return Object.entries(p.counters ?? {})
    .filter(([, n]) => n > 0)
    .map(([kind, n]) => {
      const known = KNOWN[kind.toUpperCase()];
      return { kind, n, word: known?.word ?? kind.toLowerCase(), mark: known?.mark ?? kind.slice(0, 2).toUpperCase() };
    })
    .sort((a, b) => rank(a.kind) - rank(b.kind) || (a.word < b.word ? -1 : 1));
}

/** ptOf reads a power/toughness counter's kind (P1P1, M1M1, P2P0) as its signed pair. */
function ptOf(kind: string): { p: string; t: string } | null {
  const m = /^([PM])(\d+)([PM])(\d+)$/.exec(kind);
  return m ? { p: (m[1] === 'P' ? '+' : '−') + m[2], t: (m[3] === 'P' ? '+' : '−') + m[4] } : null;
}

/** changesPT is a +1/+1 or -1/-1 counter: a creature's tile shows those in its power and toughness. */
export const changesPT = (kind: string): boolean => kind === 'P1P1' || kind === 'M1M1';

/** counterMark is a permanent's counters on its tile: "+1/+1", "+1/+1 ×2", "stun", "charge ×3". */
export function counterMark(kind: string, n: number): string {
  const pt = ptOf(kind);
  return (pt ? `${pt.p}/${pt.t}` : kind.toLowerCase()) + (n > 1 ? ` ×${n}` : '');
}

/** counterTitle says the same in words: "2 +1/+1 counters". */
export function counterTitle(kind: string, n: number): string {
  return `${n} ${counterMark(kind, 1)} counter${n === 1 ? '' : 's'}`;
}
