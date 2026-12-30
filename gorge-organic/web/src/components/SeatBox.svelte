<script lang="ts">
  import type { PlayerView } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import type { SeatGlow } from '../lib/seatglow';
  import Avatar from './Avatar.svelte';
  import PlayerCounters from './PlayerCounters.svelte';
  import SeatCounts from './SeatCounts.svelte';
  import TickNumber from './TickNumber.svelte';
  import ManaPool from './ManaPool.svelte';
  import { form } from '../lib/formfactor.svelte';
  import { playerCounters } from '../lib/playercounters';

  /**
   * SeatBox is the viewer's own seat: avatar,
   * name, a big life total, the public counts and the floating mana pool,
   * in the hand row's left corner. Same glows and arrow anchor as an
   * opponent's header bar, in primary because it is you.
   */
  let {
    player,
    name,
    colour,
    active = false,
    priority = false,
    glow = { target: false, attacked: false },
    options = null,
    you = true,
  }: {
    /** the viewer's own seat; false for the opponent's box in a phone's side column */
    you?: boolean;
    player: PlayerView;
    name: string;
    colour: string;
    active?: boolean;
    priority?: boolean;
    glow?: SeatGlow;
    options?: CardOptions | null;
  } = $props();

  // A phone has no line to spare: the counters join the name, and the avatar
  // gives them its room.
  const inline = $derived(form.compact);
  const crowded = $derived(inline && playerCounters(player).length > 0);
  const art = $derived(player.commanders?.[0]?.name ?? null);
  const targetOption = $derived.by(() => {
    if (!glow.target || !options) return null;
    const list = options.byPlayer.get(player.seat) ?? [];
    return list.length === 1 ? list[0] : null;
  });
  function onBoxClick(e: MouseEvent): void {
    if (!targetOption || !options) return;
    e.stopPropagation();
    options.post(targetOption.index, false, e.ctrlKey);
  }
  function onBoxKeydown(e: KeyboardEvent): void {
    if (!targetOption || !options) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      e.stopPropagation();
      options.post(targetOption.index, false, e.ctrlKey);
    }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<section
  class="seat-box"
  class:target={glow.target}
  class:targetable={targetOption !== null}
  class:attacked={glow.attacked}
  class:priority
  class:lost={player.lost}
  style:--seat={colour}
  data-seat-anchor={player.seat}
  data-seat-box={player.seat}
  title={targetOption ? `Target ${name}` : undefined}
  role={targetOption ? 'button' : undefined}
  tabindex={targetOption ? 0 : undefined}
  onclick={onBoxClick}
  onkeydown={onBoxKeydown}
  aria-label={`${name}${active ? (you ? ', your turn' : ', their turn') : ''}${priority ? (you ? ', you have priority' : ', has priority') : ''}: ${player.life} life`}
>
  <div class="top">
    {#if !crowded}<Avatar {name} {colour} {art} size={28} />{/if}
    <span class="name" title={name}>{name}</span>
    {#if active}<span class="turn">Turn</span>{/if}
    {#if inline}<PlayerCounters {player} />{/if}
    <span class="life" data-life data-motion-anchor={`${player.seat}:life`}><TickNumber value={player.life} /></span>
  </div>
  <div class="bottom">
    {#if !inline}<PlayerCounters {player} />{/if}
    <SeatCounts {player} who={name} {options} />
    <ManaPool pool={player.pool} poolRestrictions={player.pool_restrictions} />
  </div>
</section>

<style>
  .seat-box {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: var(--sp-1);
    min-width: 0;
    padding: var(--sp-2);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: var(--instrument);
    color: var(--ink);
  }
  /* A phone on its side: two lines, one box above and one below the controls. */
  :global(html[data-form='short']) .seat-box {
    flex: none;
    gap: 2px;
    padding: 4px 8px;
    border-radius: var(--radius-control);
  }
  :global(html[data-form='short']) .seat-box .bottom :global([data-seat-counts]) {
    gap: 0.4em;
    font-size: var(--t-11);
    letter-spacing: -0.01em;
  }
  .seat-box.priority {
    border-color: var(--ink-dim);
  }
  .top {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .name {
    flex: 0 2 auto;
    min-width: 1.6em;
    font-family: var(--font-ui);
    font-weight: 600;
    font-size: var(--t-14);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .turn {
    flex: none;
    padding: 0 0.35em;
    border-radius: 999px;
    background: var(--primary);
    color: var(--felt-sunk);
    font-size: var(--t-10);
    font-weight: 600;
  }
  /* However many kinds of counter there are, they take a second line rather
     than push the life total out of the box. */
  .top :global([data-player-counters]) { flex: 0 1 auto; flex-wrap: wrap; gap: 2px 3px; min-width: 0; }
  .top :global(.counter .word) { display: none; }
  .life {
    margin-left: auto;
    flex: none;
    font-family: var(--font-ui);
    font-weight: 700;
    font-size: 1.5rem;
    line-height: 1;
  }
  /* The counts line and the mana pool each get a full-width row. The own
     seat slot is only ~160–240px wide, and the counts alone need ~200px, so
     the counts WRAP rather than clip (SeatCounts' own overflow:hidden would
     cut the right-hand end — the Grave and Exile pile buttons — off), and
     the pool, whose persistent restriction text is ~220px, wraps too instead
     of forcing the row wider than the box. */
  .bottom {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: var(--sp-1);
    min-width: 0;
  }
  .bottom :global([data-seat-counts]) {
    flex-wrap: wrap;
    row-gap: 0.15em;
    overflow: visible;
  }
  .bottom :global([data-mana-readout]) {
    justify-content: flex-start;
  }
  .bottom :global([data-mana-pool]) {
    flex-wrap: wrap;
    min-width: 0;
  }
  .seat-box.target {
    box-shadow: 0 0 0 2px var(--accent);
  }
  .seat-box.targetable {
    cursor: pointer;
  }
  .seat-box.attacked {
    box-shadow: 0 0 0 2px var(--ember);
  }
  .seat-box.lost {
    opacity: 0.6;
  }
</style>
