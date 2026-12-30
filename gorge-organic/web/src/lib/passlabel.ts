import type { View } from '../protocol';
import { STEPS } from './autopilot';
import { stepFullName } from './phases';

/**
 * passlabel is what the one primary action button says: it
 * NAMES what passing does, in few words ("Rhystic Study resolves" when the
 * stack holds something, "to Declare Attackers" otherwise, "to the next turn" at the
 * end of a turn), and becomes "Waiting" while a prompt needs an answer or
 * another seat has priority. It reads the view only; it decides nothing.
 */

export interface ActionLabel {
  /** the big word: Pass, or Waiting */
  title: string;
  /** what it does, or why it is waiting */
  sub: string;
  /** whether pressing it would pass */
  passes: boolean;
}

export interface PassLabelInput {
  view: View;
  /** the seat's pass option is live (a priority window this seat may pass) */
  passAvailable: boolean;
  /** a decision for this seat is waiting that pass cannot answer */
  prompt: boolean;
  /** the name of the seat the table is waiting on, when it is not this one */
  waitingOn: string | null;
  /** the page has lost its line to the game and is trying again */
  lost?: boolean;
}

/** nextStep is the wire step after `step`, or null at the end of the turn (or for an unknown step). */
export function nextStep(step: string): string | null {
  const order: readonly string[] = STEPS;
  const i = order.indexOf(step);
  if (i < 0 || i >= order.length - 1) return null;
  const next = order[i + 1];
  return next === 'cleanup' ? null : next;
}

/** passStep is the step passing now leads to, or null when passing resolves something, ends the turn, or is not possible. */
export function passStep(view: View, passAvailable: boolean): string | null {
  return passAvailable && view.stack.length === 0 ? nextStep(view.step) : null;
}

export function passLabel(i: PassLabelInput): ActionLabel {
  if (i.passAvailable) {
    const top = i.view.stack.length > 0 ? i.view.stack[i.view.stack.length - 1] : null;
    // Both players can have the same card on the stack, so theirs says so.
    const owner = top !== null && top.controller !== i.view.viewer ? "Opponent's " : '';
    if (top !== null) return { title: 'Pass', sub: `${owner}${top.card?.name ?? top.name ?? 'The top of the stack'} resolves`, passes: true };
    const next = nextStep(i.view.step);
    return { title: 'Pass', sub: next === null ? 'to the next turn' : `to ${stepFullName(next).replace(/ (?!of )([a-z])/g, (_, c: string) => ` ${c.toUpperCase()}`)}`, passes: true };
  }
  if (i.lost) return { title: 'Reconnecting', sub: 'to the game', passes: false };
  if (i.prompt) return { title: 'Waiting', sub: 'for your choice', passes: false };
  if (i.view.over) return { title: 'Game over', sub: '', passes: false };
  if (i.view.players.length === 2) return { title: 'Waiting', sub: 'for opponent', passes: false };
  return { title: 'Waiting', sub: `for ${i.waitingOn ?? 'the others'}`, passes: false };
}
