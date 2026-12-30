<script lang="ts">
  import type { View } from '../protocol';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import type { Play } from '../lib/plays.svelte';
  import CardImage from './CardImage.svelte';
  import StackTile from './StackTile.svelte';
  import { aboveTurn } from '../lib/aboveturn';

  /**
   * PlayBeat shows what the opponent has just cast or activated, with all its
   * words, while the page holds back the pass that will let it resolve
   * (lib/beat). It stands where the stack does. A tap ends the wait, as Pass
   * does; a finger kept down, here or anywhere, stops it (SeatPanel).
   */
  let { view, logic, viewerSeat, recent = [], inline = false }: { view: View; logic: SeatPanelState; viewerSeat: number; recent?: readonly Play[]; /** a phone */ inline?: boolean } = $props();

  // The plays as they stand now: a target can leave while its spell is read.
  const plays = $derived((logic.beat?.plays ?? []).map((s) => view.stack.find((x) => x.id === s.id) ?? s));
  const lands = $derived(logic.beat?.lands ?? []);
  const most = $derived(inline && lands.length > 0 ? 1 : 2);
  const cameFrom = (id: number) => recent.filter((p) => p.obj === id && p.kind === null).at(-1)?.from ?? null;
  // The spell next to resolve is shown as its whole card, to be read before it lands.
  const whole = $derived(plays.length > 0 && plays[0].kind === 'spell' && !!plays[0].card);
  const TAP_MS = 350;
  let down = 0;
  function lift(e: PointerEvent): void {
    if (e.button === 0 && Date.now() - down < TAP_MS) logic.skipBeat();
  }
</script>

{#if plays.length + lands.length > 0}
  <section class="beat" class:inline class:two={Math.min(plays.length, most) > 1} class:after-land={lands.length > 0} class:narrow={plays.length === 0} class:whole use:aboveTurn={view} data-play-beat data-floating-stack aria-label="Opponent's play">
    {#each lands as p (p.key)}
      <div class="land" data-land>
        {#if p.card}<div class="thumb"><CardImage card={p.card} artOnly={true} fallback="none" /></div>{/if}
        <span><i>Land</i><b>{p.name}</b>{#if p.from}<small>From {p.from === 'graveyard' ? 'the graveyard' : p.from}</small>{/if}</span>
      </div>
    {/each}
    {#each plays.slice(0, most) as s, i (s.id)}
      <StackTile stack={s} {view} full face={whole && i === 0} cameFrom={cameFrom(s.id)} emphasized={i === 0} {viewerSeat} />
    {/each}
    {#if plays.length > most}<p>{plays.length - most} More</p>{/if}
    <button type="button" class="skip" tabindex="-1" aria-hidden="true" onpointerdown={() => (down = Date.now())} onpointerup={lift} oncontextmenu={(e) => e.preventDefault()}></button>
  </section>
{/if}

<style>
  .beat {
    position: absolute;
    right: 2.25rem;
    bottom: var(--prompt-clear, 11rem);
    z-index: 21;
    width: min(23rem, 40%);
    max-height: 46%;
    padding: var(--sp-2);
    overflow: hidden;
    border: 1px solid var(--turn-theirs);
    border-radius: var(--radius-panel);
    background: var(--instrument);
    box-shadow: var(--shadow-lift);
    color: var(--ink-inst);
  }
  @media (max-height: 47rem) { .beat { bottom: var(--prompt-clear, 7rem); } }
  .beat :global(.stack-tile:last-of-type) { margin-bottom: 0; }
  .beat.narrow { width: min(16rem, 60%); }
  .land { display: flex; align-items: center; gap: var(--sp-2); padding: .3rem .4rem; border-radius: var(--radius-control); background: var(--instrument-raised); font: 400 var(--t-12) / 1.3 var(--font-ui); }
  .land + :global(*) { margin-top: .3rem; }
  .thumb { flex: none; width: 56px; --card-w: 56px; aspect-ratio: 626 / 457; border-radius: var(--radius); overflow: hidden; line-height: 0; }
  .land i { margin-right: .4rem; font-style: normal; font-size: var(--t-11); color: var(--ink-dim); }
  .land b { font-weight: 600; font-size: var(--t-16); }
  .land small { display: block; font-size: var(--t-12); }
  :global(html[data-form='short']) .beat.inline.after-land :global(.full) { --card-w: 52px; }
  p { margin: var(--sp-1) 0 0; text-align: center; font: 500 var(--t-12) var(--font-ui); color: var(--ink-dim); }
  /* Upright: on the opponent's side of the line, so your own board and its targets stay in sight. */
  .beat.inline { right: 8px; bottom: calc(50% + 62px); width: min(20rem, 80%); max-height: 34%; }
  /* On its side: under the corner the stack stands in. */
  :global(html[data-form='short']) .beat.inline { top: 44px; right: 8px; bottom: auto; width: min(20rem, 44%); max-height: 56%; }
  /* Two together: the first words of each, so that neither is cut off. */
  .beat.two :global(.full .text) { -webkit-line-clamp: 6; line-clamp: 6; }
  .beat.inline.two :global(.full .text) { -webkit-line-clamp: 4; line-clamp: 4; }
  :global(html[data-form='short']) .beat.inline :global(.full .text) { -webkit-line-clamp: 7; line-clamp: 7; }
  .beat.inline.after-land :global(.full .text) { -webkit-line-clamp: 6; line-clamp: 6; }
  :global(html[data-form='short']) .beat.inline.after-land :global(.full .text) { -webkit-line-clamp: 3; line-clamp: 3; }
  :global(html[data-form='short']) .beat.inline.two :global(.full) { --card-w: 52px; }
  :global(html[data-form='short']) .beat.inline.two :global(.full .text) { -webkit-line-clamp: 2; line-clamp: 2; }
  /* The whole card: the same place and size as in the stack (FloatingStack), so that it stays put when the wait ends. */
  /* On a computer or tablet it stands on the turn steps, as in the stack, and lets presses through. */
  .beat.whole:not(.inline) {
    right: var(--card-right, 2.25rem);
    bottom: var(--card-bottom, 55%);
    max-height: calc(100% - 1rem);
    width: min(19rem, 34%);
    --face-w: 15rem;
    pointer-events: none;
  }
  .beat.whole:not(.inline) :global(.stack-tile:not(.whole) :is(.art, .text, .links)) { display: none; }
  .beat.whole:not(.inline) .skip { display: none; }
  /* A land played with it stands beside the card, which keeps the height. */
  .beat.whole:not(.inline) { overflow: visible; }
  .beat.whole:not(.inline) .land { position: absolute; right: calc(100% + 8px); bottom: 0; white-space: nowrap; background: var(--instrument); box-shadow: var(--shadow-lift); }
  .beat.whole:not(.inline) .land + .land { bottom: 3.5rem; }
  :global(.board:has(.beat.whole:not(.inline)) [data-recent-plays]) { visibility: hidden; }
  /* Over the smaller cards of the rules above: the whole card has its own width. */
  .beat.beat.beat.whole :global(.stack-tile.whole) { --card-w: var(--face-w); }
  /* A phone: smaller, from the top of the screen, and gone when the wait is. */
  .beat.inline.whole { --face-w: min(13rem, 56vw); right: 8px; top: 52px; bottom: auto; width: calc(var(--face-w) + var(--sp-2) * 2 + 2px); max-height: calc(100% - 60px); }
  :global(html[data-form='short']) .beat.inline.whole { --face-w: min(16rem, 40vw); right: 116px; top: 44px; width: calc(var(--face-w) + var(--sp-2) * 2 + 2px); max-height: calc(100% - 46px); }
  .skip { position: absolute; inset: 0; border: 0; background: none; cursor: pointer; touch-action: none; -webkit-touch-callout: none; }
</style>
