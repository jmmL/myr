import { afterEach, describe, expect, it } from 'vitest';
import { autoPayPreview } from './autopaypreview.svelte';

describe('autoPayPreview', () => {
  afterEach(() => {
    autoPayPreview.clear();
  });

  it('starts empty', () => {
    expect(autoPayPreview.has(1)).toBe(false);
    expect(autoPayPreview.ids.size).toBe(0);
  });

  it('set populates ids and replaces previous values', () => {
    autoPayPreview.set([10, 20]);
    expect(autoPayPreview.has(10)).toBe(true);
    expect(autoPayPreview.has(20)).toBe(true);
    expect(autoPayPreview.has(30)).toBe(false);

    autoPayPreview.set([30]);
    expect(autoPayPreview.has(10)).toBe(false);
    expect(autoPayPreview.has(30)).toBe(true);
  });

  it('clear removes all ids and is idempotent when already empty', () => {
    autoPayPreview.set([1, 2, 3]);
    expect(autoPayPreview.has(2)).toBe(true);

    autoPayPreview.clear();
    expect(autoPayPreview.has(1)).toBe(false);
    expect(autoPayPreview.ids.size).toBe(0);

    const ref = autoPayPreview.ids;
    autoPayPreview.clear();
    expect(autoPayPreview.ids).toBe(ref);
  });
});
