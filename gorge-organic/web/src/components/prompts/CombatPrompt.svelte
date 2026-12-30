<script lang="ts">
  import type { Decision, View } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import {
    attackLines, attackOptionText, blockLines, blockOptionText, noAttackAllowed, noBlocksAllowed,
  } from '../../lib/prompts/combat';
  import { botPick } from '../../lib/botpick.svelte';
  import { combatBoard } from '../../lib/combatboard.svelte';
  import { attackerLetters } from '../../lib/prompts/combat';
  import { declines } from '../../lib/pairedbot';
  import ListPrompt from './ListPrompt.svelte';
  import type { FooterButton } from './PromptFooter.svelte';

  /**
   * CombatPrompt is the attackers/blockers renderer
   * ("assigned by clicking the board, and the dock summarises the
   * assignments"). The board tiles are the primary surface — they carry the
   * same options through the shared card-options index and post through the
   * same click path — so this renderer is the summary: who attacks whom, or
   * each attacker facing you with its blockers, above the numbered pairings (the keyboard's route) and the quick
   * answers "Attack All" / "No Attack" / "No Blocks".
   */
  let { decision, view, logic }: { decision: Decision; view: View; logic: SeatPanelState } = $props();

  const attackers = $derived(decision.kind === 'attackers');
  const letters = $derived(attackers ? new Map<number, string>() : attackerLetters(decision, view));
  function armAttacker(id: number): void {
    combatBoard.blocker = null;
    combatBoard.attacker = combatBoard.attacker === id ? null : id;
  }
  const lines = $derived(attackers ? attackLines(decision, view, logic.picked) : []);
  const blocks = $derived(attackers ? [] : blockLines(decision, view, logic.picked));
  const status = $derived.by(() => {
    if (attackers) return lines.length === 0 ? 'No attackers yet' : `${lines.length} attacking`;
    return `${blocks.length} ${blocks.length === 1 ? 'attacker' : 'attackers'}`;
  });
  // The paired bot's pick when it would declare nothing; its other picks mark the pairing rows.
  const decline = $derived.by(() => {
    const p = botPick.of(decision.seq);
    return declines(p, decision) ? p : null;
  });
  const extra = $derived.by((): FooterButton[] => attackers
    ? [
        { label: 'Attack All', onclick: () => logic.attackWithAll(), disabled: logic.busy, data: { 'data-attack-all': true } },
        ...(noAttackAllowed(decision) ? [{ label: 'No Attack', onclick: () => logic.declareNone(), disabled: logic.busy, data: { 'data-no-attack': true }, advised: decline }] : []),
      ]
    : noBlocksAllowed(decision)
    ? [{ label: 'No Blocks', onclick: () => logic.declareNone(), disabled: logic.busy, data: { 'data-no-blocks': true }, advised: decline }]
    : []);
</script>

<ListPrompt
  {decision}
  {logic}
  rowText={(o) => (attackers ? attackOptionText(decision, view, o) : blockOptionText(decision, view, o))}
  extraButtons={extra}
  {status}
  collapseRowsAbove={4}
  rowsLabel={attackers ? 'attack choices' : 'block pairings'}
>
  <div class="summary" data-combat-summary>
    {#if attackers}
      {#each lines as line, i (i)}<p class="line attack">{line}</p>{/each}
    {:else}
      {#each blocks as b (b.attacker)}
        <button type="button" class="block" class:blocked={b.blocked} class:armed={combatBoard.attacker === b.attacker} data-block-line={b.attacker} onclick={() => armAttacker(b.attacker)} title="Select this attacker, then click your blocker">
          <span class="letter">{letters.get(b.attacker) ?? ''}</span>
          <span class="text">
            <span class="head">{b.head}</span>
            <span class="detail">{b.blocked ? b.detail : 'Unblocked'}</span>
          </span>
        </button>
      {/each}
    {/if}
  </div>
</ListPrompt>

<style>
  .summary { display: grid; gap: 4px; }
  .summary p { margin: 0; }
  .line { font-size: var(--t-12); color: var(--ink); }
  .line.attack::before { content: ''; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--ember); margin-right: 0.45rem; vertical-align: 1px; }
  .block {
    display: flex;
    gap: 0.6rem;
    align-items: center;
    width: 100%;
    text-align: left;
    cursor: pointer;
    color: inherit;
    font: inherit;
    padding: 0.45rem 0.6rem;
    border-radius: var(--radius-control);
    border: 1px solid color-mix(in srgb, var(--ember, #e0533f) 45%, var(--edge-inst));
    background: var(--instrument-raised);
  }
  .block.blocked { border-color: #5b9bff; }
  .block.armed { border-color: var(--primary); box-shadow: 0 0 0 2px var(--primary); }
  .letter {
    flex: none;
    width: 1.7rem;
    height: 1.7rem;
    border-radius: 999px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--danger);
    color: #fff;
    font: 700 var(--t-14) var(--font-ui);
  }
  .text { display: grid; min-width: 0; }
  .head { font: 500 var(--t-12) var(--font-ui); color: var(--ink); }
  .detail { font-size: var(--t-11); color: var(--ink-dim); }
  .block.blocked .detail { color: #8fb8ff; }
</style>
