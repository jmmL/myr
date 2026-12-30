<script lang="ts">
  import { untrack } from 'svelte';
  import type { SeatInfo, TurnChance, View } from '../protocol';
  import { percent } from '../lib/lesson';
  import { type TurnStop, worstTurn } from '../lib/turnback';
  import BoardStage from './BoardStage.svelte';
  import HandFan from './HandFan.svelte';

  /**
   * TurnBack goes back through a finished game by the person's own turns, last to first, on the normal board. offer is what can be done from the
   * turn on show: its words, what stands beside it, and how far it is (null: not begun).
   */
  let { stops, from = 0, load, seats, seat, chances = [], counted = false, offer = null, onTurn = null, onDone }: {
    stops: TurnStop[]; /** from: the turn to open at (0: the last) */ from?: number; load: (seq: number) => Promise<View>; seats: SeatInfo[]; seat: number;
    /** chances: how often the game was won from each turn, as far as that is counted */ chances?: readonly TurnChance[]; /** counted: no more are to come */ counted?: boolean;
    offer?: { label: string; note: string; done: number | null; busy: boolean; press: () => void } | null;
    onTurn?: ((turn: number) => void) | null; onDone: () => void;
  } = $props();

  let at = $state(untrack(() => { const i = stops.findIndex((s) => s.turn === from); return i < 0 ? stops.length - 1 : i; }));
  let view = $state.raw<View | null>(null);
  let failed = $state(false);
  const stop = $derived(stops[at]);
  const win = $derived(chances.find((c) => c.turn === stop.turn)?.win);
  const idle = $derived(counted && win === undefined); // nothing could be decided in this turn
  const worst = $derived(worstTurn(stops, chances, counted));
  const own = $derived(view?.players.find((p) => p.seat === seat));
  const none = { yours: new Set<never>(), opponents: new Set<never>() };

  $effect(() => {
    const { seq, turn } = stop;
    let gone = false;
    failed = false;
    untrack(() => onTurn?.(turn));
    load(seq).then((v) => { if (!gone) view = v; }, () => { if (!gone) failed = true; });
    return () => { gone = true; };
  });
  function go(by: 1 | -1) {
    at = Math.max(0, Math.min(stops.length - 1, at + by));
  }
  function onKey(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
    if (e.key === 'ArrowRight') go(1);
    else if (e.key === 'ArrowLeft') go(-1);
    else return;
    e.preventDefault();
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="turnback" data-turn={stop.turn}>
  <div class="board">
    {#if view}
      <BoardStage {view} {seats} options={null} {seat} stops={none} onToggle={() => {}} mulligan={false} controls={null} controlsLive={false} stack={null}>
        {#snippet hand(fit)}
          {#if own}<HandFan player={own} {...fit} options={null} />{/if}
        {/snippet}
      </BoardStage>
    {/if}
  </div>
  <div class="bar">
    <div class="steps">
      <button type="button" aria-label="Turn Before" disabled={at === 0} onclick={() => go(-1)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M11 3v10L4 8z" /></svg></button>
      <span class="turn" aria-live="polite">{failed ? 'This turn could not be loaded.' : `Turn ${stop.turn}`}
        <small>{#if win !== undefined}{percent(win)} to Win{#if worst === stop.turn}<b>Biggest Drop</b>{/if}{:else if idle}No Choices{:else}&nbsp;{/if}</small></span>
      <button type="button" aria-label="Turn After" disabled={at === stops.length - 1} onclick={() => go(1)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3v10l7-5z" /></svg></button>
    </div>
    {#if offer}
      <div class="offer">
        <button type="button" class="try" data-try disabled={offer.busy || idle} onclick={() => offer.press()}>{offer.label}</button>
        {#if offer.note}<span class="note">{offer.note}</span>{/if}
        {#if offer.done !== null}<progress value={offer.done} aria-label="Search"></progress>{/if}
      </div>
    {/if}
    <button type="button" class="done" onclick={onDone}>Done</button>
  </div>
</div>

<style>
  .turnback { display: flex; flex-direction: column; width: 100%; height: 100%; min-height: 0; background: var(--felt); }
  .board { position: relative; flex: 1; min-height: 0; overflow: hidden; }
  .bar {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--sp-4);
    min-height: 4rem;
    padding: var(--sp-2) var(--sp-4);
    background: var(--instrument);
    border-top: 1px solid var(--edge-inst);
    font: var(--t-14) / 1.3 var(--font-ui);
  }
  button {
    min-height: 2.75rem;
    padding: 0 var(--sp-3);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: transparent;
    color: var(--ink-inst);
    font: 600 var(--t-14) var(--font-ui);
    cursor: pointer;
    touch-action: manipulation;
  }
  button:hover:not(:disabled) { border-color: var(--ink-dim); }
  button:disabled { opacity: 0.35; cursor: default; }
  .steps { display: flex; align-items: center; gap: var(--sp-2); }
  .steps button { min-width: 3rem; display: grid; place-items: center; border-color: var(--ink-dim); color: var(--ink); }
  .steps svg { width: 16px; height: 16px; fill: currentColor; }
  .turn small { display: block; min-height: 1.2em; font-size: var(--t-12); font-weight: 400; color: var(--ink-inst); }
  .turn b { display: block; color: var(--danger); }
  .turn { min-width: 6rem; text-align: center; font-size: var(--t-16); font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
  .offer { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--sp-3); }
  .try { background: var(--primary); border-color: var(--primary); color: var(--on-primary); }
  .note { color: var(--ink-inst); font-variant-numeric: tabular-nums; }
  .done { margin-left: auto; }
  progress { appearance: none; position: absolute; inset: 0 0 auto; width: 100%; height: 4px; border: 0; background: var(--felt-sunk); }
  progress::-webkit-progress-bar { background: var(--felt-sunk); }
  progress::-webkit-progress-value { background: var(--primary); }
  progress::-moz-progress-bar { background: var(--primary); }

  :global(html[data-form='phone']) .bar { flex-wrap: wrap; justify-content: space-between; gap: var(--sp-2); padding: var(--sp-2) var(--sp-2) max(var(--sp-2), env(safe-area-inset-bottom)); }
  /* One height for the row, so the board does not move when a search begins. */
  :global(html[data-form='phone']) .offer { order: -1; flex: 1 0 100%; min-height: 2.75rem; }
  :global(html[data-form='short']) .bar { min-height: 0; padding: 2px var(--sp-2); gap: var(--sp-2); }
</style>
