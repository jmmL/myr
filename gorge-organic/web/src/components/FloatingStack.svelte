<script lang="ts">
  import type { View } from '../protocol';
  import StackTile from './StackTile.svelte';
  import Sheet from './Sheet.svelte';
  import { aboveTurn } from '../lib/aboveturn';
  import { stackTarget, type CardOptions } from '../lib/cardoptions';
  import { stackPick } from '../lib/stackpick.svelte';

  /**
   * FloatingStack shows the stack over the board's right edge while anything
   * is on it, for layouts that hide the side rail (the board then gets the
   * full width). It is the same StackTile the rail uses, top of the stack
   * first, and it renders nothing while the stack is empty.
   */
  let {
    view,
    options = null,
    yields = null,
    onYield = null,
    viewerSeat = null,
    inline = false,
  }: {
    /** a phone: one line for the top of the stack, the whole of it a tap away */
    inline?: boolean;
    view: View;
    options?: CardOptions | null;
    yields?: ReadonlySet<string> | null;
    onYield?: ((key: string) => void) | null;
    viewerSeat?: number | null;
  } = $props();

  let open = $state(false);
  const offered = $derived(view.stack.some((s) => stackTarget(options, s) !== null));
  const topFirst = $derived([...view.stack].reverse());
  // On a computer or tablet the spell next to resolve is shown as its whole card, unless the player is
  // being asked to choose something: the board it would cover is where they choose.
  const choosing = $derived(view.decision != null && view.decision.player === viewerSeat && view.decision.kind !== 'priority');
  const whole = $derived(!inline && !choosing && topFirst.length > 0 && topFirst[0].kind === 'spell' && !!topFirst[0].card);

  // The next item to arrive must not open the sheet again by itself.
  $effect(() => {
    if (topFirst.length === 0) open = false;
  });
  // Once the target is chosen there, the board is wanted again.
  let asked = false;
  $effect(() => {
    if (asked && !offered) open = false;
    asked = offered;
  });
  /** A tap reads the stack and marks the item on the board, which stays marked once the sheet is shut. */
  function show(id: number): void {
    stackPick.id = id;
    open = true;
  }
</script>

{#snippet items()}
  <div class="items">
    {#each topFirst as s, i (s.id)}
      <StackTile stack={s} {view} {options} face={whole && i === 0} emphasized={i === 0} dimmed={i > 0} {yields} {onYield} {viewerSeat} />
    {/each}
  </div>
{/snippet}

{#if inline}
  <div class="inline-slot">
    {#if topFirst.length > 0}
      {@const top = topFirst.find((s) => s.id === stackPick.id) ?? topFirst[0]}
      <button type="button" class="inline" class:pile={topFirst.length > 1} class:deep={topFirst.length > 2} class:picked={top.id === stackPick.id} class:offered data-floating-stack data-obj={top.id} aria-haspopup="dialog" onclick={() => show(top.id)}>
        <b>{#if viewerSeat !== null && top.controller !== viewerSeat}{topFirst.length === 1 ? "Opponent's" : top === topFirst[0] ? `Opponent's next, of ${topFirst.length}:` : `Opponent's, of ${topFirst.length}:`}{:else}{topFirst.length === 1 ? 'Stack' : top === topFirst[0] ? `${topFirst.length} on the stack, next:` : `${topFirst.length} on the stack:`}{/if}</b><span>{top.card?.name ?? top.name ?? top.text}</span>
      </button>
    {/if}
  </div>
  {#if open && topFirst.length > 0}
    <Sheet title="Stack" clear onClose={() => (open = false)}>{@render items()}</Sheet>
  {/if}
{:else if topFirst.length > 0}
  <section class="float-stack" class:whole use:aboveTurn={view} data-floating-stack aria-label="Stack">
    {#if topFirst.length > 1}<h3>Stack <span class="count">{topFirst.length}</span><span class="note">top resolves first</span></h3>{/if}
    {@render items()}
  </section>
{/if}

<style>
  .float-stack {
    position: absolute;
    /* Right side of your half of the board, growing up from just above the
       hand and the Pass button: a near-table prompt sits above the centre
       lane's controls in the opponent's half, so the two never cover each
       other, and the edge tabs are higher up. */
    right: 2.25rem;
    /* a question asked there sends it above the turn steps (PromptDock) */
    bottom: var(--prompt-clear, 11rem);
    z-index: 20;
    width: min(19rem, 34%);
    max-height: 34%;
    display: flex;
    flex-direction: column;
    background: var(--instrument);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-panel);
    box-shadow: var(--shadow-lift);
    color: var(--ink-inst);
    overflow: hidden;
  }
  /* A low window: closer to the button, so it stays off the line with the turn steps and Undo. */
  @media (max-height: 47rem) { .float-stack { bottom: var(--prompt-clear, 7rem); } }
  /* The whole card needs the height: up to the top of the board. */
  /* The whole card stands on the turn steps (lib/aboveturn), and lets every press through to what is
     under it: only its words about targets, its menu and the rest of the stack take one. */
  .float-stack.whole {
    right: var(--card-right, 2.25rem);
    bottom: var(--card-bottom, 55%);
    max-height: calc(100% - 1rem);
    --face-w: 15rem;
    pointer-events: none;
  }
  .float-stack.whole :global(:is(.stack-tile:not(.whole), .links, .yield-host)), .float-stack.whole h3 { pointer-events: auto; }
  .float-stack.whole .items { min-height: 0; }
  /* What waits under the card is named in a line each, so that it takes no height from the card. */
  .float-stack.whole :global(.stack-tile:not(.whole) :is(.art, .text, .links)) { display: none; }
  /* The recent-play note says what the card does, and would lie on it. */
  :global(.board:has(.float-stack.whole) [data-recent-plays]) { visibility: hidden; }
  .inline-slot { flex: 1 1 0; min-width: 0; min-height: 0; display: flex; align-items: center; }
  /* Upright it lies on the turn bar, half way down the board, which makes room for it (CentreStrip). */
  :global(html[data-form='phone']) .inline-slot {
    position: absolute;
    z-index: 20;
    top: calc((100% - 192px) / 2 + 2px);
    right: 48px;
    width: 46%;
    height: 36px;
    pointer-events: none;
  }
  .inline {
    pointer-events: auto;
    display: flex;
    flex-direction: column;
    width: 100%;
    max-height: 100%;
    padding: 3px 8px;
    overflow: hidden;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: var(--instrument);
    color: var(--ink);
    text-align: left;
    font: 600 var(--t-12) / 1.25 var(--font-ui);
    cursor: pointer;
  }
  /* Edges behind it, as on a pile of lands: there is more under this one. */
  .inline.pile { box-shadow: -3px -3px 0 -1px var(--felt), -3px -3px 0 0 var(--ink-faint); }
  .inline.pile.deep { box-shadow: -3px -3px 0 -1px var(--felt), -3px -3px 0 0 var(--ink-faint), -6px -6px 0 -1px var(--felt), -6px -6px 0 0 var(--ink-faint); }
  /* At a table of two an upright phone has a line there, and this lies on it. */
  :global(html[data-form='phone'] main:has([data-lives])) .inline-slot { top: calc(50% - 59px); right: 8px; width: auto; max-width: 66%; height: 28px; transform: translateY(-50%); }
  :global(html[data-form='phone'] main:has([data-lives])) .inline { flex-direction: row; align-items: baseline; gap: 6px; width: auto; padding: 4px 10px; }
  :global(html[data-form='phone'] main:has([data-lives])) .inline b { flex: none; }
  /* a finger's height */
  .inline { position: relative; }
  .inline.picked { border-color: var(--ink-dim); }
  .inline.offered { border-color: var(--accent); outline: 1px solid var(--accent); }
  .inline b { color: var(--ink-dim); font-size: var(--t-11); font-weight: 500; }
  .inline span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  h3 {
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    font: 600 var(--t-14) var(--font-ui);
    border-bottom: 1px solid var(--edge-inst);
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .count { color: var(--ink-dim); font-weight: 400; }
  .note { margin-left: auto; color: var(--ink-dim); font-weight: 400; font-size: var(--t-12); }
  .items {
    overflow-y: auto;
    padding: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
</style>
