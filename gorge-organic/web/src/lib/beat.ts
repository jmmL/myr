import type { StackView, View } from '../protocol';
import type { Play } from './plays.svelte';
import { stackYieldKey } from './yields';

/**
 * beat is how long the page waits before a pass it makes for the player, so
 * that what the opponent just did can be read first. The server never waits:
 * a play the player cannot answer used to be passed after 0.4 s (an attack
 * after 0.2 s) and was gone before it could be read.
 *
 * The wait follows what there is to read: a play's own words, less for one
 * already seen this game, and only once for each play. It is only ever a
 * delay of a pass the machine had decided on, and Pass ends it.
 */
export type ShowPlays = 'off' | 'quick' | 'normal' | 'slow';
export const SHOW_PLAYS: readonly ShowPlays[] = ['off', 'quick', 'normal', 'slow'];

const SCALE: Record<Exclude<ShowPlays, 'off'>, number> = { quick: 0.5, normal: 1, slow: 1.75 };

/** ms at 'normal'. */
const FIRST = 1200;
const PER_CHAR = 16;
const TARGETS = 300;
const PLAY_MAX = 4000;
const AGAIN = 1200;
const ALL_MAX = 7000;
/** a spell's card is on its way from the hand first, and hides the words until it lands (motion TIMINGS.normal.flight) */
const FLIGHT = 450;
/** a land played: a name and a picture; more where it did not come from the hand, which is news */
const LAND = 900;
const LAND_ELSEWHERE = 1500;
const ATTACK = 1200;
/** untapped creatures of the player's: the question who blocks is about to hold the attack on screen */
const ATTACK_ASKED = 500;
/** long enough for a number to float off a life total (motion TIMINGS.normal.float) */
const RESULT = 900;

export interface Beat {
  ms: number;
  /** the opponent's plays that are new to the player, next to resolve first */
  plays: StackView[];
  /** the lands they have played, which never use the stack */
  lands: Play[];
}

const NONE: Beat = { ms: 0, plays: [], lands: [] };

/** What a play says, whichever copy of the card it is. */
const words = (s: StackView) => `${s.name}|${s.text}`;

export class Beats {
  /** ids on the stack the player has had their time with; a card cast again comes back under its own id */
  private shown = new Set<number>();
  private read = new Set<string>();
  private attack: string | null = null;
  private last: View | null = null;
  /** the newest of RecentPlays the player has had their time with */
  private upTo = 0;

  reset(): void {
    this.shown.clear();
    this.read.clear();
    this.attack = null;
    this.last = null;
  }

  /** next is the wait this window deserves. It changes nothing: `done` does, once the window is answered. */
  next(view: View, seat: number, speed: ShowPlays, yields: ReadonlySet<string>, recent: readonly Play[] = []): Beat {
    if (speed === 'off') return NONE;
    const plays = view.stack.filter((s) => s.controller !== seat && !this.shown.has(s.id) && !yields.has(stackYieldKey(s))).reverse();
    const heard = new Set(this.read);
    let ms = 0;
    for (const s of plays) {
      ms += heard.has(words(s)) ? AGAIN : Math.min(PLAY_MAX, FIRST + PER_CHAR * s.text.length + (s.targets.length > 0 ? TARGETS : 0));
      heard.add(words(s));
    }
    const lands = recent.filter((p) => p.kind === 'Land' && p.key > this.upTo);
    for (const p of lands) ms += p.from === null ? LAND : LAND_ELSEWHERE;
    ms = Math.min(ms, ALL_MAX) + (plays.some((s) => s.kind === 'spell') ? FLIGHT : 0);
    if (plays.length === 0 && view.stack.length === 0) ms = Math.max(ms, this.board(view, seat));
    return { ms: Math.round(ms * SCALE[speed]), plays, lands };
  }

  /** done records that the player has seen `view`: they answered it, or its time was up. */
  done(view: View, seat: number, recent: readonly Play[] = []): void {
    this.upTo = Math.max(this.upTo, recent.at(-1)?.key ?? 0);
    for (const s of view.stack) {
      if (s.controller !== seat) this.read.add(words(s));
    }
    this.shown = new Set(view.stack.map((s) => s.id));
    const a = attackOn(view, seat);
    if (a !== null) this.attack = a;
    this.last = view;
  }

  /** What there is to see with nothing on the stack: an attack, or what the player has just lost. */
  private board(view: View, seat: number): number {
    const a = attackOn(view, seat);
    if (a !== null && a !== this.attack) return own(view, seat)?.battlefield.some((c) => !c.tapped && c.types.includes('Creature')) ? ATTACK_ASKED : ATTACK;
    const before = own(this.last, seat);
    const now = own(view, seat);
    if (!before || !now) return 0;
    const here = new Set(now.battlefield.map((c) => c.id));
    // Creatures only: a Treasure or a land the player spent is no news to them.
    return now.life < before.life || before.battlefield.some((c) => c.types.includes('Creature') && !here.has(c.id)) ? RESULT : 0;
  }
}

const own = (view: View | null, seat: number) => view?.players.find((p) => p.seat === seat);

/** attackOn names an attack on the player that has just been declared, or is null. */
function attackOn(view: View, seat: number): string | null {
  if (view.step !== 'declare-attackers' || view.active === seat) return null;
  const ids = view.players.flatMap((p) => (p.seat === seat ? [] : (p.battlefield ?? []).filter((c) => c.attacking).map((c) => c.id)));
  return ids.length > 0 ? `${view.turn}:${ids.join()}` : null;
}
