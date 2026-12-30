<script lang="ts">
  import type { PlayerView } from '../protocol';
  import { playerCounters } from '../lib/playercounters';

  /**
   * PlayerCounters is the counters a player has (energy, poison, experience,
   * rad), beside their life total in the header bar and the seat box. It
   * draws nothing for a player with none. On a phone the disc and the number
   * stay and the word goes.
   */
  let { player }: { player: PlayerView } = $props();
  const counters = $derived(playerCounters(player));
</script>

{#if counters.length > 0}
  <span class="player-counters" data-player-counters>
    {#each counters as c (c.kind)}
      <span class="counter" data-player-counter={c.kind} title={`${c.n} ${c.word} counter${c.n === 1 ? '' : 's'}`} aria-label={`${c.n} ${c.word} counter${c.n === 1 ? '' : 's'}`}>
        <span class="mark" aria-hidden="true">{c.mark}</span><b>{c.n}</b><span class="word" aria-hidden="true">{c.word}</span>
      </span>
    {/each}
  </span>
{/if}

<style>
  .player-counters {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .counter {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 7px 1px 2px;
    border: 1px solid var(--primary);
    border-radius: 999px;
    background: var(--felt-sunk);
    color: var(--ink);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    line-height: 1.3;
    white-space: nowrap;
  }
  .mark {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    box-sizing: border-box;
    min-width: 1.5em;
    height: 1.5em;
    padding: 0 0.2em;
    border-radius: 999px;
    background: var(--primary);
    color: var(--felt-sunk);
    font-size: var(--t-10);
    font-weight: 700;
    line-height: 1;
  }
  b {
    font-size: var(--t-14);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }
  .word {
    color: var(--ink-dim);
  }
  @media (max-width: 640px) {
    .word {
      display: none;
    }
    .counter {
      padding-right: 5px;
    }
  }
</style>
