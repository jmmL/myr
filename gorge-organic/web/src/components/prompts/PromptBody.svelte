<script lang="ts">
  import type { Decision, View } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { allInHand } from '../../lib/discard';
  import { isDivision } from '../../lib/prompts/division';
  import { rendererFor, type Placement } from '../../lib/prompts/renderer';
  import { cardPicks } from '../../lib/cardpicks';
  import { manaWindow } from '../../lib/announcepay';
  import { digitMap, renderedOrder } from '../../lib/prompts/order';
  import ManaPaymentPanel from '../ManaPaymentPanel.svelte';
  import ArrangePrompt from './ArrangePrompt.svelte';
  import CardsPrompt from './CardsPrompt.svelte';
  import CombatPrompt from './CombatPrompt.svelte';
  import DiscardPrompt from './DiscardPrompt.svelte';
  import DivisionPrompt from './DivisionPrompt.svelte';
  import CastManaWindow from './CastManaWindow.svelte';
  import ListPrompt from './ListPrompt.svelte';
  import MulliganPrompt from './MulliganPrompt.svelte';
  import NamePickPrompt from './NamePickPrompt.svelte';
  import PriorityOptions from './PriorityOptions.svelte';
  import SearchPrompt from './SearchPrompt.svelte';
  import DamagePrompt from './DamagePrompt.svelte';
  import DividePrompt from './DividePrompt.svelte';
  import TargetChips from './TargetChips.svelte';

  /**
   * PromptBody is the one dispatch from a decision to its renderer (one
   * renderer per decision kind). The seat panel (the
   * ACTIONS strip and the board-centred mulligan) and the prompt dock both
   * mount it, so a decision looks and answers the same wherever it is
   * shown. rendererFor holds the precedence; every renderer answers through
   * the shared SeatPanelState, so the wire intent never depends on where the
   * click happened.
   */
  let { decision, view, logic, seat, placement, taken = 0 }: {
    /** mulligans this seat has taken */
    taken?: number; decision: Decision; view: View; logic: SeatPanelState; seat: number; placement: Placement } = $props();

  const kind = $derived(rendererFor(decision, view));
  const cards = $derived(kind === 'target' || kind === 'list' ? cardPicks(decision, view) : null);
  const pay = $derived(manaWindow(decision));
</script>

{#if kind === 'mulligan'}
  <MulliganPrompt {decision} {view} {logic} {seat} {taken} />
{:else if kind === 'arrange'}
  <ArrangePrompt {decision} {logic} />
{:else if kind === 'discard'}
  <DiscardPrompt {decision} {logic} inHand={allInHand(decision, view, seat)} />
{:else if kind === 'search'}
  <SearchPrompt {decision} {logic} />
{:else if cards !== null}
  <CardsPrompt {decision} {view} {logic} {cards} />
{:else if kind === 'name'}
  <NamePickPrompt {decision} {logic} />
{:else if kind === 'payment' && pay !== null}
  <ManaPaymentPanel decision={pay} {view} busy={logic.busy} onPick={(index) => logic.click(index)} digits={digitMap(renderedOrder(decision, { filter: '' }))} />
{:else if kind === 'castmana'}
  <CastManaWindow {decision} {view} {logic} />
{:else if kind === 'priority'}
  <PriorityOptions {decision} {view} {logic} {seat} {placement} />
{:else if kind === 'divide'}
  <DividePrompt {decision} {view} {logic} />
{:else if kind === 'damage'}
  <DamagePrompt {decision} {view} {logic} />
{:else if kind === 'target'}
  <TargetChips {decision} {view} {logic} />
{:else if kind === 'attackers' || kind === 'blockers'}
  <CombatPrompt {decision} {view} {logic} />
{:else if isDivision(decision)}
  <DivisionPrompt {decision} {view} {logic} />
{:else}
  <ListPrompt {decision} {logic} />
{/if}
