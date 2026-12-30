<script lang="ts">
  import type { PlayerView } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import type { SeatGlow } from '../lib/seatglow';
  import { playerCounters } from '../lib/playercounters';
  import { pointerRelease } from '../lib/pointer';
  import Avatar from './Avatar.svelte';
  import PlayerCounters from './PlayerCounters.svelte';
  import SeatCounts from './SeatCounts.svelte';
  import TickNumber from './TickNumber.svelte';

  /**
   * SeatHeader is an opponent's header bar: avatar,
   * name, a Turn badge on the active seat, the public counts and a
   * big life total. It glows accent when the pending decision offers this
   * player as a choice and ember while creatures attack them; the whole bar
   * is the player's arrow anchor ([data-seat-anchor]). In a focus side strip
   * the bar is the button that brings that opponent forward.
   */
  let {
    player,
    name,
    colour,
    active = false,
    priority = false,
    glow = { target: false, attacked: false },
    options = null,
    onFocus = null,
  }: {
    player: PlayerView;
    name: string;
    colour: string;
    active?: boolean;
    priority?: boolean;
    glow?: SeatGlow;
    options?: CardOptions | null;
    /** set on a focus side strip: clicking the bar focuses this seat */
    onFocus?: (() => void) | null;
  } = $props();

  const art = $derived(player.commanders?.[0]?.name ?? null);
  const targetOption = $derived.by(() => {
    if (!glow.target || !options) return null;
    const list = options.byPlayer.get(player.seat) ?? [];
    return list.length === 1 ? list[0] : null;
  });
  const label = $derived(`${name}${player.lost ? ', out of the game' : ''}${active ? (name === 'You' ? ', your turn' : ', their turn') : ''}${priority ? (name === 'You' ? ', you have priority' : ', has priority') : ''}: ${player.life} life`);
  function onHeaderClick(e: MouseEvent): void {
    if (!targetOption || !options) return;
    e.stopPropagation();
    options.post(targetOption.index, false, e.ctrlKey);
  }
  function onHeaderKeydown(e: KeyboardEvent): void {
    if (!targetOption || !options) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      e.stopPropagation();
      options.post(targetOption.index, false, e.ctrlKey);
    }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<header
  class="seat-header"
  class:target={glow.target}
  class:targetable={targetOption !== null}
  class:attacked={glow.attacked}
  class:active
  class:lost={player.lost}
  class:with-counters={playerCounters(player).length > 0}
  style:--seat={colour}
  data-seat-anchor={player.seat}
  data-seat-header={player.seat}
  aria-label={label}
  title={targetOption ? `Target ${name}` : undefined}
  role={targetOption ? 'button' : undefined}
  tabindex={targetOption ? 0 : undefined}
  onclick={onHeaderClick}
  onkeydown={onHeaderKeydown}
>
  {#if onFocus}
    <button type="button" class="focus-hit" aria-label={`Focus ${name}'s board`} use:pointerRelease onclick={onFocus}></button>
  {/if}
  <Avatar {name} {colour} {art} size={24} />
  <span class="name" title={name}>{name}</span>
  <span class="life" data-life data-motion-anchor={`${player.seat}:life`}><TickNumber value={player.life} /><small>life</small></span>
  <PlayerCounters {player} />
  {#if active}<span class="turn">Turn</span>{/if}
  {#if priority && !active}<span class="prio" title="Has priority" aria-hidden="true"></span>{/if}
  {#if player.lost}<span class="out">Out</span>{/if}
  <SeatCounts {player} who={name} {options} />
</header>

<style>
  .seat-header {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: var(--seat-header-h, 34px);
    padding: 0 var(--sp-3);
    min-width: 0;
    border-bottom: 1px solid color-mix(in srgb, var(--seat) 30%, var(--edge-felt));
    color: var(--ink);
  }
  .focus-hit {
    position: absolute;
    inset: 0;
    border: 0;
    background: none;
    cursor: pointer;
  }
  .name {
    min-width: 0;
    flex: 0 1 auto;
    font-family: var(--font-ui);
    font-weight: 600;
    font-size: var(--t-14);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .turn {
    flex: none;
    padding: 0 0.45em;
    border-radius: 999px;
    background: var(--primary);
    color: var(--felt-sunk);
    font-size: var(--t-11);
    font-weight: 600;
  }
  .prio {
    flex: none;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--primary);
  }
  .out {
    flex: none;
    color: var(--ember);
    font-size: var(--t-11);
    font-weight: 600;
  }
  .life {
    flex: none;
    margin-left: 0.25rem;
    font-family: var(--font-ui);
    font-weight: 700;
    font-size: 1.5rem;
    line-height: 1;
  }
  .seat-header.targetable {
    cursor: pointer;
  }
  .life small {
    margin-left: 0.25em;
    color: var(--ink-faint);
    font-family: var(--font-ui);
    font-size: var(--t-10);
    font-weight: 400;
  }
  /* The counts and the name yield before the life total does. */
  .seat-header :global([data-seat-counts]) {
    flex: 1 1 auto;
    position: relative;
  }
  .seat-header.target {
    box-shadow: inset 0 0 0 2px var(--accent);
  }
  .seat-header.attacked {
    box-shadow: inset 0 0 0 2px var(--ember);
  }
  .seat-header.lost .name,
  .seat-header.lost .life {
    color: var(--ink-faint);
  }
  /* On a phone the counters take the room of the word "life" and some gaps, so
     the Exile count is not pushed off the bar. */
  @media (max-width: 640px) {
    .with-counters {
      gap: 5px;
      padding: 0 6px;
    }
    .with-counters .life small {
      display: none;
    }
    .with-counters :global([data-seat-counts]) {
      gap: 0.4em;
    }
  }
</style>
