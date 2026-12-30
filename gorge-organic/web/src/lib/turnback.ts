import type { EventBody, TurnChance } from '../protocol';

/** A turn of the person's to go back to: its number, and the event whose board opens it. */
export interface TurnStop { turn: number; seq: number }

/**
 * turnStops are the turns a seat took, first to last. A turn opens at its first main phase, with the turn's card drawn: the board the first
 * play was made on. A turn the game ended before that opens at its beginning.
 */
export function turnStops(events: readonly EventBody[], seat: number): TurnStop[] {
  const out: TurnStop[] = [];
  let open: TurnStop | null = null; // the turn whose main phase is still to come
  for (const { event: e } of events) {
    if (e.kind === 'turn') {
      open = null;
      if (e.player !== seat) continue;
      open = { turn: e.amount ?? out.length + 1, seq: e.seq };
      out.push(open);
    } else if (open && e.kind === 'step' && e.step === 'main1') {
      open.seq = e.seq;
      open = null;
    }
  }
  return out;
}

/** Falls smaller than this are within the count's own error. */
const FALL = 0.1;

/** worstTurn is the turn after which the win chance fell the most by the person's next turn (or the lost game's end), or null while turns are uncounted.
 * counted: no more are to come; a turn in which the person had no choice has none. */
export function worstTurn(stops: readonly TurnStop[], chances: readonly TurnChance[], counted: boolean): number | null {
  const win = new Map(chances.map((c) => [c.turn, c.win]));
  let worst: number | null = null;
  let most = FALL;
  if (!counted && stops.some((s) => !win.has(s.turn))) return null;
  const known = stops.filter((s) => win.has(s.turn));
  known.forEach(({ turn }, i) => {
    const fall = win.get(turn)! - (i + 1 < known.length ? win.get(known[i + 1].turn)! : 0);
    if (fall > most) [most, worst] = [fall, turn];
  });
  return worst;
}
