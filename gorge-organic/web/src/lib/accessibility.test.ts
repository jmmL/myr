import { afterEach, describe, expect, it } from 'vitest';
import {
  PLAY_CHIPS_KEY,
  accessibilityStore,
  loadShowPlayChips,
  saveShowPlayChips,
} from './accessibility.svelte';

function makeStorage(initial: Record<string, string> = {}): Storage {
  const data = new Map<string, string>(Object.entries(initial));
  return {
    get length() {
      return data.size;
    },
    clear() {
      data.clear();
    },
    getItem(key: string) {
      return data.has(key) ? data.get(key)! : null;
    },
    key(index: number) {
      return [...data.keys()][index] ?? null;
    },
    removeItem(key: string) {
      data.delete(key);
    },
    setItem(key: string, value: string) {
      data.set(key, value);
    },
  };
}

describe('accessibility — showPlayChips persistence and store', () => {
  afterEach(() => {
    accessibilityStore.setShowPlayChips(false);
  });

  it('defaults to false when storage is null, empty, or holds anything other than "1"', () => {
    expect(loadShowPlayChips(null)).toBe(false);
    expect(loadShowPlayChips(makeStorage())).toBe(false);
    expect(loadShowPlayChips(makeStorage({ [PLAY_CHIPS_KEY]: '0' }))).toBe(false);
    expect(loadShowPlayChips(makeStorage({ [PLAY_CHIPS_KEY]: 'true' }))).toBe(false);
  });

  it('loads true when storage contains "1"', () => {
    expect(loadShowPlayChips(makeStorage({ [PLAY_CHIPS_KEY]: '1' }))).toBe(true);
  });

  it('saves "1" when enabled and removes the key when disabled', () => {
    const store = makeStorage();
    saveShowPlayChips(true, store);
    expect(store.getItem(PLAY_CHIPS_KEY)).toBe('1');
    expect(loadShowPlayChips(store)).toBe(true);

    saveShowPlayChips(false, store);
    expect(store.getItem(PLAY_CHIPS_KEY)).toBeNull();
    expect(loadShowPlayChips(store)).toBe(false);
  });

  it('swallows storage errors on read and write', () => {
    const throwing = makeStorage();
    throwing.getItem = () => {
      throw new Error('blocked');
    };
    throwing.setItem = () => {
      throw new Error('quota');
    };
    throwing.removeItem = () => {
      throw new Error('blocked');
    };
    expect(loadShowPlayChips(throwing)).toBe(false);
    expect(() => saveShowPlayChips(true, throwing)).not.toThrow();
    expect(() => saveShowPlayChips(false, throwing)).not.toThrow();
  });

  it('accessibilityStore.setShowPlayChips and togglePlayChips update reactive state', () => {
    expect(accessibilityStore.showPlayChips).toBe(false);
    accessibilityStore.setShowPlayChips(true);
    expect(accessibilityStore.showPlayChips).toBe(true);
    accessibilityStore.togglePlayChips();
    expect(accessibilityStore.showPlayChips).toBe(false);
    accessibilityStore.togglePlayChips();
    expect(accessibilityStore.showPlayChips).toBe(true);
  });
});
