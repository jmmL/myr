import { describe, expect, it, vi } from 'vitest';
import { DWELL, HoverCard, placeWhole, plateWidth } from './carddetail.svelte';

describe('a whole card preview', () => {
  it('is on the screen wherever the card is, on every screen', () => {
    for (const [vw, vh] of [[750, 382], [402, 778], [874, 340], [1440, 900]]) {
      const w = plateWidth(vw, vh, 272);
      const h = (w * 88) / 63 + 8;
      for (let left = 0; left <= vw - 60; left += 30) {
        for (let top = -20; top <= vh; top += 20) {
          const p = placeWhole({ left, top, right: left + 60 }, vw, vh, w, h);
          expect(p.x).toBeGreaterThanOrEqual(8);
          expect(p.x + w).toBeLessThanOrEqual(vw - 8);
          expect(p.y!).toBeGreaterThanOrEqual(8);
          expect(p.y! + h).toBeLessThanOrEqual(vh - 8 + 0.01);
        }
      }
    }
  });

  it('opens above a hand card, clear of its neighbours, when there is height for it', () => {
    const p = placeWhole({ left: 600, top: 760, right: 700 }, 1440, 900, 272, 388);
    expect(p.y! + 388).toBeLessThanOrEqual(752);
  });
});

it('a pointer rests for the dwell time before the preview opens', () => {
  vi.useFakeTimers();
  try {
    const h = new HoverCard();
    h.arm();
    vi.advanceTimersByTime(DWELL - 1);
    expect(h.show).toBe(false);
    vi.advanceTimersByTime(1);
    expect(h.show).toBe(true);
  } finally {
    vi.useRealTimers();
  }
});
