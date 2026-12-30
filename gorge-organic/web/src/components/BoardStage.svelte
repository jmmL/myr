<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { PlayerView, SeatInfo, View } from '../protocol';
  import type { Stops, TurnSide } from '../lib/autopilot';
  import { isHandPick, type CardOptions } from '../lib/cardoptions';
  import type { SeatCtx } from '../lib/seat';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { CARD_RATIO, HAND_TUCK, SIDE_W } from '../lib/cardsizing';
  import type { HandFit } from '../lib/handfan';
  import { layoutStore } from '../lib/layouts.svelte';
  import { seatColour } from '../lib/colours';
  import { seatGlow } from '../lib/seatglow';
  import Board from './Board.svelte';
  import CentreStrip from './CentreStrip.svelte';
  import ActionCluster from './ActionCluster.svelte';
  import SeatBox from './SeatBox.svelte';
  import TableMenu from './TableMenu.svelte';
  import AttackTrails from './AttackTrails.svelte';
  import UndoButton from './UndoButton.svelte';
  import ManaPool from './ManaPool.svelte';
  import PlayerCounters from './PlayerCounters.svelte';
  import LifePuck from './LifePuck.svelte';
  import TurnChip from './TurnChip.svelte';
  import { passStep } from '../lib/passlabel';
  import { actingSeat } from '../lib/board';
  import { form } from '../lib/formfactor.svelte';
  import { landTaps } from '../lib/landtaps.svelte';

  /**
   * BoardStage is the felt: Board (the arranged seats) with the centre strip
   * between the opponents and the viewer, and the viewer's hand row below —
   * the viewer's seat in its left corner, the hand fan (passed in by the route,
   * sized here from the profile's row unit) in the middle, and the primary
   * action cluster in its right corner. A spectator gets no hand row and no
   * action button; the mulligan round keeps the strip at the top and no hand
   * row, so the opening hand owns the board centre.
   */
  let {
    view,
    seats,
    options = null,
    seat = null,
    stops = null,
    onToggle = null,
    mulligan = false,
    controls = null,
    controlsLive = false,
    onOpenFlow = null,
    onOpenLog = null,
    onOpenDetails = null,
    hand = null,
    stack = null,
  }: {
    /** the stack's short form, for a phone on its side (upright, the route draws it itself) */
    stack?: Snippet | null;
    view: View;
    seats: SeatInfo[];
    options?: CardOptions | null;
    seat?: number | null;
    stops?: Stops | null;
    onToggle?: ((step: string, side: TurnSide) => void) | null;
    mulligan?: boolean;
    controlsLive?: boolean;
    /** A live seated route supplies the one seat state every control delegates to. */
    controls?: {
      state: SeatPanelState;
      ctx: SeatCtx;
      table: string;
      match: number;
      onToggleOptions?: () => void;
    } | null;
    onOpenFlow?: (() => void) | null;
    /** opens the game log over the board */
    onOpenLog?: (() => void) | null;
    /** opens the drawer of stack, seats and match controls */
    onOpenDetails?: (() => void) | null;
    /** the viewer's hand fan, rendered at the width and peek the layout gives it */
    hand?: Snippet<[HandFit]> | null;
  } = $props();

  /** the width of that life total, px: it grows with their counters */
  let livesW = $state(198);
  /** its height, px: with many counters they take a second line */
  let livesH = $state(31);
  let stage = $state<HTMLElement | null>(null);
  let liveSplit = $state<number | null>(null);
  let stageW = $state(0);
  // A phone-width board caps hand cards so the fan fits across the screen.
  const phone = $derived(stageW > 0 && stageW <= 640);
  const handCardW = (handCardH: number): number => {
    const w = Math.round(handCardH * CARD_RATIO);
    return phone ? Math.min(w, Math.round(stageW / 3.4)) : w;
  };
  const own = $derived(seat !== null ? (view.players.find((p) => p.seat === seat) ?? null) : null);
  // A seated viewer always gets the hand row: it carries the seat box and the
  // action button even while the hand itself is empty or not supplied.
  const hasHand = $derived(own !== null);
  // A phone on its side, in a game of two: the turn and the action button float
  // over the bottom right corner, and the cards get the full width and height.
  const rival = $derived(own !== null && view.players.length === 2 ? (view.players.find((p) => p.seat !== own.seat) ?? null) : null);
  // With one opponent the seats need no names: a life total each, over the board.
  const duel = $derived(rival !== null && !mulligan);
  // On a phone the turn steps stand with the button that moves through them.
  const tracked = $derived(duel && form.compact && controlsLive && controls !== null);
  // A phone has each life total in the left corner of its own edge, and yours beside the hand, not on it.
  const corner = $derived(duel && form.compact);
  // A line between the boards is all that divides them there.
  const thin = $derived(corner && form.value === 'phone');
  const stripH = $derived(thin ? 9 : 40);
  const sideways = $derived(form.value === 'short' && rival !== null && !mulligan);
  // On a phone Undo and the menu have the top right corner; on its side the stack stands beside them while there is one.
  const COG_W = 92;
  const STACK_W = 154;
  const tail = $derived(sideways ? COG_W + (stack && view.stack.length > 0 ? STACK_W : 0) : 0);
  const landTail = $derived(sideways ? COG_W + (stack ? STACK_W : 0) : 0);

  // A phone's hand rests tucked and opens over the board: by a tap, or by
  // itself while the question is which of its cards to give up. A tap anywhere
  // else tucks it away, and so does a new question or a card leaving it, or a cast to pay for: the lands lie under it.
  const tucks = $derived(own !== null && (phone || sideways));
  const asked = $derived((own?.hand ?? []).some((c) => options?.byObj.get(c.id)?.some(isHandPick)));
  let choice = $state<boolean | null>(null);
  const handOpen = $derived(choice ?? asked);
  const occasion = $derived(`${asked}:${landTaps.paying}:${(own?.hand ?? []).map((c) => c.id).join()}`);
  $effect(() => {
    void occasion;
    choice = null;
  });
  function tuckAway(e: PointerEvent): void {
    if (tucks && handOpen && !asked && !(e.target as Element | null)?.closest?.('[data-hand-slot]')) choice = false;
  }
  const nameOf = (s: number) => seats[s]?.name || view.players.find((p) => p.seat === s)?.name || `Seat ${s}`;
</script>

{#snippet centreStrip()}
  <CentreStrip
    {view}
    {seats}
    {seat}
    {stops}
    {onToggle}
    {controls}
    {controlsLive}
    {onOpenFlow}
    {onOpenLog}
    {onOpenDetails}
    board={stage}
    onDrag={(v) => (liveSplit = v)}
    chip={!tracked && !(rival && (mulligan || (view.over && corner)))}
    thin={corner}
  />
{/snippet}
{#snippet seatBox(p: PlayerView, you: boolean)}
  <SeatBox
    player={p}
    name={nameOf(p.seat)}
    colour={seatColour(p.seat, seats)}
    active={view.active === p.seat}
    priority={actingSeat(view) === p.seat}
    glow={seatGlow(view, options, p.seat)}
    {options}
    {you}
  />
{/snippet}
{#snippet life(p: PlayerView, you: boolean)}
  <LifePuck
    player={p}
    name={nameOf(p.seat)}
    {you}
    active={view.active === p.seat}
    priority={actingSeat(view) === p.seat}
    glow={seatGlow(view, options, p.seat)}
    {options}
    line={corner}
  />
{/snippet}
{#snippet floating(p: PlayerView)}
  <div class="floating" data-own-counters><PlayerCounters player={p} /><ManaPool bare pool={p.pool} poolRestrictions={p.pool_restrictions} /></div>
{/snippet}
{#snippet tracker()}
  <TurnChip {view} whose={own !== null && view.active === own.seat ? 'yours' : `${nameOf(view.active)}'s`} {stops} {onToggle} next={passStep(view, controls?.state.passOption != null)} shape={sideways ? 'column' : 'row'} />
{/snippet}
{#snippet action()}
  {#if controlsLive && controls}
    <ActionCluster {view} {seats} state={controls.state} ctx={controls.ctx} tracker={tracked ? tracker : null} />
  {/if}
{/snippet}
{#snippet fan(handCardH: number)}
  {#if own && hand}
    {@render hand({ cardWidth: handCardW(handCardH), visible: !tucks ? layoutStore.profile.hand.visible : handOpen ? 1 : HAND_TUCK / handCardH, raise: !tucks && layoutStore.profile.hand.raise, twoRows: phone && handOpen, arc: !tucks || !handOpen, onOpen: tucks && !handOpen ? () => (choice = true) : null })}
  {/if}
{/snippet}
{#snippet sideColumn()}
  <div class="side-group" data-side-group>{@render action()}</div>
{/snippet}

<svelte:window onpointerdowncapture={tuckAway} />

<div class="board-stage" class:has-controls={controlsLive} class:beside={sideways} bind:this={stage} bind:clientWidth={stageW} data-board-stage>
  <AttackTrails {view} {options} {stage} />
  <Board {view} {seats} {options} {stripH} hand={hasHand} {mulligan} {liveSplit} ownHeader={own === null || mulligan} centre={centreStrip} side={sideways ? sideColumn : null} {duel} lead={sideways ? livesW + 4 : 0} {tail} {landTail} head={thin ? livesH + 3 : 0}>
    {#snippet below({ handCardH })}
      {#if corner && own && !(tucks && handOpen)}{@render floating(own)}{/if}
      {#if sideways}
        <div class="beside-hand" style:margin-right="{SIDE_W}px">
          {#if own}{@render life(own, true)}{/if}
          <div class="hand-slot" class:open={tucks && handOpen} data-hand-slot data-hand-state={handOpen ? 'open' : 'tucked'}>{@render fan(handCardH)}</div>
        </div>
      {:else}
        <div class="hand-row" class:duel>
          <div class="seat-slot">
            {#if own}{#if duel}{@render life(own, true)}{:else}{@render seatBox(own, true)}{/if}{/if}
          </div>
          <div class="hand-slot" class:open={tucks && handOpen} data-hand-slot data-hand-state={tucks ? (handOpen ? 'open' : 'tucked') : undefined}>{@render fan(handCardH)}</div>
          <div class="action-slot">{@render action()}</div>
        </div>
      {/if}
    {/snippet}
  </Board>
  {#if corner}<div class="cog">{#if controlsLive && controls}<UndoButton {seats} state={controls.state} ctx={controls.ctx} table={controls.table} match={controls.match} />{/if}<TableMenu logic={controlsLive ? (controls?.state ?? null) : null} {onOpenLog} onOpenOptions={onOpenFlow} {onOpenDetails} /></div>{/if}
  {#if sideways && stack && view.stack.length > 0}<div class="beside-cog" style:width="{STACK_W - 6}px" style:right="{COG_W}px">{@render stack()}</div>{/if}
  {#if corner && rival}
    <div class="lives" data-lives bind:offsetWidth={livesW} bind:offsetHeight={livesH} style:max-width="calc(100% - {sideways ? COG_W + STACK_W : COG_W + 4}px)">{@render life(rival, false)}</div>
  {:else if duel && rival}
    <div class="far-life">{@render life(rival, false)}</div>
  {/if}
</div>

<style>
  .board-stage {
    position: relative;
    width: 100%;
    height: 100%;
    min-width: 0;
    /* legacy lane tokens some fixtures still read */
    --phase-lane-h: 40px;
  }
  .hand-row {
    position: relative;
    display: grid;
    grid-template-columns: 10.5rem minmax(0, 1fr) 13.5rem;
    gap: var(--sp-2);
    height: 100%;
    padding: 0 var(--sp-2) var(--sp-2);
    align-items: end;
  }
  .seat-slot,
  .action-slot {
    position: relative;
    z-index: 8;
    align-self: end;
    min-width: 0;
  }
  .action-slot {
    display: flex;
    justify-content: flex-end;
  }
  .hand-slot {
    position: relative;
    height: 100%;
    min-width: 0;
    --own-seat-w: 0px;
  }
  /* A phone: three columns cannot fit, so the hand takes the full width and
     the seat box and action button share a row under it. */
  @media (max-width: 640px) {
    .hand-row {
      grid-template-columns: auto minmax(0, 1fr);
      grid-template-rows: minmax(0, 1fr) auto;
      gap: var(--sp-1) var(--sp-2);
      padding: 0 var(--sp-2) var(--sp-1);
    }
    .hand-slot { grid-column: 1 / -1; grid-row: 1; }
    .seat-slot { grid-column: 1; grid-row: 2; }
    .action-slot { grid-column: 2; grid-row: 2; }
  }
  /* the seat and the buttons stand in front of a tucked hand's lower half */
  @media (max-width: 640px) {
    .hand-row::after {
      content: '';
      grid-column: 1 / -1;
      grid-row: 2;
      z-index: 7;
      align-self: stretch;
      margin: 0 calc(var(--sp-2) * -1) calc(var(--sp-1) * -1);
      background: var(--felt);
    }
  }
  /* an open hand covers the board behind it, so the cards there do not show through the gaps */
  .hand-slot.open :global(.handtrack) {
    left: calc(var(--sp-2) * -1);
    right: calc(var(--sp-2) * -1);
    padding: 10px var(--sp-2) 0;
    background: var(--felt);
    border-top: 1px solid var(--edge-felt);
    pointer-events: auto;
  }
  /* A phone on its side: your life total in the corner, and the hand from there on. */
  .beside-hand { position: relative; display: flex; align-items: flex-end; height: 100%; padding: 0 4px 4px; }
  .beside-hand > :global(.puck) { flex: none; z-index: 8; }
  .beside-hand .hand-slot { flex: 1; margin: 0 var(--sp-2); }
  /* open, it needs that corner too, for as long as it is looked at */
  .beside-hand .hand-slot.open { position: absolute; inset: 0; z-index: 9; }
  /* Two players: your life total stands at the bottom middle, over the fan of your hand; on a phone at the left of the buttons. */
  .hand-row.duel { grid-template-columns: 13.5rem minmax(0, 1fr) 13.5rem; }
  .duel .hand-slot { grid-column: 2; grid-row: 1; }
  .duel .seat-slot { grid-column: 2; grid-row: 1; justify-self: center; }
  .duel .action-slot { grid-column: 3; }
  /* a card being read comes in front of it */
  .duel .hand-slot:has(:global(.card:is(:hover, .dragging))) { z-index: 9; }
  @media (max-width: 640px) {
    /* The main button has its width whatever stands beside it, so it is always in the same place. */
    .hand-row.duel { grid-template-columns: auto minmax(0, 1fr) clamp(100px, calc(48vw - 54px), 40%); column-gap: 6px; }
    .duel .hand-slot { grid-column: 1 / -1; }
    .hand-row.duel { grid-template-rows: minmax(0, 1fr) auto auto; }
    .hand-row.duel::after { grid-row: 2 / 4; }
    .duel .seat-slot { grid-column: 1; grid-row: 3; }
    /* what the action cluster holds stands beside it (ActionCluster) */
    .duel .action-slot { display: contents; }
  }
  @media (max-width: 340px) and (orientation: portrait) {
    .hand-row.duel { column-gap: 4px; }
  }
  /* The opponent's life total on a phone. */
  .lives {
    position: absolute;
    top: 3px;
    left: 4px;
    z-index: 8;
    display: grid;
    padding: 1px;
    border-radius: 10px;
    background: var(--felt-sunk);
  }
  /* level with the opponent's line at the left of the same edge */
  .cog { position: absolute; top: 1px; right: 6px; z-index: 8; display: flex; gap: 2px; }
  .beside-cog { position: absolute; top: 3px; z-index: 8; display: flex; height: 38px; }
  /* Your floating mana, over the edge of the hand it pays for. Gone while the hand is open over the lands: it would lie on the cards. */
  .floating {
    position: absolute;
    left: 50%;
    bottom: calc(100% + 3px);
    z-index: 9;
    display: flex;
    gap: 6px;
    transform: translateX(-50%);
    pointer-events: none;
  }
  .floating :global(.counter .word) { display: none; }
  .floating:has(> :global(*)) { padding: 3px 8px; border-radius: var(--radius-control); background: var(--felt-sunk); }
  .side-group { padding: 0 6px 3px 2px; }
  .far-life {
    position: absolute;
    top: 4px;
    left: 50%;
    z-index: 8;
    transform: translateX(-50%);
  }
</style>
