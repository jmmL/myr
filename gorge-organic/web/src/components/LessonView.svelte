<script lang="ts">
  import { untrack } from 'svelte';
  import type { LessonLines, SeatInfo } from '../protocol';
  import { percent, sayStep, stepBy, stillLost } from '../lib/lesson';
  import BoardStage from './BoardStage.svelte';
  import HandFan from './HandFan.svelte';

  /** LessonView steps through a finished game's turning point: the turn as it was played, then the better line. */
  let { lesson, more = false, seats, seat, onDone = null }: { lesson: LessonLines; /** more: the better line has further steps to come */ more?: boolean; seats: SeatInfo[]; seat: number; onDone?: (() => void) | null } = $props();

  let line = $state<'own' | 'best'>('own');
  let at = $state(0);
  const steps = $derived(lesson[line]);
  const step = $derived(steps[at]);
  const own = $derived(step.view.players.find((p) => p.seat === seat));
  const words = $derived(sayStep(steps, at, seat));
  const result = $derived(step.view.over ? (step.view.winner === seat ? 'You Win' : step.view.draw ? 'Draw' : 'You Lose') : null);
  const unlucky = $derived(stillLost(lesson, seat));
  const stops = { yours: new Set<never>(), opponents: new Set<never>() };

  function choose(l: 'own' | 'best') {
    // Both lines start from one board, so the other line opens at its first play.
    at = untrack(() => (l === line ? at : Math.min(at, 1)));
    line = l;
  }
  function go(by: 1 | -1) {
    ({ line, at } = stepBy(lesson, { line, at }, by));
  }
  const first = $derived(line === 'own' && at === 0);
  const last = $derived(line === 'best' && at === steps.length - 1);
  const waits = $derived(last && more && !result); // its next step is still being played
  const crosses = $derived(line === 'own' && at === steps.length - 1); // the next step is the better line's start
  let say: HTMLElement | undefined = $state();
  $effect(() => {
    void [line, at];
    if (say) say.scrollTop = 0; // each step's words are read from their start
  });
  function onKey(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
    if (e.key === 'ArrowRight') go(1);
    else if (e.key === 'ArrowLeft') go(-1);
    else return;
    e.preventDefault();
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="lesson" data-line={line} data-at={at}>
  <div class="board">
    <BoardStage view={step.view} {seats} options={null} {seat} {stops} onToggle={() => {}} mulligan={false} controls={null} controlsLive={false} stack={null}>
      {#snippet hand(fit)}
        {#if own}<HandFan player={own} {...fit} options={null} />{/if}
      {/snippet}
    </BoardStage>
  </div>
  <div class="bar">
    <div class="lines" role="group" aria-label="Line">
      <button type="button" class="own" aria-pressed={line === 'own'} onclick={() => choose('own')}><i class="dot"></i>Your Line <b>{percent(lesson.own_win)}</b></button>
      <button type="button" class="best" aria-pressed={line === 'best'} onclick={() => choose('best')}><i class="dot"></i>Better Line <b>{percent(lesson.best_win)}</b></button>
    </div>
    <div class="say" bind:this={say} aria-live="polite" class:theirs={at > 0 && step.seat !== seat}>
      <span class="line">{line === 'own' ? 'Your Line' : 'Better Line'}: </span><span class="play">{words.play}</span>
      {#each words.more as w, i (i)}<span class="more">{w}</span>{/each}
      {#if result}<span class="result">{result}</span>{#if last && unlucky}<span class="more">{unlucky}</span>{/if}{:else if last && !more}<span class="result">The rest could not be played.</span>{/if}
    </div>
    <div class="steps">
      {#if at > 0 && !result && step.win != null}<span class="chance">{percent(step.win)} to Win</span>{/if}
      <button type="button" aria-label="Back" disabled={first} onclick={() => go(-1)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M11 3v10L4 8z" /></svg></button>
      <button type="button" class="next" class:crosses class:waits aria-label={waits ? 'Playing On' : crosses ? 'Next: Better Line' : 'Next'} disabled={last} onclick={() => go(1)}>{#if crosses}<span>Better Line</span>{/if}{#if waits}<i class="wait" aria-hidden="true"></i>{:else}<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3v10l7-5z" /></svg>{/if}</button>
      {#if onDone}<button type="button" class="done" onclick={onDone}>Done</button>{/if}
    </div>
  </div>
</div>

<style>
  .lesson { display: flex; flex-direction: column; width: 100%; height: 100%; min-height: 0; background: var(--felt); }
  .board { position: relative; flex: 1; min-height: 0; overflow: hidden; }
  .bar {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--sp-4);
    min-height: 4rem;
    padding: var(--sp-2) var(--sp-4);
    background: var(--instrument);
    border-top: 1px solid var(--edge-inst);
    font: var(--t-14) / 1.3 var(--font-ui);
  }
  button {
    min-height: 2.5rem;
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
  /* The line on the board is the one light thing in the bar. */
  .lines { display: flex; gap: 2px; padding: 3px; border-radius: calc(var(--radius-control) + 3px); background: var(--felt-sunk); }
  .lines button { display: flex; align-items: center; justify-content: center; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3); border-color: transparent; color: var(--ink-dim); white-space: nowrap; }
  .dot { flex: none; width: 0.7rem; height: 0.7rem; border: 2px solid currentColor; border-radius: 50%; }
  [aria-pressed='true'] .dot { border-width: 0.22rem; }
  .lines b { font-weight: 700; font-size: var(--t-16); }
  .lines [aria-pressed='true'] { background: var(--primary); border-color: var(--primary); color: var(--on-primary); }
  .say { position: relative; display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--sp-3); min-width: 0; padding-left: var(--sp-3); border-left: 3px solid var(--turn-yours); }
  .say.theirs { border-color: var(--turn-theirs); }
  .line { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); } /* for a screen reader: the buttons show it */
  .play { font-size: var(--t-16); font-weight: 600; color: var(--ink); }
  .more { color: var(--ink-inst); }
  .result { font-weight: 700; color: var(--ink); }
  .steps { display: flex; align-items: center; gap: var(--sp-2); }
  .steps button { min-width: 3rem; display: grid; place-items: center; }
  .steps .next { border-color: var(--ink-dim); color: var(--ink); }
  .steps .crosses { grid-auto-flow: column; gap: var(--sp-2); padding: 0 var(--sp-3); }
  .steps .waits:disabled { opacity: 1; }
  .wait { width: 16px; height: 16px; border: 2px solid var(--ink-dim); border-top-color: transparent; border-radius: 50%; animation: wait 1s linear infinite; }
  @keyframes wait { to { transform: rotate(1turn); } }
  @media (prefers-reduced-motion: reduce) { .wait { animation: none; } }
  .steps .done { padding: 0 var(--sp-3); }
  .steps svg { width: 16px; height: 16px; fill: currentColor; }
  .chance { min-width: 5.5rem; text-align: right; font-weight: 600; white-space: nowrap; }

  :global(html[data-form='phone']) .bar {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--sp-2) var(--sp-2);
    padding: var(--sp-2) var(--sp-2) max(var(--sp-2), env(safe-area-inset-bottom));
  }
  /* The words keep one height, so the board does not move as you step. */
  :global(html[data-form='phone']) .say { grid-column: 1 / -1; grid-row: 1; align-content: safe center; height: 5.5rem; overflow: auto; }
  /* Each chance stands under its line's name. */
  :global(html:is([data-form='phone'], [data-form='short'])) .lines button { display: grid; grid-template-columns: auto auto; gap: 0 var(--sp-1); padding: 0 var(--sp-2); font-size: var(--t-12); line-height: 1.2; }
  :global(html:is([data-form='phone'], [data-form='short'])) .lines b { grid-column: 1 / -1; }
  :global(html[data-form='phone']) .lines button b { font-size: var(--t-14); }
  :global(html[data-form='phone']) .steps { gap: var(--sp-1); }
  :global(html[data-form='phone']) .steps button { min-width: 2.75rem; }
  :global(html[data-form='phone']) .chance { display: none; }
  :global(html[data-form='phone']) .steps .crosses { padding: 0; }
  :global(html[data-form='phone']) .steps .crosses span { display: none; }
  @media (max-width: 950px) { .chance, .steps .crosses span { display: none; } }
  @media (max-width: 385px) { :global(html[data-form='phone']) .dot { display: none; } }
  :global(html[data-form='short']) .bar { min-height: 0; padding: 2px var(--sp-2); gap: var(--sp-2); }
  :global(html[data-form='short']) .say { display: block; max-height: 2.75rem; overflow: auto; font-size: var(--t-12); }
  :global(html[data-form='short']) .say span { margin-right: var(--sp-2); }
  :global(html[data-form='short']) .play { font-size: var(--t-14); }
  :global(html[data-form='short']) .chance, :global(html[data-form='short']) .steps .crosses span { display: none; }
</style>
