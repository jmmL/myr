import { describe, expect, it } from 'vitest';
import { LayoutStore } from '../layouts.svelte';
import { LAYOUTS_KEY, loadLibrary, saveLibrary, withCurrent } from '../layoutlibrary';
import { cloneProfile, defaultProfile, PROMPT_PLACEMENTS, type PromptPlacement } from '../layoutprofile';
import { dockFromProfile, effectivePlacement } from './dock';

function memStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; },
    clear: () => m.clear(),
    getItem: (k: string) => (m.has(k) ? m.get(k)! : null),
    key: (i: number) => [...m.keys()][i] ?? null,
    removeItem: (k: string) => void m.delete(k),
    setItem: (k: string, v: string) => void m.set(k, v),
  };
}

describe('the shipped prompt placement is near-table with the rail hidden', () => {
  it('a fresh profile, an empty library and a fresh store all choose table, with the rail hidden', () => {
    expect(defaultProfile().panels.prompt.placement).toBe('table');
    expect(defaultProfile().panels.rail).toBe('hidden');
    expect(loadLibrary(memStorage()).current.panels.prompt.placement).toBe('table');
    expect(loadLibrary(null).current.panels.prompt.placement).toBe('table');
    const store = new LayoutStore(memStorage());
    expect(store.prompt.placement).toBe('table');
    // It resolves to near-table for an ordinary question.
    expect(dockFromProfile(store.prompt, { w: 1000, h: 700 }).placement).toBe('table');
    expect(effectivePlacement(store.prompt, null)).toBe('table');
  });

  it('explicit saved placements are kept, not migrated to the new default', () => {
    for (const placement of PROMPT_PLACEMENTS) {
      const storage = memStorage();
      const p = cloneProfile(defaultProfile());
      p.panels.prompt.placement = placement as PromptPlacement;
      saveLibrary(storage, withCurrent(loadLibrary(storage), p));
      expect(storage.getItem(LAYOUTS_KEY)).not.toBeNull();
      expect(loadLibrary(storage).current.panels.prompt.placement).toBe(placement);
      expect(new LayoutStore(storage).prompt.placement).toBe(placement);
    }
    // Precondition: the loop covered a value other than the new default.
    expect(PROMPT_PLACEMENTS.filter((x) => x !== defaultProfile().panels.prompt.placement).length).toBeGreaterThan(0);
  });
});
