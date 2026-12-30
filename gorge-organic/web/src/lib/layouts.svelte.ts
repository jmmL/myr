import {
  addProfile,
  applyAt,
  applyNamed,
  applyPreset,
  cycled,
  cycleList,
  labelOf,
  loadLibrary,
  removeNamed,
  renameNamed,
  saveAs,
  saveLibrary,
  withCurrent,
  type CycleEntry,
  type LayoutLibrary,
} from './layoutlibrary';
import {
  clamp,
  cloneProfile,
  compactRows,
  defaultSplit,
  defaultPartnerWidth,
  defaultRailWidth,
  PARTNER_MAX,
  PARTNER_MIN,
  RAIL_MAX,
  RAIL_MIN,
  SPLIT_MAX,
  SPLIT_MIN,
  type LayoutProfile,
  type PresetId,
  type Region,
  type RegionKey,
} from './layoutprofile';
import { safeStorage } from './storage';

/**
 * layouts.svelte.ts is the reactive shell over the pure layout library: ONE
 * store every board component reads (`layoutStore.profile`), so a drawer
 * change or a hotkey re-renders the table with no event plumbing. Every
 * write persists the library. It replaces the old layoutsettings store.
 *
 * The prompt's placement is read by the decision-prompt surfaces:
 * `layoutStore.prompt` is the live `{placement, x, y}` and `setPromptPosition`
 * saves a dragged floating prompt's position.
 */
export const SCROLL_DEFAULT_KEY = 'gorge.layouts.scrolls';

export class LayoutStore {
  #storage: Storage | null;
  lib = $state<LayoutLibrary>(loadLibrary(null));
  /** drawerOpen is whether the Layout drawer is showing (not persisted). */
  drawerOpen = $state(false);

  constructor(storage: Storage | null | undefined = undefined) {
    this.#storage = storage !== undefined ? storage : safeStorage();
    this.lib = loadLibrary(this.#storage);
    this.#scrollByDefault();
  }

  /**
   * Full rows overlapped until scrolling became the default, and every saved
   * layout carries that old word, chosen or not. Once, turn it into the new
   * one; a later choice of overlap stands.
   */
  #scrollByDefault(): void {
    try {
      if (!this.#storage || this.#storage.getItem(SCROLL_DEFAULT_KEY) !== null) return;
      const scroll = (p: LayoutProfile): LayoutProfile => (p.cards.overflow === 'overlap' ? { ...p, cards: { ...p.cards, overflow: 'scroll' } } : p);
      const profiles = Object.fromEntries(Object.entries(this.lib.profiles).map(([name, p]) => [name, scroll(p)]));
      this.#storage.setItem(SCROLL_DEFAULT_KEY, '1');
      this.#commit({ ...this.lib, current: scroll(this.lib.current), profiles: Object.assign(Object.create(Object.getPrototypeOf(this.lib.profiles)), profiles) });
    } catch {
      // Storage that throws keeps what loadLibrary made of it.
    }
  }

  /** profile is the live working copy. */
  get profile(): LayoutProfile {
    return this.lib.current;
  }
  get label(): string {
    return labelOf(this.lib);
  }
  get names(): string[] {
    return [...this.lib.order];
  }
  get entries(): CycleEntry[] {
    return cycleList(this.lib);
  }
  get prompt(): LayoutProfile['panels']['prompt'] {
    return this.lib.current.panels.prompt;
  }

  #commit(next: LayoutLibrary): void {
    this.lib = next;
    saveLibrary(this.#storage, next);
  }

  /** edit applies a mutation to a copy of the working copy and saves it. */
  edit(mut: (p: LayoutProfile) => void): void {
    const p = cloneProfile(this.lib.current);
    mut(p);
    p.regions = compactRows(p.regions);
    this.#commit(withCurrent(this.lib, p));
  }

  setRegion(k: RegionKey, patch: Partial<Region>): void {
    this.edit((p) => {
      p.regions[k] = { ...p.regions[k], ...patch };
    });
  }

  setSplit(split: number): void {
    this.edit((p) => {
      p.table.split = Math.round(clamp(split, SPLIT_MIN, SPLIT_MAX) * 100) / 100;
    });
  }

  resetSplit(seats: number): void {
    this.setSplit(defaultSplit(seats));
  }

  setRailWidth(width: number): void {
    this.edit((p) => {
      p.panels.railWidth = Math.round(clamp(width, RAIL_MIN, RAIL_MAX) * 100) / 100;
    });
  }

  resetRailWidth(seats: number): void {
    this.setRailWidth(defaultRailWidth(seats));
  }

  setPartnerWidth(width: number): void {
    this.edit((p) => {
      p.panels.partnerWidth = Math.round(clamp(width, PARTNER_MIN, PARTNER_MAX) * 100) / 100;
    });
  }

  resetPartnerWidth(): void {
    this.setPartnerWidth(defaultPartnerWidth());
  }

  toggleStacking(): void {
    this.edit((p) => {
      p.cards.stacking = !p.cards.stacking;
    });
  }

  setPromptPosition(x: number, y: number): void {
    this.edit((p) => {
      p.panels.prompt = { ...p.panels.prompt, x: clamp(x, 0, 1), y: clamp(y, 0, 1) };
    });
  }

  applyPreset(id: PresetId): void {
    this.#commit(applyPreset(this.lib, id));
  }
  applyNamed(name: string): void {
    this.#commit(applyNamed(this.lib, name));
  }
  /** applyAt applies the n-th (1-based) profile of the cycle list; false when there is none. */
  applyAt(n: number): boolean {
    const next = applyAt(this.lib, n - 1);
    if (next === null) return false;
    this.#commit(next);
    return true;
  }
  cycle(delta: number): void {
    this.#commit(cycled(this.lib, delta));
  }
  saveAs(name: string): void {
    this.#commit(saveAs(this.lib, name));
  }
  add(name: string, p: LayoutProfile): void {
    this.#commit(addProfile(this.lib, name, p));
  }
  remove(name: string): void {
    this.#commit(removeNamed(this.lib, name));
  }
  rename(from: string, to: string): void {
    this.#commit(renameNamed(this.lib, from, to));
  }
  replace(lib: LayoutLibrary): void {
    this.#commit(lib);
  }
}

/** layoutStore is the one store instance every component reads. */
export const layoutStore = new LayoutStore();
