<script lang="ts">
  import type { Decision } from '../protocol';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { noAttackAllowed, noBlocksAllowed } from '../lib/prompts/combat';
  import { submitLabel } from '../lib/prompts/anatomy';
  import { blurAfterPointer } from '../lib/pointer';
  import { form } from '../lib/formfactor.svelte';

  /**
   * CombatBar answers the attackers / blockers declarations where the action
   * button sits, under the player's hand of attention: the board is where
   * combat is declared, so this bar only holds the buttons, whose words say
   * what they do. The damage that gets through stands at the life total (AttackTrails). It replaces the rail's prompt box for combat.
   */
  let { decision, logic }: { decision: Decision; logic: SeatPanelState } = $props();

  const attacking = $derived(decision.kind === 'attackers');
  const upright = $derived(form.value === 'phone');
  const beside = $derived(form.value === 'short');
  const canNone = $derived(attacking ? noAttackAllowed(decision) : noBlocksAllowed(decision));
</script>

<div class="combat-bar" class:attacking class:handheld={form.compact} class:upright class:beside data-combat-bar>
  {#if logic.error}<p class="error" role="alert">{logic.error}</p>{/if}
  <div class="buttons">
    {#if attacking || canNone}
      <div class="buttons-row">
        {#if attacking}
          <button type="button" class="ghost" data-attack-all disabled={logic.busy} onclick={(e) => { logic.attackWithAll(); blurAfterPointer(e); }}>Attack All</button>
        {/if}
        {#if canNone}
          <button type="button" class="ghost" data-no-attack={attacking || undefined} data-no-blocks={!attacking || undefined} disabled={logic.busy} onclick={(e) => { logic.declareNone(); blurAfterPointer(e); }}>{attacking ? 'No Attack' : 'No Blocks'}</button>
        {/if}
      </div>
    {/if}
    <button type="button" class="go" data-submit disabled={!logic.canSubmit || logic.busy || logic.picked.length === 0} onclick={(e) => { logic.submit(e.ctrlKey); blurAfterPointer(e); }}>{submitLabel(decision, logic.picked)}</button>
  </div>
</div>

<style>
  button {
    white-space: nowrap;
    border-radius: var(--radius-control);
    font: 500 var(--t-12) var(--font-ui);
    cursor: pointer;
    padding: 0.45rem 0.7rem;
  }
  /* The bar has no box of its own: its buttons take the places Resolve All and Pass
     have in the action block (ActionCluster), so the main one never moves. */
  .combat-bar,
  .buttons { display: contents; }
  /* the words stand over the whole block */
  .error { order: -4; }
  button { min-width: 0; min-height: 32px; }
  .handheld button { min-height: 32px; padding: 0 0.5rem; }
  .beside button { padding: 0 0.2rem; }
  /* Upright they share one row, and the words of a button take two lines. */
  .upright button { min-height: 50px; padding: 0 0.6rem; line-height: 1.15; white-space: normal; }
  .upright .go { padding: 0 0.4rem; }
  .combat-bar .go { min-height: var(--go-h, 50px); }
  .upright .buttons-row { flex: none; }
  .upright .error { position: absolute; z-index: 8; bottom: calc(100% + 4px); left: 0; right: 0; padding: 4px 8px; border-radius: var(--radius-control); background: var(--instrument); }
  /* With one opponent the life total stands at their left (BoardStage). */
  :global(.duel) .upright .buttons-row { grid-column: 2; grid-row: 3; z-index: 8; min-width: 0; gap: 4px; }
  :global(.duel) .upright .ghost { padding: 0 0.15rem; }
  :global(.duel) .upright .go { padding: 0 0.2rem; }
  :global(.duel) .upright .go { grid-column: 3; grid-row: 3; z-index: 8; }
  :global(.duel) .upright .error { bottom: 100px; left: 8px; right: 8px; }
  .error {
    margin: 0;
    font-size: var(--t-12);
    color: var(--ink-dim);
  }
  .error {
    color: var(--danger);
  }
  .buttons-row {
    display: flex;
    gap: 6px;
  }
  .buttons-row .ghost {
    flex: 1;
  }
  .ghost {
    border: 1px solid var(--edge-inst);
    background: var(--instrument-raised, var(--instrument));
    color: var(--ink-inst);
  }
  .ghost:hover:not(:disabled) {
    border-color: var(--ink-dim);
    color: var(--ink);
  }
  .ghost[data-attack-all] { border-color: var(--attack-all); background: var(--attack-all); color: var(--felt-sunk); font-weight: 600; }
  .ghost[data-no-attack] { border-color: var(--stand-down); background: var(--stand-down); color: var(--ink); }
  .ghost[data-attack-all]:hover:not(:disabled) { color: var(--felt-sunk); filter: brightness(1.08); }
  .go {
    flex: 1 1 auto;
    border: 1px solid var(--primary);
    background: var(--primary);
    color: var(--on-primary);
    font-weight: 700;
    font-size: var(--t-14);
  }
  .go:disabled {
    opacity: 0.5;
    cursor: default;
  }
  @media (max-width: 340px) {
    :global(.duel) .upright .buttons-row { gap: 2px; margin: 0 -2px; }
    :global(.duel) .upright .ghost { padding: 0; font: 500 var(--t-11) / 1.2 var(--font-narrow); }
  }
</style>
