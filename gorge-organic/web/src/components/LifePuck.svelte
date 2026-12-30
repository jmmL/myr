<script lang="ts">
  import type { PlayerView } from '../protocol';
  import { pileTone, type CardOptions } from '../lib/cardoptions';
  import { pileLabel, pileOpener } from '../lib/pileopener.svelte';
  import { pointerRelease } from '../lib/pointer';
  import { zonesFor } from '../lib/zones';
  import type { SeatGlow } from '../lib/seatglow';
  import ManaPool from './ManaPool.svelte';
  import PlayerCounters from './PlayerCounters.svelte';
  import TickNumber from './TickNumber.svelte';
  import ZoneIcon from './ZoneIcon.svelte';

  /**
   * LifePuck is a player at a table of two: one plate at the middle of their
   * edge of the table, yours at the bottom and theirs at the top, so neither
   * needs a name. The life total is its centre, with the cards still to come
   * on the left (hand, library) and the cards gone on the right (graveyard,
   * exile). A graveyard or exile with cards in it opens from its number. The
   * plate's edge takes the colour of the turn while it is that player's.
   * Counters and floating mana stand beside it. It is the player's arrow
   * anchor, and the place to choose them as a target.
   *
   * On a phone each stands in the left corner of its own edge (`line`): theirs
   * is one line, life, hand, library, graveyard, exile, counters; yours is as
   * tall as the buttons beside it, the counts two by two.
   * Your life is in your colour and theirs in theirs, the colours of the turn.
   */
  let { player, name, you, active = false, priority = false, glow = { target: false, attacked: false }, options = null, line = false }: {
    player: PlayerView;
    name: string;
    /** yours stands at the bottom middle, theirs at the top middle */
    you: boolean;
    active?: boolean;
    priority?: boolean;
    glow?: SeatGlow;
    options?: CardOptions | null;
    /** a phone's corner: the life total first */
    line?: boolean;
  } = $props();

  const target = $derived.by(() => {
    const list = glow.target ? (options?.byPlayer.get(player.seat) ?? []) : [];
    return list.length === 1 ? list[0] : null;
  });
  const zones = $derived(zonesFor(player));
  const label = $derived(`${name}: ${player.life} life${active ? (you ? ', your turn' : ', their turn') : ''}${priority ? ', has priority' : ''}`);

  function choose(e: MouseEvent): void {
    if (!target || !options) return;
    e.stopPropagation();
    options.post(target.index, false, e.ctrlKey);
  }
</script>

{#snippet held(zone: 'hand' | 'library', n: number)}
  {@const words = `${zone === 'hand' ? 'Hand' : 'Library'}: ${n}`}
  <span class="count" class:none={n === 0} role="img" data-count={zone} data-motion-anchor={`${player.seat}:${zone}`} title={words} aria-label={words}><ZoneIcon {zone} /><b>{n}</b></span>
{/snippet}

<div
  class="puck"
  class:you
  class:line
  class:active
  class:target={glow.target}
  class:attacked={glow.attacked}
  class:lost={player.lost}
  data-seat-anchor={player.seat}
  data-seat-box={player.seat}
  data-active={active || undefined}
>
  <div class="wing">
    {@render held('hand', player.hand_size)}
    {@render held('library', player.library_size)}
  </div>
  {#if target}
    <button type="button" class="life" data-life data-motion-anchor={`${player.seat}:life`} title={`Target ${name}`} aria-label={`${label}. Target ${name}`} onclick={choose}><TickNumber value={player.life} /></button>
  {:else}
    <span class="life" role="img" data-life data-motion-anchor={`${player.seat}:life`} aria-label={label}><TickNumber value={player.life} /></span>
  {/if}
  <div class="wing">
    {#each zones as z (z.zone)}
      {#if z.cards.length > 0}
        {@const tone = pileTone(options, z.cards)}
        <button
          type="button"
          class="count"
          class:elsewhere={z.cards.some((c) => options?.elsewhere?.has(c.id))}
          data-pile={z.zone}
          data-count={z.zone}
          data-motion-anchor={`${player.seat}:${z.zone}`}
          data-tone={tone === 'idle' ? undefined : tone}
          aria-label={pileLabel(name, z.zone, z.count)}
          title={pileLabel(name, z.zone, z.count)}
          use:pointerRelease
          onclick={(e) => pileOpener.open(player.seat, z.zone, e.currentTarget as HTMLElement, e.detail > 0)}
        ><ZoneIcon zone={z.zone} /><b>{z.count}</b></button>
      {:else}
        {@const words = `${z.zone === 'graveyard' ? 'Graveyard' : 'Exile'}: ${z.count}`}
        <span class="count none" role="img" data-count={z.zone} data-motion-anchor={`${player.seat}:${z.zone}`} title={words} aria-label={words}><ZoneIcon zone={z.zone} /><b>{z.count}</b></span>
      {/if}
    {/each}
  </div>
  <!-- Off to one side, so the number never leaves the middle. A phone has yours over your hand (BoardStage). -->
  {#if !(line && you)}<div class="extras"><PlayerCounters {player} /><ManaPool bare pool={player.pool} poolRestrictions={player.pool_restrictions} /></div>{/if}
</div>

<style>
  .puck {
    --h: 50px;
    --wing: 42px;
    --count: 0.875rem;
    position: relative;
    display: grid;
    grid-template-columns: var(--wing) auto var(--wing);
    align-items: center;
    box-sizing: border-box;
    height: var(--h);
    padding: 0 2px;
    border: 2px solid transparent;
    border-radius: var(--radius-panel);
    background: var(--felt-sunk);
  }
  :global(html[data-form='desk']) .puck { --h: 58px; --wing: 54px; --count: 1rem; }
  .wing { display: grid; grid-template-rows: 1fr 1fr; height: 100%; }
  .count {
    position: relative;
    display: grid;
    grid-template-columns: 1.15em 1fr;
    align-items: center;
    gap: 4px;
    min-width: 0;
    padding: 0 0 0 4px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink);
    font: 600 var(--count)/1 var(--font-ui);
    font-variant-numeric: tabular-nums;
    text-align: left;
  }
  .count :global(svg) { width: 1.15em; height: 1.15em; color: var(--ink-faint); }
  .count b { font-weight: 600; }
  /* The digits themselves are centred, not the taller line they stand on. */
  .count b, .life > :global(.tick) { text-box: trim-both cap alphabetic; }
  .none { color: var(--ink-faint); }
  .none :global(svg) { opacity: 0.65; }
  button.count { cursor: pointer; }
  button.count :global(svg) { color: var(--ink-inst); }
  button.count:hover { background: var(--instrument-raised); }
  .count[data-tone] { background: color-mix(in srgb, var(--accent) 22%, transparent); }
  .count[data-tone] :global(svg) { color: var(--accent); }
  /* something in this pile can be cast or played from it */
  .count.elsewhere { background: color-mix(in srgb, var(--elsewhere) 30%, transparent); box-shadow: var(--elsewhere-glow); }
  .count.elsewhere :global(svg) { color: #ecdcff; }
  .extras {
    position: absolute;
    right: calc(100% + 6px);
    top: 0;
    display: flex;
    gap: 4px;
    width: max-content;
    pointer-events: none;
  }
  /* readable on whatever card it lies over */
  .extras:has(> :global(*)) { align-items: center; padding: 2px 4px; border-radius: var(--radius-control); background: var(--felt-sunk); }
  .extras > :global(*) { pointer-events: auto; }
  .you .extras {
    right: auto;
    left: 50%;
    top: auto;
    bottom: calc(100% + 3px);
    transform: translateX(-50%);
  }
  .life {
    display: grid;
    place-items: center;
    min-width: 46px;
    height: 100%;
    padding: 0 4px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink);
    font: 700 1.75rem/1 var(--font-ui);
    font-variant-numeric: tabular-nums;
  }
  :global(html[data-form='desk']) .life { min-width: 62px; font-size: 2.25rem; }
  button.life { cursor: pointer; }
  button.life:hover { background: var(--instrument-raised); }
  .active { border-color: var(--turn-theirs); }
  .active.you { border-color: var(--turn-yours); }
  .target { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
  .attacked { border-color: var(--ember); box-shadow: 0 0 0 2px var(--ember); }
  .lost { opacity: 0.6; }
  .puck.line {
    --h: 29px;
    display: flex;
    gap: 0;
    padding: 0;
    border-width: 1.5px;
    border-radius: var(--radius-control);
    background: none;
  }
  .line .life { order: -1; min-width: 42px; padding: 0 2px; font-size: 1.375rem; color: var(--turn-theirs); }
  .line.you .life { color: var(--turn-yours); }
  .line .wing { display: flex; }
  .line .count { width: 36px; }
  .line .count[data-count='library'] { width: 44px; }
  .puck.line.you {
    --h: 50px;
    --count: 0.8125rem;
    display: grid;
    grid-template-columns: auto auto auto;
    background: var(--felt-sunk);
  }
  .line.you .life { min-width: 40px; font-size: 1.5rem; }
  .line.you .wing { display: grid; }
  .line.you .wing + .life + .wing { margin-left: 4px; }
  .line.you .wing .count { width: 36px; padding-left: 2px; gap: 3px; }
  .puck.line:not(.you) { flex-wrap: wrap; height: auto; }
  .line:not(.you) :is(.life, .wing) { height: calc(var(--h) - 3px); }
  .line .extras { position: static; flex-wrap: wrap; width: auto; max-width: 100%; transform: none; background: none; }
  .puck :global(.counter .word) { display: none; }
</style>
