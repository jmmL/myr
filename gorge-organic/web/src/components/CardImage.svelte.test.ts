import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import type { CardView } from '../protocol';
import CardImage from './CardImage.svelte';

const card = (over: Partial<CardView> = {}): CardView => ({
  id: 1,
  name: 'Grizzly Bears',
  types: 'Creature Bear',
  mana_cost: '{1}{G}',
  printing: { name: 'Grizzly Bears' },
  token: '',
  tapped: false,
  power: 2,
  toughness: 2,
  damage: 0,
  attacking: false,
  controller: 0,
  owner: 0,
  summon_sick: false,
  ...over,
});

describe('CardImage', () => {
  it('renders the blank fallback with name, types, and P/T when creature and pt is true', () => {
    const { html } = render(CardImage, { props: { card: card() } });
    expect(html).toMatch(/class="blank\b/);
    expect(html).toContain('Grizzly Bears');
    expect(html).toContain('Creature Bear');
    expect(html).toContain('blank__types');
    expect(html).toContain('blank__foot');
    expect(html).toContain('blank__pt');
    expect(html).toContain('>2/2</span>');
  });

  it('suppresses P/T in the blank fallback when pt={false}', () => {
    const { html } = render(CardImage, { props: { card: card(), pt: false } });
    expect(html).toMatch(/class="blank\b/);
    expect(html).toContain('blank__foot');
    expect(html).not.toContain('blank__pt');
    expect(html).not.toContain('>2/2</span>');
  });

  it('suppresses P/T for non-creatures', () => {
    const { html } = render(CardImage, {
      props: { card: card({ name: 'Lightning Bolt', types: 'Instant', mana_cost: '{R}', power: 0, toughness: 0 }) },
    });
    expect(html).not.toContain('blank__pt');
  });

  it('normalizes brace-notation mana costs into ManaSymbols pips', () => {
    const doom = render(CardImage, {
      props: { card: card({ name: 'Murder', types: 'Instant', mana_cost: '{1}{B}{B}' }) },
    }).html;
    expect(doom).not.toContain('{1}{B}{B}');
    expect(doom).toContain('mana-symbols');
    expect(doom).toContain('aria-label="1"');
    expect(doom).toContain('aria-label="B"');
    expect(doom.match(/pip p-b/g) ?? []).toHaveLength(2);

    const white = render(CardImage, {
      props: { card: card({ name: 'Swords to Plowshares', types: 'Instant', mana_cost: '{W}' }) },
    }).html;
    expect(white).not.toContain('{W}');
    expect(white).toContain('pip p-w');
    expect(white).toContain('aria-label="W"');
  });

  it('adds .card-image--crop and omits .blank__types / .blank__foot when artOnly={true}', () => {
    const { html } = render(CardImage, { props: { card: card(), artOnly: true } });
    expect(html).toContain('card-image--crop');
    expect(html).toMatch(/class="blank\b/);
    expect(html).toContain('Grizzly Bears');
    expect(html).not.toContain('blank__types');
    expect(html).not.toContain('blank__foot');
  });

  it('renders empty HTML when fallback="none" before art resolves', () => {
    const { html } = render(CardImage, { props: { card: card(), fallback: 'none' } });
    expect(html).not.toContain('card-image');
    expect(html).not.toContain('blank');
    expect(html).not.toContain('Grizzly Bears');
  });
});
