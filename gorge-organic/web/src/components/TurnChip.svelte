<script lang="ts">
  import type { View } from '../protocol';
  import { STEPS, type Stops, type TurnSide } from '../lib/autopilot';
  import { PHASE_GROUPS, phaseName, stepChipName, stepFullName } from '../lib/phases';
  import Sheet from './Sheet.svelte';

  /**
   * TurnChip is the turn steps on a phone, where twelve labelled steps cannot
   * fit. Joined to the Pass button it is a tick for each step, in five groups,
   * with the step Pass leads to in the button's own white. An upright phone has
   * the width to name every phase over its ticks (`row`); the side column of a
   * phone on its side names only the step you are in (`column`). As a `bar`, for more than two players,
   * it is the current step over a twelve-tick ruler. Tapping it opens every step with a stop switch for each side's turn (the desktop
   * track hides the other side behind shift-click, which a finger has not got).
   */
  let { view, whose, stops = null, onToggle = null, shape = 'bar', next = null }: {
    view: View;
    /** whose turn it is: "yours", "Bot's" */
    whose: string;
    shape?: 'bar' | 'row' | 'column';
    /** the step passing leads to now; null when it does something else */
    next?: string | null;
    stops?: Stops | null;
    onToggle?: ((step: string, side: TurnSide) => void) | null;
  } = $props();

  let open = $state(false);
  const ORDER: readonly string[] = STEPS;
  const at = $derived(ORDER.indexOf(view.step));
  const settable = $derived(stops !== null && onToggle !== null);
  const SIDES: readonly { side: TurnSide; label: string }[] = [
    { side: 'yours', label: 'Your turn' },
    { side: 'opponents', label: 'Their turn' },
  ];
</script>

<button type="button" class="turn-chip {shape}" class:yours={whose === 'yours'} data-turn-chip aria-haspopup="dialog" aria-expanded={open} aria-label="Turn {view.turn || 1}, {whose}: {stepFullName(view.step)}. Show all steps" onclick={() => (open = true)}>
  {#if shape === 'bar'}
    <span class="line"><span class="now">{stepChipName(view.step)}</span></span>
    <span class="ruler" aria-hidden="true">
      {#each ORDER as s, i (s)}<i class:past={i < at} class:on={i === at}></i>{/each}
    </span>
  {:else}
    {#if shape === 'column'}<span class="name here">{stepChipName(view.step)}</span>{/if}
    <span class="phases">
    {#each PHASE_GROUPS as g (g.key)}
      {@const here = g.steps.some((c) => c.step === view.step)}
      <span class="phase" class:here style:--steps={g.steps.length} data-phase={g.key} data-here={here || undefined}>
        {#if shape === 'row'}<span class="name">{here ? stepChipName(view.step) : phaseName(g.key)}</span>{/if}
        <span class="ruler" aria-hidden="true">
          {#each g.steps as c (c.step)}{@const i = ORDER.indexOf(c.step)}<i class:past={i < at} class:on={i === at} class:next={c.step === next}></i>{/each}
        </span>
      </span>
    {/each}
    </span>
  {/if}
</button>

{#if open}
  <Sheet title="Turn steps" onClose={() => (open = false)}>
    {#if settable}<p class="note">Turn a switch on to stop at that step.</p>{/if}
    <table>
      <thead>
        <tr><th scope="col"><span class="sr">Step</span></th>{#each SIDES as s (s.side)}<th scope="col">{s.label}</th>{/each}</tr>
      </thead>
      <tbody>
        {#each PHASE_GROUPS as g (g.key)}
          {#each g.steps as c (c.step)}
            <tr class:current={c.step === view.step}>
              <th scope="row">{stepFullName(c.step)}{#if c.step === view.step}<small>now</small>{/if}</th>
              {#each SIDES as s (s.side)}
                <td>
                  {#if c.stoppable && settable}
                    {@const on = stops?.[s.side].has(c.step) ?? false}
                    <button type="button" class="stop" role="switch" aria-checked={on} aria-label="Stop at {stepFullName(c.step)}, {s.label.toLowerCase()}" data-stop="{c.step}:{s.side}" onclick={() => onToggle?.(c.step, s.side)}><i></i></button>
                  {/if}
                </td>
              {/each}
            </tr>
          {/each}
        {/each}
      </tbody>
    </table>
  </Sheet>
{/if}

<style>
  .turn-chip {
    --turn: var(--turn-theirs);
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 4px;
    min-width: 0;
    height: 34px;
    padding: 0 8px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink);
    text-align: left;
    cursor: pointer;
  }
  /* Whose turn it is is the colour of the bar. */
  .turn-chip.yours { --turn: var(--turn-yours); }
  .line {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 6px;
    min-width: 0;
  }
  .now {
    flex: none;
    white-space: nowrap;
    font: 600 var(--t-12) / 1.1 var(--font-ui);
  }
  .ruler {
    display: flex;
    gap: 2px;
  }
  .ruler i {
    flex: 1;
    height: 3px;
    border-radius: var(--radius);
    background: var(--edge-inst);
  }
  .ruler i.past { background: color-mix(in srgb, var(--turn) 45%, var(--edge-inst)); }
  .ruler i.on { background: var(--turn); }
  /* Joined to the Pass button (ActionCluster). */
  .row, .column {
    height: auto;
    padding: 6px 8px;
    background: var(--felt-sunk);
    color: var(--ink-faint);
  }
  .phases { display: flex; align-items: end; gap: 7px; min-width: 0; }
  .phase { display: flex; flex: 1 1 0; flex-direction: column; gap: 4px; min-width: 0; }
  /* the step you are in is never cut short: the others give way */
  .row .phase.here { flex: 1 0 auto; }
  /* ticks of one width, whatever phase they belong to */
  .column { gap: 3px; padding: 2px 8px 4px; }
  .column .name { font-size: var(--t-14); line-height: 1.1; }
  .column .phases { gap: 5px; }
  .column .phase { flex: var(--steps) 1 0; }
  .name { overflow: hidden; font: 500 var(--t-12) / 1.2 var(--font-ui); text-overflow: ellipsis; white-space: nowrap; }
  @media (max-width: 340px) { .name { font-family: var(--font-narrow); } }
  .here .name, .name.here { color: var(--turn); font-weight: 700; }
  .phase .ruler i { height: 4px; }
  .ruler i.next { background: var(--primary); }
  .note {
    margin: 0;
    padding: var(--sp-2) var(--sp-4) 0;
    color: var(--ink-dim);
    font-size: var(--t-12);
  }
  table {
    width: 100%;
    padding: 0 var(--sp-3) var(--sp-3);
    border-collapse: separate;
    border-spacing: 0;
    font-size: var(--t-14);
  }
  thead th {
    padding: var(--sp-2) 0;
    color: var(--ink-dim);
    font-size: var(--t-12);
    font-weight: 500;
  }
  tbody th {
    padding: 0 var(--sp-2);
    text-align: left;
    font-weight: 500;
  }
  td {
    width: 5.5rem;
    height: 44px;
    text-align: center;
  }
  .current th {
    color: var(--primary);
  }
  .current small {
    margin-left: 0.6em;
    font-weight: 400;
  }
  .stop {
    width: 60px;
    height: 44px;
    border: 0;
    background: none;
    cursor: pointer;
  }
  .stop i {
    display: block;
    width: 38px;
    height: 22px;
    margin: auto;
    border: 1px solid var(--edge-inst);
    border-radius: 999px;
    background: radial-gradient(circle at 10px 50%, var(--ink-faint) 7px, transparent 7.5px) var(--felt-sunk);
  }
  .stop[aria-checked='true'] i {
    border-color: var(--primary);
    background: radial-gradient(circle at 26px 50%, var(--felt-sunk) 7px, transparent 7.5px) var(--primary);
  }
  .sr {
    position: absolute;
    clip-path: inset(50%);
  }
</style>
