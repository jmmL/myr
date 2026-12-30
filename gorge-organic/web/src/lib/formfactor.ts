/**
 * formfactor is the ONE answer to "what kind of screen is this":
 *
 *  - 'short': a phone on its side. Height is the scarce thing (about 340 to
 *    400 px), so the seats, the turn and the action button move into a side
 *    column and the board and the hand get the full height;
 *  - 'phone': a phone held upright. Width is the scarce thing;
 *  - 'desk': everything else, the layout the profiles describe.
 *
 * It reads the window, not the board: a phone's side rail is always a sheet,
 * so the two are the same there, and the CSS can key on the same word
 * (html[data-form], written by formfactor.svelte.ts).
 */
export type Form = 'desk' | 'phone' | 'short';

export const PHONE_MAX_W = 640;
export const SHORT_MAX_H = 500;
export const SHORT_MIN_W = 560;

export function formOf(w: number, h: number): Form {
  if (h > 0 && h <= SHORT_MAX_H && w >= SHORT_MIN_W) return 'short';
  if (w > 0 && w <= PHONE_MAX_W) return 'phone';
  return 'desk';
}
