import { describe, expect, it } from 'vitest';
import { formOf } from './formfactor';

describe('formOf', () => {
  it.each([
    [750, 382, 'short'], [874, 340, 'short'], [402, 778, 'phone'], [402, 680, 'phone'],
    // with the keyboard up an upright phone is low, but still narrow
    [402, 380, 'phone'],
    [1440, 900, 'desk'], [820, 1180, 'desk'], [1280, 600, 'desk'], [0, 0, 'desk'],
  ] as const)('%i x %i is %s', (w, h, form) => {
    expect(formOf(w, h)).toBe(form);
  });
});
