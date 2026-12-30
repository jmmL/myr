import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import type { PlayerView } from '../protocol';
import { playerCounters } from '../lib/playercounters';
import SeatBox from './SeatBox.svelte';
import SeatHeader from './SeatHeader.svelte';

const player = (counters?: Record<string, number>): PlayerView => ({
  seat: 0, name: 'Alice', life: 20, lost: false, library_size: 53, hand_size: 7, graveyard_size: 0, hand: [], battlefield: [],
  graveyard: [], exile: [], pool: {}, command: [], commanders: [], commander_casts: [], completed_dungeons: 0, counters,
} as unknown as PlayerView);

describe('player counters', () => {
  it('shows energy and every other kind in the seat box and in the header bar', () => {
    for (const Seat of [SeatBox, SeatHeader]) {
      const { html } = render(Seat, { props: { player: player({ RAD: 1, ENERGY: 5, POISON: 3, Experience: 2 }), name: 'Alice', colour: '#e5484d' } });
      for (const label of ['5 energy counters', '3 poison counters', '2 experience counters', '1 rad counter']) {
        expect(html).toContain(`aria-label="${label}"`);
      }
    }
  });

  it('draws nothing for a player with none', () => {
    for (const c of [undefined, {}, { ENERGY: 0 }] as (Record<string, number> | undefined)[]) {
      expect(render(SeatBox, { props: { player: player(c), name: 'Alice', colour: '#e5484d' } }).html).not.toContain('data-player-counters');
    }
  });

  it('puts energy first and still names a kind it does not know', () => {
    expect(playerCounters(player({ TICKET: 2, ENERGY: 1 })).map((c) => c.word)).toEqual(['energy', 'ticket']);
  });
});
