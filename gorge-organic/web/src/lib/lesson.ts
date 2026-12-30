import type { LessonLines, LessonStep, View } from '../protocol';

/** percent never says 0% or 100% of a game still going. */
export function percent(win: number, over = false): string {
  const p = Math.round(win * 100);
  return over ? `${p}%` : `${Math.min(99, Math.max(1, p))}%`;
}

const plain = (s: string) => s.replaceAll(' Token', '');

/** lost is what each player's side of the board had in `before` and has no more in `after`, by seat. */
function lost(before: View, after: View): Map<number, string[]> {
  const out = new Map<number, string[]>();
  for (const p of before.players) {
    const now = new Set(after.players.flatMap((q) => q.battlefield.map((c) => c.id)));
    const gone = p.battlefield.filter((c) => !now.has(c.id)).map((c) => plain(c.name));
    if (gone.length > 0) out.set(p.seat, gone);
  }
  return out;
}

/** sayStep is a step in words: the play, the choices made for it, and what left the board that they do not mention. */
export function sayStep(steps: LessonStep[], i: number, viewer: number): { play: string; more: string[] } {
  const step = steps[i];
  if (step.say.length === 0) return { play: `Turn ${step.view.turn}`, more: [] };
  const [play, ...choices] = step.say.map(plain);
  const more = play === 'Attack' && choices.length > 0 ? [choices.join(', ')] : [...choices];
  // A sacrifice is said already, and a card that goes as its own play (Chthonian Nightmare, back to the hand) is no loss.
  const said = new Set([play, ...choices.filter((c) => c.startsWith('Sacrifice ')).map((c) => c.slice('Sacrifice '.length))]);
  for (const [seat, names] of lost(steps[i - 1].view, step.view)) {
    const rest = names.filter((n) => !said.has(n));
    if (rest.length > 0) more.push(`${seat === viewer ? 'You Lose' : 'Bot Loses'} ${rest.join(', ')}`);
  }
  return { play, more };
}

/** stillLost is said where the better line ends lost: its chance is over many deals of the unseen cards, and the game shown has the real ones. */
export function stillLost(lesson: LessonLines, viewer: number): string | null {
  const end = lesson.best.at(-1)?.view;
  if (!end?.over || end.draw || end.winner === viewer) return null;
  return `Lost with these cards, but over many deals this line wins ${percent(lesson.best_win)} and yours ${percent(lesson.own_win)}.`;
}

/** A place in a lesson: a step of what was played, or of the better line. */
export interface LessonPlace { line: 'own' | 'best'; at: number }

/** stepBy goes one step on or back. What was played comes first, and the better line after its end. */
export function stepBy(lesson: LessonLines, { line, at }: LessonPlace, by: 1 | -1): LessonPlace {
  const to = at + by;
  if (to >= 0 && to < lesson[line].length) return { line, at: to };
  if (to < 0) return line === 'best' ? { line: 'own', at: lesson.own.length - 1 } : { line, at };
  return line === 'own' ? { line: 'best', at: 0 } : { line, at };
}
