import { safeStorage } from './storage';

/**
 * Client-side accessibility preferences persisted in browser storage.
 *
 * `showPlayChips` controls whether explicit CAST / PLAY button chips are drawn
 * on single-action playable hand cards. It defaults to `false` because cards
 * can be dragged onto the battlefield (or clicked directly) to cast or play
 * them without covering card art; turning it on restores explicit buttons for
 * players who prefer or require dedicated button targets.
 */
export const PLAY_CHIPS_KEY = 'gorge.a11y.playChips.v1';

export function loadShowPlayChips(store: Storage | null = safeStorage()): boolean {
  try {
    return store?.getItem(PLAY_CHIPS_KEY) === '1';
  } catch {
    return false;
  }
}

export function saveShowPlayChips(show: boolean, store: Storage | null = safeStorage()): void {
  try {
    if (show) store?.setItem(PLAY_CHIPS_KEY, '1');
    else store?.removeItem(PLAY_CHIPS_KEY);
  } catch {
    // A browser refusing site data stays memory-only.
  }
}

class AccessibilityStore {
  showPlayChips = $state(loadShowPlayChips());

  setShowPlayChips(show: boolean): void {
    this.showPlayChips = show;
    saveShowPlayChips(show);
  }

  togglePlayChips(): void {
    this.setShowPlayChips(!this.showPlayChips);
  }
}

export const accessibilityStore = new AccessibilityStore();
