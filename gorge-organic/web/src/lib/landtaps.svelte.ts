import type { Decision, Option } from '../protocol';
import { tapsByObj } from './manualmana';

/**
 * landtaps is the table-wide state for tapping lands by hand on the board, on
 * a server that otherwise pays for everything (SeatPanelState.tapsByClick).
 * A click on a land of yours floats its mana, and while a cast is being paid
 * for (Decision.mana_payment), or an ability asks for a cost ("You may pay
 * {R}", ward), it pays with it. The taps wear no badge, since
 * they are on offer in almost every window. Table.svelte installs the current
 * decision's taps; CardTile and CardStack forward clicks and read the outline.
 */
class LandTaps {
  taps = $state.raw<Map<number, Option[]>>(new Map());
  /** a cast, or a cost the decision asks for, is being paid for: the usable sources are outlined */
  paying = $state(false);
  /** the source whose kinds of mana are being chosen between, on its own picker */
  choosing = $state<number | null>(null);
  private post: ((index: number) => void) | null = null;

  install(d: Decision | null, post: (index: number) => void): void {
    this.taps = tapsByObj(d);
    this.paying = d?.mana_payment != null || (d !== null && d.kind !== 'priority' && this.taps.size > 0);
    this.choosing = null;
    this.post = post;
  }

  clear(): void {
    this.taps = new Map();
    this.paying = false;
    this.choosing = null;
    this.post = null;
  }

  usable(ids: readonly number[]): boolean {
    return this.paying && ids.some((id) => this.taps.has(id));
  }

  /** click taps the first of ids that can be tapped, or asks which mana when it makes several kinds. False when none can. */
  click(ids: readonly number[]): boolean {
    const id = ids.find((i) => this.taps.has(i));
    if (id === undefined || this.post === null) return false;
    const options = this.taps.get(id) ?? [];
    if (options.length === 1) this.post(options[0].index);
    else this.choosing = id;
    return true;
  }
}

export const landTaps = new LandTaps();
