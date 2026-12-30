<script lang="ts">
  import type { SeatInfo, View } from '../protocol';
  import type { Stops, TurnSide } from '../lib/autopilot';
  import type { SeatCtx } from '../lib/seat';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { layoutStore } from '../lib/layouts.svelte';
  import { SPLIT_MAX, SPLIT_MIN } from '../lib/layoutprofile';
  import HotButtonStrip from './HotButtonStrip.svelte';
  import PhaseTrack from './PhaseTrack.svelte';
  import TurnChip from './TurnChip.svelte';
  import TableMenu from './TableMenu.svelte';
  import UndoButton from './UndoButton.svelte';
  import { form } from '../lib/formfactor.svelte';
  import { passStep } from '../lib/passlabel';

  /**
   * CentreStrip is the bar between the opponents and the viewer's board:
   * the turn label, the phase track with the seat's stops
   * dotted, the seat's prompt controls (the hot strip without its transport
   * tabs — the primary action cluster owns those), and the menu.
   *
   * It is also the SPLITTER: dragging the bar's empty felt moves the
   * opponents' share of the height (only the grid rows move while dragging;
   * the new split is saved on release), double-click resets it for the seat
   * count, and the grip is a keyboard separator (arrow keys) so dragging is
   * never required.
   */
  let {
    view,
    seats,
    seat = null,
    stops = null,
    onToggle = null,
    controls = null,
    controlsLive = false,
    onOpenFlow = null,
    onOpenLog = null,
    onOpenDetails = null,
    onDrag = null,
    board = null,
    chip = true,
    thin = false,
  }: {
    /** false when the turn steps stand with the action button instead */
    chip?: boolean;
    /** an upright phone at a table of two: a line; the menu stands in the corner (BoardStage) */
    thin?: boolean;
    view: View;
    seats: SeatInfo[];
    seat?: number | null;
    stops?: Stops | null;
    onToggle?: ((step: string, side: TurnSide) => void) | null;
    controls?: { state: SeatPanelState; ctx: SeatCtx; table: string; match: number; onToggleOptions?: () => void } | null;
    controlsLive?: boolean;
    onOpenFlow?: (() => void) | null;
    onOpenLog?: (() => void) | null;
    onOpenDetails?: (() => void) | null;
    /** a live split while dragging (null on release) */
    onDrag?: ((split: number | null) => void) | null;
    /** the board element the split is measured against */
    board?: HTMLElement | null;
  } = $props();

  const nameOf = (s: number) => seats[s]?.name || view.players.find((p) => p.seat === s)?.name || `Seat ${s}`;
  const whose = $derived(seat !== null && view.active === seat ? 'your turn' : `${nameOf(view.active)}'s turn`);
  // Combat is declared on the board and committed in the action corner; on a
  // phone's side column that bar needs the room these controls take.
  const declaring = $derived(form.value === 'short' && (controls?.state.active?.kind === 'attackers' || controls?.state.active?.kind === 'blockers'));
  const split = $derived(layoutStore.profile.table.split);

  let dragging = $state(false);
  let el = $state<HTMLElement | null>(null);
  function splitAt(clientY: number): number | null {
    const b = board?.getBoundingClientRect();
    const stripH = el?.getBoundingClientRect().height ?? 0;
    if (!b || b.height <= stripH) return null;
    const v = (clientY - b.top - stripH / 2) / (b.height - stripH);
    return Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, v));
  }
  function down(e: PointerEvent): void {
    // On a phone the bar is under the thumb; a slip must not resize the table.
    if (form.compact) return;
    if ((e.target as HTMLElement).closest('button, a, input, select, [role="toolbar"], [data-phase-track]')) return;
    dragging = true;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent): void {
    if (!dragging) return;
    const v = splitAt(e.clientY);
    if (v !== null) onDrag?.(v);
  }
  function up(e: PointerEvent): void {
    if (!dragging) return;
    dragging = false;
    const v = splitAt(e.clientY);
    onDrag?.(null);
    if (v !== null) layoutStore.setSplit(v);
  }
  function key(e: KeyboardEvent): void {
    if (e.key === 'ArrowUp') layoutStore.setSplit(split - 0.02);
    else if (e.key === 'ArrowDown') layoutStore.setSplit(split + 0.02);
    else if (e.key === 'Home') layoutStore.resetSplit(view.players.length);
    else return;
    e.preventDefault();
  }
</script>

<div
  class="centre-strip"
  class:dragging
  class:thin
  class:compact={form.compact}
  bind:this={el}
  role="presentation"
  data-centre-strip
  data-phase-lane
  onpointerdown={down}
  onpointermove={move}
  onpointerup={up}
  onpointercancel={up}
  ondblclick={(e) => { if (!(e.target as HTMLElement).closest('button')) layoutStore.resetSplit(view.players.length); }}
>
  {#if !form.compact && chip}
  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions (a focusable separator is the ARIA window-splitter pattern) -->
  <span
    class="grip"
    role="separator"
    tabindex="0"
    aria-orientation="horizontal"
    aria-label="Board split: drag, or use the arrow keys; Home resets"
    aria-valuemin={Math.round(SPLIT_MIN * 100)}
    aria-valuemax={Math.round(SPLIT_MAX * 100)}
    aria-valuenow={Math.round(split * 100)}
    title="Drag to share height between the boards; double-click resets"
    onkeydown={key}
  ></span>
  {/if}
  {#if !form.compact && chip}<span class="turn" class:yours={seat !== null && view.active === seat} data-turn-label title="Turn {view.turn || 1}">{whose.charAt(0).toUpperCase() + whose.slice(1)}</span>{/if}
  {#if form.compact && !chip}
    <!-- the turn is the colour of the steps by the Pass button, and of the life total whose turn it is -->
    <span class="spring"></span>
  {:else if form.compact}
    <div class="chip"><TurnChip {view} whose={seat !== null && view.active === seat ? 'yours' : `${nameOf(view.active)}'s`} stops={seat === null ? null : stops} {onToggle} /></div>
  {:else if !chip}
    <span class="spring"></span>
  {:else}
    <div class="track" data-centre-instrument>
      <PhaseTrack {view} {seats} {seat} {stops} {onToggle} next={controlsLive ? passStep(view, controls?.state.passOption != null) : null} />
    </div>
  {/if}
  {#if controlsLive && controls}
    <div class="controls" class:combat={declaring}>
      <HotButtonStrip {view} {seats} state={controls.state} ctx={controls.ctx} table={controls.table} match={controls.match} onToggleOptions={controls.onToggleOptions} transport={false} />
    </div>
  {/if}
  {#if !thin}
    {#if controlsLive && controls}<UndoButton {seats} state={controls.state} ctx={controls.ctx} table={controls.table} match={controls.match} />{/if}
    <TableMenu logic={controlsLive ? (controls?.state ?? null) : null} {onOpenLog} onOpenOptions={onOpenFlow} {onOpenDetails} />
  {/if}
</div>

<style>
  .centre-strip {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    height: 100%;
    padding: 0 var(--sp-3);
    border-top: 1px solid var(--edge-felt);
    border-bottom: 1px solid var(--edge-felt);
    background: none;
    cursor: row-resize;
    user-select: none;
    touch-action: none;
  }
  .centre-strip.dragging {
    border-color: var(--primary);
  }
  .grip {
    position: absolute;
    top: -3px;
    left: 50%;
    width: 44px;
    height: 5px;
    transform: translateX(-50%);
    border-radius: var(--radius);
    background: var(--edge-inst);
  }
  .grip:focus-visible,
  .centre-strip:hover .grip {
    background: var(--primary);
  }
  .turn {
    flex: none;
    display: inline-flex;
    align-items: baseline;
    gap: 0.35em;
    font-family: var(--font-ui);
    font-weight: 600;
    font-size: var(--t-14);
    color: var(--turn-theirs);
    cursor: auto;
  }
  .turn.yours { color: var(--turn-yours); }
  .track {
    flex: 1 1 auto;
    min-width: 0;
    cursor: auto;
  }
  .controls {
    flex: none;
    height: 100%;
    display: flex;
    align-items: center;
    cursor: auto;
    --hot-strip-h: 1.75rem;
  }
  /* The hot strip's tabs hang from the old phase row; in the strip they are
     free-standing buttons. */
  .controls :global(.hot-strip .tab),
  .controls :global(.hot-strip .mode-chip) {
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
  }
  .controls :global(.hot-strip) {
    gap: 4px;
  }
  /* A phone: turn, step, Auto, Actions, menu, each a full-height target. */
  .centre-strip.compact {
    gap: 6px;
    padding: 0 6px;
    cursor: auto;
    touch-action: auto;
  }
  .chip { flex: 1 1 auto; min-width: 0; display: grid; }
  /* Auto and the list of actions are in the menu (the options on a
     computer) and a choice is confirmed where it is asked. Here only what is out
     of the ordinary shows: Auto off or paused, or turns being passed. */
  .compact .controls { --hot-strip-h: 34px; }
  .controls :global(.mode-chip.on:not(.run)),
  .controls :global([data-hot-tab]) { display: none; }
  :global(main:has(.inline-slot > *)) .compact .chip { flex: 0 0 34%; }
  .spring { flex: 1 1 0; }
  .centre-strip.compact.thin { height: 1px; margin-top: 4px; padding: 0 6px; border-bottom: 0; overflow: visible; }
  .thin .controls { flex: none; }
  :global(html[data-form='phone']) .thin .controls { order: -2; }
  .compact .turn { padding-left: 8px; }
  /* still mounted: the strip owns the seat's polling and hotkeys */
  .controls.combat { display: none; }
  @media (max-width: 78rem) {
    .centre-strip {
      gap: var(--sp-2);
      padding: 0 var(--sp-2);
    }
  }
</style>
