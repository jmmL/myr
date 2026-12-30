<script lang="ts">
  import type { CardView, Decision, View } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { CardHover } from '../../lib/carddetail.svelte';
  import { digitMap, renderedOrder } from '../../lib/prompts/order';
  import { selectionStatus, submitLabel } from '../../lib/prompts/anatomy';
  import { botPick } from '../../lib/botpick.svelte';
  import BotPickTag from './BotPickTag.svelte';
  import CardDetail from '../CardDetail.svelte';
  import PickFace from './PickFace.svelte';
  import PromptFooter, { type FooterButton } from './PromptFooter.svelte';

  /** CardsPrompt draws a question whose options are cards (lib/cardpicks) as those cards, answered as the plain list is. */
  let { decision, view, logic, cards }: { decision: Decision; view: View; logic: SeatPanelState; cards: CardView[] } = $props();

  const hover = new CardHover();
  $effect(() => {
    hover.supervise(cards);
  });
  const options = $derived(decision.options.filter((o) => o.kind !== 'concede'));
  const digits = $derived(digitMap(renderedOrder(decision, { filter: '' })));
  // Cards of several players say whose each is.
  const whose = $derived.by((): (string | null)[] => {
    if (new Set(cards.map((c) => c.controller)).size < 2) return cards.map(() => null);
    return cards.map((c) => (c.controller === view.viewer ? 'Yours' : view.players.find((p) => p.seat === c.controller)?.name ?? null));
  });
  const footer = $derived.by((): FooterButton[] => logic.showSubmit
    ? [{ label: submitLabel(decision, logic.picked), onclick: (e) => logic.submit(e.ctrlKey), disabled: !logic.canSubmit || logic.busy, primary: true, data: { 'data-submit': true } }]
    : []);
</script>

<div class="cards" data-cards-prompt>
  <div class="row" data-options style={`--n:${options.length}`}>
    {#each options as opt, i (opt.index)}
      {@const advised = botPick.option(decision.seq, opt.index)}
      <div class="choice" class:advised={advised !== null} data-bot-pick={advised !== null || undefined}>
        <PickFace card={cards[i]} index={opt.index} at={logic.picked.indexOf(opt.index)} digit={digits.get(opt.index)} label={opt.label || cards[i].name} busy={logic.busy} {hover} onclick={(e) => logic.click(opt.index, { holdPriority: e.ctrlKey })} />
        {#if whose[i]}<span class="whose" data-whose>{whose[i]}</span>{/if}
        {#if advised}<BotPickTag pick={advised} />{/if}
      </div>
    {/each}
  </div>
  <PromptFooter status={selectionStatus(decision, logic.picked.length)} buttons={footer} />
  {#if hover.hover.show && hover.card && hover.anchor}<CardDetail card={hover.card} anchor={hover.anchor} />{/if}
</div>

<style>
  .cards { display: flex; flex-direction: column; gap: var(--sp-2); width: 100%; }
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
  .choice { display: flex; flex-direction: column; align-items: center; gap: var(--sp-1); flex: none; }
  .choice.advised { outline: 1px dashed var(--primary); outline-offset: 3px; border-radius: var(--radius-card); }
  .whose { font: 500 var(--t-11)/1.2 var(--font-ui); color: var(--ink-dim); }
  :global(html[data-asking='target']) .choice > :global(.pick:not(.picked)) { box-shadow: 0 0 0 2px var(--accent); }
</style>
