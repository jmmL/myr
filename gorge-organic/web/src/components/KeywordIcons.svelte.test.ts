import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import KeywordIcons from './KeywordIcons.svelte';

describe('KeywordIcons', () => {
  const ALL_KEYWORDS = [
    'Flying',
    'Deathtouch',
    'Lifelink',
    'First strike',
    'Double strike',
    'Trample',
    'Vigilance',
    'Menace',
    'Reach',
    'Hexproof',
    'Indestructible',
    'Haste',
    'Protection',
    'Ward',
  ];

  it.each(ALL_KEYWORDS)('renders monochrome SVG icon for %s', (kw) => {
    const { html } = render(KeywordIcons, { props: { keywords: [kw] } });
    expect(html).toMatch(/class="kw-icons\b/);
    expect(html).toContain(`aria-label="${kw}"`);
    expect(html).toContain(`title="${kw}"`);
    expect(html).toContain('<svg');
    expect(html).toContain('currentColor');
  });

  it('handles case-insensitivity and parameterized keywords', () => {
    const { html } = render(KeywordIcons, {
      props: { keywords: ['FLYING', 'Ward 2', 'Protection from red'] },
    });
    expect(html).toContain('aria-label="Flying"');
    expect(html).toContain('aria-label="Ward"');
    expect(html).toContain('aria-label="Protection"');
    expect(html).toContain('title="Flying, Ward, Protection"');
    expect(html.match(/<svg\b/g) ?? []).toHaveLength(3);
  });

  it.each(['Prowess', 'Annihilator 2'])('has no icon for %s, which is not an evergreen keyword', (kw) => {
    expect(render(KeywordIcons, { props: { keywords: [kw] } }).html).not.toContain('<svg');
  });

  it('deduplicates repeated keywords including parameterized variants', () => {
    const { html } = render(KeywordIcons, {
      props: { keywords: ['Flying', 'flying', 'Protection from red', 'Protection from blue'] },
    });
    expect(html.match(/class="kw-icon\b/g) ?? []).toHaveLength(2);
    expect(html).toContain('title="Flying, Protection"');
    expect(html).not.toContain('kw-more');
  });

  it('respects default cap of 3 and renders .kw-more (+N) with full comma-separated title', () => {
    const { html } = render(KeywordIcons, {
      props: { keywords: ['Flying', 'Vigilance', 'Lifelink', 'Trample', 'Haste'] },
    });
    expect(html.match(/<svg\b/g) ?? []).toHaveLength(3);
    expect(html).toContain('kw-more');
    expect(html).toContain('>+2</span>');
    expect(html).toContain('title="Flying, Vigilance, Lifelink, Trample, Haste"');
    expect(html).toContain('aria-label="Flying"');
    expect(html).toContain('aria-label="Vigilance"');
    expect(html).toContain('aria-label="Lifelink"');
    expect(html).not.toContain('aria-label="Trample"');
  });

  it('respects a custom cap', () => {
    const { html } = render(KeywordIcons, {
      props: { keywords: ['Flying', 'Vigilance', 'Lifelink', 'Haste'], cap: 2 },
    });
    expect(html.match(/<svg\b/g) ?? []).toHaveLength(2);
    expect(html).toContain('>+2</span>');
  });

  it('renders nothing for empty or unknown-only keyword arrays', () => {
    expect(render(KeywordIcons, { props: { keywords: [] } }).html).not.toContain('kw-icons');
    expect(render(KeywordIcons, { props: { keywords: ['Devoid', 'Delirium'] } }).html).not.toContain('kw-icons');
  });
});
