import type { PaymentAction } from '../protocol';

/**
 * Tracks the battlefield permanent IDs that the hovered hand card's auto-pay
 * mana plan intends to tap, so CardTile can gently highlight them on hover.
 */
class AutoPayPreview {
  ids = $state<ReadonlySet<number>>(new Set());
  /** what auto-pay would tap for the cast now being paid for by hand */
  rest = $state<ReadonlySet<number>>(new Set());

  set(list: readonly number[]): void {
    this.ids = new Set(list);
  }

  clear(): void {
    if (this.ids.size > 0) this.ids = new Set();
  }

  has(id: number): boolean {
    return this.ids.has(id) || this.rest.has(id);
  }
}

export const autoPayPreview = new AutoPayPreview();

/** plannedTaps are the permanents a cast would tap: the server's own list, or
 *  the steps of its suggested plan where the engine writes them there. */
export function plannedTaps(payment: PaymentAction | undefined): number[] {
  if (payment?.taps?.length) return payment.taps;
  return (payment?.plans?.[0]?.activations ?? []).map((a) => a.source);
}
