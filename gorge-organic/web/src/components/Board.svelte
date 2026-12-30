<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { View, SeatInfo, CardView } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import { form } from '../lib/formfactor.svelte';
  import { arrangeTable, type SeatCell } from '../lib/tablearrange';
  import { combatSplits } from '../lib/prompts/combat';
  import { phoneRows, shortRows, splitAround, regionRows, rowScaleOf, slotUnits, type BoardRow } from '../lib/boardregions';
  import { PILE_SHRINK, GAP, SLIM_ROW_H, SECONDARY_ROW_SCALE, seatSize, boardCardW, CARD_RATIO, phoneHeights, shareOpponentSize, shortHeights, splitHeights, HEADER_H, STRIP_HEADER_H, STRIP_PAD, type RegionDemand, type SeatSize, SIDE_W } from '../lib/cardsizing';
  import { actingSeat, visibleHand } from '../lib/board';
  import { tuckedCards } from '../lib/tucked';
  import { passiveBandH, passiveFaceH, stripHand } from '../lib/passivehand';
  import { rowCount } from '../lib/layoutprofile';
  import { layoutStore } from '../lib/layouts.svelte';
  import { seatColour } from '../lib/colours';
  import { seatGlow } from '../lib/seatglow';
  import Quadrant, { type PassiveHandSpec } from './Quadrant.svelte';

  /**
   * Board is the table: the opponents' area, the centre strip, the viewer's
   * own board and the hand row, as one CSS grid whose row heights come from
   * cardsizing.splitHeights. Seats are placed by the ONE arrangement function
   * (lib/tablearrange) and sized by the sizing rules — every full-size
   * opponent shares the smallest opponent card size, the viewer's board is
   * sized on its own. The board is measured once (bind:clientWidth/Height);
   * everything else is arithmetic, so dragging the centre bar re-computes
   * numbers rather than re-measuring. An SSR render (no measurement) lays the
   * table out at a nominal 1280×760.
   *
   * The centre strip and the hand row are snippets the stage passes in, so
   * this component knows seats and sizes, not controls. During the mulligan
   * round the strip moves to the top and there is no hand row (the opening
   * hand owns the board centre).
   *
   * The Arrows overlay is mounted at the table root (Table.svelte), not here:
   * the felt clips its content and an arrow must reach the rail.
   *
   * A SPECTATOR (no seat of their own at this table) sees every hand the
   * server exposed as a passive fan of card faces in that seat's own panel
   * (PassiveHandFan, lib/passivehand). Exposure is read from the projected
   * hand alone — visibleHand(player) is null for a redacted hand, so a public
   * spectator gets no fan, and hand_size is never consulted. A seated viewer
   * gets none either: their own hand is the interactive HandFan in the hand
   * row, and an opponent's hand is never drawn here. The band is taken out of
   * the panel BEFORE its rows are sized, so a hand never covers a permanent.
   */
  let {
    view,
    seats,
    options = null,
    centre = null,
    below = null,
    stripH = 0,
    hand = false,
    mulligan = false,
    liveSplit = null,
    ownHeader = null,
    side = null,
    tail = 0,
    landTail = tail,
    duel = false,
    lead = 0,
    head = 0,
  }: {
    /** you and one opponent: life totals float over the boards (BoardStage), so no header bars and no pile columns */
    duel?: boolean;
    /** a phone: the width of the two life totals in the top left corner; the opponent's far row starts beside them */
    lead?: number;
    /** an upright phone: their height; the opponent's board starts under them */
    head?: number;
    /** a phone on its side: the turn steps and buttons, over the bottom right corner (BoardStage decides when) */
    side?: Snippet | null;
    /** then also: room kept clear at the right of the opponent's far row, px, for the menu and the stack */
    tail?: number;
    /** the most `tail` can be (Quadrant) */
    landTail?: number;
    /** draw a header bar on the bottom seat; default: only when the viewer is not that seat (a spectator). The stage turns it off when a seat box names the seat instead. */
    ownHeader?: boolean | null;
    /** the centre bar's split while it is being dragged: only the grid rows follow it */
    liveSplit?: number | null;
    view: View;
    seats: SeatInfo[];
    options?: CardOptions | null;
    centre?: Snippet | null;
    below?: Snippet<[{ height: number; handCardH: number }]> | null;
    stripH?: number;
    /** whether the viewer's hand row is drawn */
    hand?: boolean;
    mulligan?: boolean;
  } = $props();

  let w = $state(0);
  let h = $state(0);
  /**
   * The opponent's life total and card counts stand at the top middle, so
   * their far row leaves that much room there. A phone has both players' in the
   * top left corner instead (`lead`).
   */
  const LIFE_W = $derived(form.compact ? 10 : 200);
  const boardW = $derived(w > 0 ? w : 1280);
  const W = $derived(boardW);
  const H = $derived(h > 0 ? h : 760);
  const profile = $derived(layoutStore.profile);
  // An upright phone has its own split (phoneHeights): the seat box and the
  // action button sit under the hand (BoardStage).
  const upright = $derived(form.value === 'phone' && !side);
  // However many counters stand there, the cards keep a third of the row.
  const leadW = $derived(duel ? Math.min(lead, Math.round((W * 2) / 3)) : 0);

  // Focus is per table and per session: which opponent matters changes every game.
  let focus = $state<number | null>(null);

  const arr = $derived(arrangeTable(view.players.map((p) => p.seat), view.viewer, profile.table.arrangement, focus));
  const byseat = $derived(new Map(view.players.map((p) => [p.seat, p])));
  const heights = $derived(side ? shortHeights(H) : upright && hand && !mulligan ? phoneHeights(H, stripH, head) : splitHeights({
    boardH: H,
    stripH,
    split: arr.opponents.length === 0 ? 0 : profile.table.split,
    ownRows: 1 + (rowCount(profile) - 1) * SECONDARY_ROW_SCALE,
    hand: hand && !mulligan,
    handVisible: profile.hand.visible,
    handScale: profile.hand.scale,
  }));

  // While the centre bar is dragged only the grid rows move (update only
  // CSS while dragging); card sizes follow on release.
  const gridHeights = $derived(side || upright || liveSplit === null || arr.opponents.length === 0 ? heights : splitHeights({
    boardH: H,
    stripH,
    split: liveSplit,
    ownRows: 1 + (rowCount(profile) - 1) * SECONDARY_ROW_SCALE,
    hand: hand && !mulligan,
    handVisible: profile.hand.visible,
    handScale: profile.hand.scale,
  }));

  const OPP_GAP = 8;
  const colCount = $derived(Math.max(1, ...arr.cells.map((c) => c.col)));
  const rowCountOpp = $derived(Math.max(1, ...arr.cells.map((c) => c.row + c.rowSpan - 1)));

  const strips = $derived(new Set(arr.cells.filter((c) => c.strip).map((c) => c.seat)));
  const tucked = $derived(tuckedCards(view.players, strips));
  const blocking = $derived(combatSplits(view, options?.picked));
  function rowsFor(seat: number, strip: boolean): BoardRow[] {
    const p = byseat.get(seat);
    const rows = regionRows(p?.battlefield ?? [], profile, { stacking: profile.cards.stacking, creaturesOnly: strip, tucked, blocking });
    const shaped = side ? shortRows(rows) : upright && !strip ? phoneRows(rows) : rows;
    const far = shaped[shaped.length - 1];
    if (!duel || seat === arr.own || shaped.length < 2 || far.some((s) => s.key === 'creatures')) return shaped;
    return [...shaped.slice(0, -1), splitAround(far, form.compact)];
  }
  function demands(rows: BoardRow[], seat: number): RegionDemand[][] {
    // a focus side strip draws no command zone (its header counts stand in)
    const cmd = strips.has(seat) ? 0 : (byseat.get(seat)?.commanders?.length ?? 0);
    // On a phone a row of lands shrinks on its own (cardsizing PILE_SHRINK); it does not make the creatures small.
    const least = form.compact ? PILE_SHRINK : 1;
    return rows.map((r) => r.map((s) => ({ weight: s.weight, units: s.key === 'creatures' ? slotUnits(s, tucked) + cmd : slotUnits(s, tucked) * least })));
  }
  /** a slim row has a height of its own: the cards are sized from the rows that are left */
  function sized(rows: BoardRow[]): { rows: BoardRow[]; slimH: number } {
    const big = rows.filter((r) => !r.some((s) => s.slim));
    return { rows: big, slimH: (rows.length - big.length) * (SLIM_ROW_H + GAP) };
  }
  function scalesOf(rows: BoardRow[]): number[] {
    return rows.map(rowScaleOf);
  }
  function cellBox(c: SeatCell): { w: number; h: number } {
    if (arr.mode === 'focus') {
      const mainW = ((W - OPP_GAP) * 2.2) / 3.2;
      const k = Math.max(1, rowCountOpp);
      return c.strip ? { w: W - OPP_GAP - mainW, h: (heights.oppH - (k - 1) * OPP_GAP) / k } : { w: mainW, h: heights.oppH };
    }
    return { w: (W - (colCount - 1) * OPP_GAP) / colCount, h: (heights.oppH - (rowCountOpp - 1) * OPP_GAP) / rowCountOpp };
  }

  const oppRows = $derived(arr.cells.map((c) => rowsFor(c.seat, c.strip)));

  // The spectator's passive hands. `exposed` is the one visibility gate: a
  // seated viewer never gets one, and a spectator only for a hand the server
  // actually sent.
  function exposed(seat: number): CardView[] | null {
    if (arr.seated) return null;
    const p = byseat.get(seat);
    return p ? visibleHand(p) : null;
  }
  // Every full-size panel's fan shares the smallest face any of them asks
  // for, so the hands read evenly across the table.
  const handFaceH = $derived.by((): number => {
    const asks = arr.cells.filter((c) => !c.strip && exposed(c.seat) !== null).map((c) => passiveFaceH(cellBox(c).h));
    if (arr.own !== null && exposed(arr.own) !== null) asks.push(passiveFaceH(heights.ownH));
    return asks.length > 0 ? Math.min(...asks) : 0;
  });
  function handSpec(seat: number, at: 'top' | 'bottom', panelW: number): PassiveHandSpec | null {
    const cards = exposed(seat);
    if (cards === null) return null;
    return { cards, faceH: handFaceH, band: passiveBandH(handFaceH), at, width: panelW - GAP * 2 };
  }
  function stripSpec(seat: number, b: { w: number; h: number }): PassiveHandSpec | null {
    const cards = exposed(seat);
    if (cards === null) return null;
    const sh = stripHand(b.w, b.h - STRIP_HEADER_H - STRIP_PAD * 2, cards.length);
    return { cards, faceH: sh.faceH, band: sh.bandW, at: 'side', width: sh.bandW };
  }
  const oppHands = $derived(arr.cells.map((c) => (c.strip ? stripSpec(c.seat, cellBox(c)) : handSpec(c.seat, 'top', cellBox(c).w))));
  const ownHand = $derived(arr.own === null ? null : handSpec(arr.own, 'bottom', W));

  /** a seat's size by its own rows: what a focus side strip uses, and the pile column of the rest */
  const oppRaw = $derived.by((): SeatSize[] => {
    const raw = arr.cells.map((c, i) => {
      const b = cellBox(c);
      const hand = oppHands[i];
      // A rim band takes height from the panel, a strip's side band width.
      const panelW = hand?.at === 'side' ? b.w - hand.band - GAP : b.w;
      const panelH = hand && hand.at !== 'side' ? b.h - hand.band : b.h;
      const fit = sized(oppRows[i]);
      return seatSize({ panelW, panelH: panelH - fit.slimH - head, header: !side && !duel, piles: !duel, tiles: side !== null || upright, strip: c.strip, rows: demands(fit.rows, c.seat), scales: c.strip ? undefined : scalesOf(fit.rows), artBelow: profile.cards.artBelow });
    });
    return shareOpponentSize(raw, arr.cells.map((c) => c.strip), profile.cards.artBelow);
  });
  /**
   * Every nonland card on the table is one size (cardsizing boardCardW), taken
   * from the screen, so a card never shrinks because others arrived.
   */
  const cardW = $derived.by((): number => {
    const bar = (header: boolean) => (header ? HEADER_H : 0);
    const seatH = arr.cells.flatMap((c, i) => {
      if (c.strip) return [];
      const hand = oppHands[i];
      return [cellBox(c).h - (hand && hand.at !== 'side' ? hand.band : 0) - head - bar(!side && !duel)];
    });
    if (arr.own !== null) seatH.push(heights.ownH - (ownHand?.band ?? 0) - bar(showOwnHeader));
    return boardCardW({ form: side ? 'short' : upright ? 'phone' : 'desk', seatH, boardW: W });
  });
  function atCardW(s: SeatSize): SeatSize {
    return { ...s, cardW, cardH: Math.round(cardW / CARD_RATIO), compact: cardW < profile.cards.artBelow };
  }
  const oppSizes = $derived(oppRaw.map((s, i) => (arr.cells[i].strip ? s : atCardW(s))));
  const showOwnHeader = $derived(ownHeader ?? !arr.seated);
  const ownRows = $derived(arr.own === null ? [] : rowsFor(arr.own, false));
  // Only the slim row under your creatures makes room for the buttons; without one, nothing else stands so low.
  const ownPad = $derived(side && sized(ownRows).slimH === 0 ? SLIM_ROW_H + GAP : 0);
  const ownSize = $derived(arr.own === null ? null : atCardW(seatSize({
    panelW: W,
    panelH: heights.ownH - (ownHand?.band ?? 0) - sized(ownRows).slimH - ownPad,
    header: showOwnHeader,
    tiles: side !== null || upright,
    piles: !duel,
    strip: false,
    rows: demands(sized(ownRows).rows, arr.own),
    scales: scalesOf(sized(ownRows).rows),
    artBelow: profile.cards.artBelow,
  })));
  const mirrored = $derived(profile.table.orientation === 'mirrored');
  const nameOf = (seat: number) => seats[seat]?.name || byseat.get(seat)?.name || `Seat ${seat}`;
</script>

<div
  class="board"
  class:mulligan
  class:bare={mulligan && view.players.length === 2}
  class:with-side={side !== null}
  bind:clientWidth={w}
  bind:clientHeight={h}
  style:grid-template-rows={side
    ? `${heights.oppH}px ${heights.ownH}px ${heights.handH}px`
    : mulligan
    ? `${stripH}px ${gridHeights.oppH}px minmax(0, 1fr)`
    : `${gridHeights.oppH}px ${stripH}px ${gridHeights.ownH}px ${gridHeights.handH}px`}
  data-arrangement={arr.mode}
  data-seat-count={view.players.length}
>
  <div class="opps" style:grid-template-columns={arr.columns} style:grid-template-rows={arr.rows} data-opponents>
    {#each arr.cells as c, i (c.seat)}
      {@const p = byseat.get(c.seat)}
      {#if p}
        <div class="cell" class:strip={c.strip} style:grid-column="{c.col}" style:grid-row="{c.row} / span {c.rowSpan}" style:padding-top={head > 0 ? `${head}px` : undefined} data-cell-seat={c.seat}>
          <Quadrant
            player={p}
            colour={seatColour(p.seat, seats)}
            name={nameOf(p.seat)}
            stack={view.stack}
            {options}
            rows={oppRows[i]}
            {tucked}
            size={oppSizes[i]}
            {mirrored}
            header={!side && !duel}
            greyLost={!duel}
            middle={duel ? LIFE_W : 0}
            lead={leadW}
            {tail}
            {landTail}
            strip={c.strip}
            active={view.active === p.seat}
            priority={actingSeat(view) === p.seat}
            glow={seatGlow(view, options, p.seat)}
            onFocus={c.strip ? () => (focus = c.seat) : null}
            passiveHand={oppHands[i]}
          />
        </div>
      {/if}
    {/each}
  </div>
  {#if side}
    <div class="midline" style:top="{heights.oppH}px">{@render centre?.()}</div>
    <div class="side" style:width="{SIDE_W}px">{@render side()}</div>
  {:else}
    <div class="centre">{@render centre?.()}</div>
  {/if}
  <div class="own" data-own-board style:padding-bottom={ownPad > 0 ? `${ownPad}px` : undefined}>
    {#if arr.own !== null && byseat.get(arr.own) && ownSize}
      {@const p = byseat.get(arr.own)!}
      <Quadrant
        player={p}
        colour={seatColour(p.seat, seats)}
        name={nameOf(p.seat)}
        stack={view.stack}
        {options}
        rows={ownRows}
        {tucked}
        size={ownSize}
        tail={side ? SIDE_W : 0}
        header={showOwnHeader}
        greyLost={!duel}
        active={view.active === p.seat}
        priority={actingSeat(view) === p.seat}
        glow={seatGlow(view, options, p.seat)}
        passiveHand={ownHand}
      />
    {/if}
  </div>
  {#if !mulligan}
    <div class="below">{@render below?.({ height: heights.handH, handCardH: heights.handCardH })}</div>
  {/if}
</div>

<style>
  .board {
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    width: 100%;
    height: 100%;
    min-width: 0;
    /* clip, not hidden: a hidden box is still a scroll container, and a
       raised hand card taking focus scrolled the whole board up under the
       top seat's header bar. */
    overflow: clip;
  }
  .opps {
    display: grid;
    gap: 8px;
    min-height: 0;
    padding: 0 0 0 0;
  }
  /* Nothing is in play yet, and your opening hand has the screen to itself. */
  .board.bare :is(.opps, .own) { visibility: hidden; }
  .board.bare .centre :global(.centre-strip) { border-color: transparent; cursor: auto; }
  .board.mulligan .opps { grid-row: 2; }
  .board.mulligan .centre { grid-row: 1; }
  .board.mulligan .own { grid-row: 3; }
  /* A phone on its side: both boards from edge to edge, the turn steps and buttons
     over the corner, level with your lands and your hand, which stop short of them. */
  .side { position: absolute; right: 0; bottom: 0; z-index: 9; }
  .midline { position: absolute; left: 0; right: 0; z-index: 7; height: 0; pointer-events: none; }
  .midline :global(.centre-strip.compact.thin) { border: 0; }
  .midline :global(button) { pointer-events: auto; }
  .with-side > .own { border-top: 1px solid var(--edge-felt); }
  .cell {
    min-width: 0;
    min-height: 0;
  }
  .centre {
    position: relative;
    z-index: 7;
    min-width: 0;
  }
  .own {
    box-sizing: border-box;
    min-height: 0;
    min-width: 0;
  }
  .below {
    position: relative;
    min-height: 0;
    min-width: 0;
    z-index: 6;
  }
</style>
