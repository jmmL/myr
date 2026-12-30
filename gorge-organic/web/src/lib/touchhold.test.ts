import { describe, expect, it, vi } from 'vitest';
import { TOUCH_TAIL, TouchHold } from './touchhold';

function at(): { hold: TouchHold; pass: (ms: number) => void } {
  let now = 1000;
  return { hold: new TouchHold(() => now), pass: (ms) => (now += ms) };
}

describe('touchHold', () => {
  it('closes a held preview when the finger lifts, and swallows that one click', () => {
    const { hold } = at();
    const close = vi.fn();
    hold.pointer('touch');
    hold.opened(close);
    expect(close).not.toHaveBeenCalled();
    hold.lift();
    expect(close).toHaveBeenCalledOnce();
    expect(hold.takesClick()).toBe(true);
    expect(hold.takesClick()).toBe(false);
  });

  it('lets a plain tap click, and counts its late focus as the same touch', () => {
    const { hold, pass } = at();
    hold.pointer('touch');
    hold.lift();
    expect(hold.takesClick()).toBe(false);
    expect(hold.active).toBe(true);
    pass(TOUCH_TAIL + 1);
    expect(hold.active).toBe(false);
  });

  it('leaves a mouse and the keyboard alone', () => {
    const { hold } = at();
    const close = vi.fn();
    hold.pointer('mouse');
    hold.opened(close);
    expect(hold.active).toBe(false);
    hold.pointer('touch');
    hold.lift();
    hold.key();
    expect(hold.active).toBe(false);
    expect(close).not.toHaveBeenCalled();
  });

  it('keeps a preview asked for by a tap until the next touch, which only closes it', () => {
    const { hold, pass } = at();
    const close = vi.fn();
    hold.pointer('touch');
    hold.lift();
    expect(hold.tapped(close)).toBe(true);
    pass(5000);
    expect(close).not.toHaveBeenCalled();
    hold.pointer('touch');
    expect(close).toHaveBeenCalledOnce();
    pass(80);
    hold.lift();
    expect(hold.tapped(close)).toBe(false);
    pass(3000);
    hold.pointer('touch');
    hold.lift();
    expect(hold.tapped(close)).toBe(true);
  });

  it('gives a mouse click no preview: hovering already shows it', () => {
    const { hold } = at();
    hold.pointer('mouse');
    expect(hold.tapped(vi.fn())).toBe(false);
  });
});
