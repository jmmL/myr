<script lang="ts">
  import type { Decision } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { discardCard } from '../../lib/discard';
  import { form } from '../../lib/formfactor.svelte';
  import { CardHover } from '../../lib/carddetail.svelte';
  import { digitMap, renderedOrder } from '../../lib/prompts/order';
  import { selectionStatus, submitLabel } from '../../lib/prompts/anatomy';
  import CardDetail from '../CardDetail.svelte';
  import DiscardModal from '../DiscardModal.svelte';
  import PickFace from './PickFace.svelte';
  import PromptFooter, { type FooterButton } from './PromptFooter.svelte';

  /**
   * DiscardPrompt is the discard-pick ask — every engine
   * shape whose options are card picks: the Thoughtseize/Mind Rot discard
   * (KModes), the cleanup discard and the cast-cost discard (KChoose). The
   * posting path is the ordinary one (a min==max==1 click posts; otherwise
   * it toggles and the commit posts), so the wire intent is byte-identical
   * to a text list's. The big card view (DiscardModal) is presentational
   * and posts through the same path.
   */
  let { decision, logic, inHand = false }: {
    decision: Decision;
    logic: SeatPanelState;
    /** the cards are the viewer's own hand, in view and clickable: do not draw them a second time */
    inHand?: boolean;
  } = $props();

  const hover = new CardHover();
  const cards = $derived(decision.options.map((o) => discardCard(decision, o)));
  $effect(() => {
    hover.supervise(cards);
  });
  const digits = $derived(digitMap(renderedOrder(decision, { filter: '' })));

  // One card on a touch screen: a tap chooses it and a second one sends it (SeatPanelState.click).
  const single = $derived(decision.min === 1 && decision.max === 1);
  const status = $derived(single && form.compact ? null : selectionStatus(decision, logic.picked.length));

  function submitDiscard(): void {
    logic.discardOpen = false;
    logic.submit();
  }

  const footer = $derived.by((): FooterButton[] => [
    // On a phone the opened hand already is the card view.
    ...(inHand && form.compact ? [] : [{ label: 'Card View', onclick: () => (logic.discardOpen = true), disabled: logic.busy, data: { 'data-discard-open': true } }]),
    ...(logic.showSubmit
      ? [{ label: single ? 'Discard This Card' : submitLabel(decision, logic.picked), onclick: () => logic.submit(), disabled: !logic.canSubmit || logic.busy, primary: true, data: { 'data-submit': true } }]
      : []),
  ]);
</script>

<div class="discard" data-discard>
  {#if inHand}
  <span hidden data-discard-in-hand></span>
  {:else}
  <div class="row" data-discard-row data-options data-card-count={decision.options.length} style={`--n:${Math.max(1, decision.options.length)}`} aria-label="Cards to discard">
    {#each decision.options as opt, i (opt.index)}
      <PickFace card={cards[i]} index={opt.index} at={logic.picked.indexOf(opt.index)} digit={digits.get(opt.index)} label={cards[i].name} busy={logic.busy} {hover} press={false} onclick={() => logic.click(opt.index)} />
    {/each}
  </div>
  {/if}
  <PromptFooter {status} buttons={footer} />
  {#if hover.hover.show && hover.card && hover.anchor}<CardDetail card={hover.card} anchor={hover.anchor} />{/if}
</div>

{#if logic.discardOpen}
  <DiscardModal
    open={logic.discardOpen}
    {decision}
    picked={logic.picked}
    showSubmit={logic.showSubmit}
    canSubmit={logic.canSubmit}
    busy={logic.busy}
    onPick={(index) => logic.click(index)}
    onSubmit={submitDiscard}
    onClose={() => (logic.discardOpen = false)}
  />
{/if}

<style>
  .discard { display: flex; flex-direction: column; gap: var(--sp-2); width: 100%; }
  /* One row while the faces stay readable; past that (eight cards in the
     rail dock) the row wraps at a legible minimum rather than shrinking the
     faces to slivers. */
  .row {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-1);
    width: 100%;
    max-height: 22rem;
    overflow-y: auto;
    container-type: inline-size;
    --card-w: clamp(8.5rem, calc((100cqw - (var(--n) - 1) * var(--sp-2)) / var(--n)), 13rem);
  }
  /* A phone: three to a row, so a full hand is two swipes at most. */
  :global(html:is([data-form='phone'], [data-form='short'])) .row { --card-w: calc((100cqw - 2 * var(--sp-2)) / 3); max-height: none; }
  /* Vector cards always show crisp mana symbols even on narrow viewports. */
</style>
