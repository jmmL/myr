import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import ManaSymbols from './ManaSymbols.svelte';

describe('ManaSymbols', () => {
  it.each([
    ['W', 'p-w'],
    ['U', 'p-u'],
    ['B', 'p-b'],
    ['R', 'p-r'],
    ['G', 'p-g'],
    ['C', 'p-c'],
  ])('renders sculpted SVG icon for %s with class .%s and aria-label', (symbol, cls) => {
    const { html } = render(ManaSymbols, { props: { cost: symbol } });
    expect(html).toContain('mana-symbols');
    expect(html).toMatch(new RegExp(`class="pip ${cls}\\b`));
    expect(html).toContain(`aria-label="${symbol}"`);
    expect(html).toContain(`title="${symbol}"`);
    expect(html).toContain('<svg');
    expect(html).not.toContain('pip__glyph');
  });

  it('renders all six WUBRGC sculpted SVG icons together', () => {
    const { html } = render(ManaSymbols, { props: { cost: 'W U B R G C' } });
    for (const [symbol, cls] of [
      ['W', 'p-w'],
      ['U', 'p-u'],
      ['B', 'p-b'],
      ['R', 'p-r'],
      ['G', 'p-g'],
      ['C', 'p-c'],
    ] as const) {
      expect(html).toContain(`pip ${cls}`);
      expect(html).toContain(`aria-label="${symbol}"`);
    }
    expect(html.match(/<svg\b/g) ?? []).toHaveLength(6);
  });

  it('renders generic numbers (0, 1 with .pip__glyph--one, 2, 10 with .wide) and variable X', () => {
    const zero = render(ManaSymbols, { props: { cost: '0' } }).html;
    expect(zero).toMatch(/class="pip p-x\b/);
    expect(zero).toContain('aria-label="0"');
    expect(zero).toMatch(/class="pip__glyph\b/);
    expect(zero).toContain('>0</span>');
    expect(zero).not.toContain('pip__glyph--one');
    expect(zero).not.toContain('wide');

    const one = render(ManaSymbols, { props: { cost: '1' } }).html;
    expect(one).toMatch(/class="pip p-x\b/);
    expect(one).toContain('aria-label="1"');
    expect(one).toContain('pip__glyph--one');
    expect(one).toContain('>1</span>');

    const two = render(ManaSymbols, { props: { cost: '2' } }).html;
    expect(two).toMatch(/class="pip p-x\b/);
    expect(two).toContain('aria-label="2"');
    expect(two).not.toContain('pip__glyph--one');
    expect(two).not.toContain('wide');

    const ten = render(ManaSymbols, { props: { cost: '10' } }).html;
    expect(ten).toMatch(/class="pip p-x\b[^"]*\bwide"/);
    expect(ten).toContain('aria-label="10"');
    expect(ten).toContain('>10</span>');

    const x = render(ManaSymbols, { props: { cost: 'X' } }).html;
    expect(x).toMatch(/class="pip p-x\b/);
    expect(x).toContain('aria-label="X"');
    expect(x).toContain('>X</span>');
  });

  it('renders hybrid, twobrid, phyrexian, and colourless hybrid fallback', () => {
    const hybrid = render(ManaSymbols, { props: { cost: 'W/U' } }).html;
    expect(hybrid).toContain('p-split p-w-u');
    expect(hybrid).toContain('wide');
    expect(hybrid).toContain('aria-label="W/U"');
    expect(hybrid).toContain('>W/U</span>');

    const twobrid = render(ManaSymbols, { props: { cost: '2/R' } }).html;
    expect(twobrid).toContain('p-split p-x-r');
    expect(twobrid).toContain('aria-label="2/R"');

    const phyrexian = render(ManaSymbols, { props: { cost: 'B/P' } }).html;
    expect(phyrexian).toContain('p-split p-b-x');
    expect(phyrexian).toContain('aria-label="B/P"');

    const colourlessHybrid = render(ManaSymbols, { props: { cost: 'C/W' } }).html;
    expect(colourlessHybrid).toMatch(/class="pip p-x\b[^"]*\bwide"/);
    expect(colourlessHybrid).not.toContain('p-split');
    expect(colourlessHybrid).toContain('aria-label="C/W"');
  });

  it('supports size="inline" vs default size="cost"', () => {
    const defaultCost = render(ManaSymbols, { props: { cost: '1 R' } }).html;
    expect(defaultCost).toMatch(/class="mana-symbols\b/);
    expect(defaultCost).not.toContain('mana-symbols--inline');

    const explicitCost = render(ManaSymbols, { props: { cost: '1 R', size: 'cost' } }).html;
    expect(explicitCost).not.toContain('mana-symbols--inline');

    const inline = render(ManaSymbols, { props: { cost: '1 R', size: 'inline' } }).html;
    expect(inline).toContain('mana-symbols--inline');
  });

  it('renders nothing for an empty string or "no cost"', () => {
    expect(render(ManaSymbols, { props: { cost: '' } }).html).not.toContain('mana-symbols');
    expect(render(ManaSymbols, { props: { cost: '   ' } }).html).not.toContain('mana-symbols');
    expect(render(ManaSymbols, { props: { cost: 'no cost' } }).html).not.toContain('mana-symbols');
  });
});
