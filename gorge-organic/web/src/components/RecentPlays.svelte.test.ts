import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import { RecentPlays } from '../lib/plays.svelte';
import type { StackView, View } from '../protocol';
import Chip from './RecentPlays.svelte';

const view = (stack: StackView[]): View =>
  ({ turn: 2, step: 'main1', active: 1, stack, players: [0, 1].map((seat) => ({ seat, life: 20, hand_size: 3, library_size: 30, hand: [], battlefield: [], graveyard: [], exile: [], command: [] })) }) as unknown as View;
const spell = { id: 9, kind: 'spell', name: 'Murder', text: 'Destroy target creature.', controller: 1, targets: [], optional: false } as StackView;

function seen(): RecentPlays {
  const plays = new RecentPlays(0);
  plays.see({ type: 'step', prev: view([]), next: view([spell]), transitions: [] });
  return plays;
}

describe('RecentPlays', () => {
  it('names the latest play, until it is put away', () => {
    const plays = seen();
    expect(render(Chip, { props: { plays } }).html).toContain('Murder');
    plays.putAway();
    expect(render(Chip, { props: { plays } }).html).not.toContain('Murder');
  });
  it('makes room while the play is shown large', () => {
    expect(render(Chip, { props: { plays: seen(), quiet: true } }).html).not.toContain('data-recent-plays');
  });
});
