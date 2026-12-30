<script lang="ts">
  import type { Decision, ManaPaymentWindow, Option } from '../protocol';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { manaAmountText, owesNothing, paymentCostText, windowAction } from '../lib/announcepay';
  import { blurAfterPointer } from '../lib/pointer';
  import { form } from '../lib/formfactor.svelte';
  import ManaSymbols from './ManaSymbols.svelte';

  /**
   * PayBar is the payment window of a cast paid for by hand, where the action
   * button sits. The lands are on the table, so it lists none: it says what is
   * still owed and holds "Pay the Rest" and "Cancel". Undo, by the cog,
   * untaps the last land (UndoButton).
   */
  let { decision, logic }: { decision: Decision & { mana_payment: ManaPaymentWindow }; logic: SeatPanelState } = $props();

  const owed = $derived(paymentCostText(decision.mana_payment.owed));
  const pool = $derived(manaAmountText(decision.mana_payment.pool));
  const fill = $derived(windowAction(decision, 'autofill'));
  const cancel = $derived(windowAction(decision, 'cancel_cast'));
  // A phone gets plain buttons where Resolve All and Pass stand: the main one says what is owed. Upright they share a row.
  const upright = $derived(form.value === 'phone');
  const name = $derived(decision.prompt.replace(/^Pay for (Cast )?/, ''));

  function pick(o: Option, e: MouseEvent): void {
    logic.click(o.index);
    blurAfterPointer(e);
  }
</script>

<div class="pay-bar" class:handheld={form.compact} class:upright data-pay-bar role="group" aria-label="Pay for {name}">
  {#if !form.compact || !fill}
  <div class="head">
    <span class="title">{name}</span>
    <span class="owed" data-pay-owed>
      {#if owesNothing(decision.mana_payment.owed)}Paid{:else}Still owed <ManaSymbols cost={owed} />{/if}
      {#if pool && !form.compact}<span class="pool">Floating <ManaSymbols cost={pool} /></span>{/if}
    </span>
  </div>
  {/if}
  {#if logic.error}<p class="error" role="alert">{logic.error}</p>{/if}
  <div class="buttons">
    <div class="buttons-row">
      {#if cancel}<button type="button" class="ghost" data-pay-cancel disabled={logic.busy} onclick={(e) => pick(cancel, e)}>Cancel</button>{/if}
    </div>
    {#if fill}<button type="button" class="go" data-pay-rest disabled={logic.busy} onclick={(e) => pick(fill, e)}>{fill.label}{#if form.compact && owed}<ManaSymbols cost={owed} />{/if}</button>{/if}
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
  .pay-bar,
  .buttons { display: contents; }
  /* the words stand over the whole block */
  .head,
  .error { order: -4; }
  button { min-width: 0; min-height: 32px; }
  .handheld button { min-height: 32px; padding: 0 0.5rem; }
  .pay-bar .go { min-height: var(--go-h, 50px); }
  .upright button { min-height: 50px; }
  .upright .buttons-row { flex: none; }
  .upright :is(.head, .error) { position: absolute; z-index: 8; bottom: calc(100% + 4px); left: 0; right: 0; padding: 4px 8px; border-radius: var(--radius-control); background: var(--instrument); }
  /* With one opponent the life total stands at their left (BoardStage), as it does for combat's bar. */
  :global(.duel) .upright .buttons-row { grid-column: 2; grid-row: 3; z-index: 8; min-width: 0; gap: 4px; }
  :global(.duel) .upright .ghost { padding: 0 0.15rem; }
  :global(.duel) .upright .go { flex-wrap: wrap; gap: 0 0.4rem; padding: 0 0.2rem; line-height: 1.15; }
  :global(.duel) .upright .go { grid-column: 3; grid-row: 3; z-index: 8; }
  :global(.duel) .upright :is(.head, .error) { bottom: 100px; left: 8px; right: 8px; }
  .head { display: flex; flex-direction: column; gap: 2px; }
  .title { font: 600 var(--t-16) / 1.2 var(--font-ui); color: var(--ink); }
  .handheld .title { font-size: var(--t-14); }
  .owed {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.35rem;
    font: 500 var(--t-12) var(--font-ui);
    color: var(--ink);
  }
  .pool { display: inline-flex; align-items: center; gap: 0.35rem; color: var(--ink-dim); }
  .error { margin: 0; font-size: var(--t-12); color: var(--ink-dim); }
  .error { color: var(--danger); }
  .buttons-row { display: flex; gap: 6px; }
  .ghost {
    flex: 1;
    border: 1px solid var(--edge-inst);
    background: var(--instrument-raised, var(--instrument));
    color: var(--ink-inst);
  }
  .ghost:hover:not(:disabled) { border-color: var(--ink-dim); color: var(--ink); }
  .go {
    flex: 1;
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 0.5rem;
    border: 1px solid var(--primary);
    background: var(--primary);
    color: var(--on-primary);
    font-weight: 700;
    font-size: var(--t-14);
  }
  button:disabled { opacity: 0.5; cursor: default; }
  @media (max-width: 340px) {
    :global(.duel) .upright .buttons-row { gap: 2px; margin: 0 -2px; }
    :global(.duel) .upright .ghost { padding: 0; font: 500 var(--t-11) / 1.2 var(--font-narrow); }
  }
</style>
