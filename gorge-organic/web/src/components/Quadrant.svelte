<script lang="ts" module>
  import type { CardView } from '../protocol';

  /**
   * PassiveHandSpec is a spectator's passive hand for this seat, sized by
   * Board (lib/passivehand): the exposed cards, one face's height, the band's
   * extent taken from the panel (a height at the rim, a width at a strip's
   * side) and the room the fan may use.
   */
  export interface PassiveHandSpec {
    cards: CardView[];
    faceH: number;
    band: number;
    at: 'top' | 'bottom' | 'side';
    width: number;
  }
</script>

<script lang="ts">
  import type { PlayerView, StackView } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import { heldWidth, tuckedCards, type TuckedCards } from '../lib/tucked';
  import { partTapped, TURNED_BESIDE, regionRows, rowScaleOf, slotScale, type BoardRow, type RegionSlot } from '../lib/boardregions';
  import { rowFit, GAP, TAPPED_TILE, type SeatSize, ROW_PAD, SLIM_ART, SLIM_ROW_H, SLIM_W, TILE_CHROME } from '../lib/cardsizing';
  import { ANCHOR_LABELS, ORDER_LABELS, REGION_LABELS, type Overflow } from '../lib/layoutprofile';
  import type { SeatGlow } from '../lib/seatglow';
  import { stackIdentical } from '../lib/board';
  import { landCluster, spreadLands, type Spread } from '../lib/landspread';
  import { layoutStore } from '../lib/layouts.svelte';
  import { rowScroll } from '../lib/rowscroll';
  import CardStack from './CardStack.svelte';
  import CommandArea from './CommandArea.svelte';
  import SeatHeader from './SeatHeader.svelte';
  import ZonePiles from './ZonePiles.svelte';
  import PassiveHandFan from './PassiveHandFan.svelte';

  /**
   * Quadrant is ONE seat's panel on the table (the name predates the 2–8
   * seat arrangement; it is no longer a quarter of anything): an optional
   * header bar, the zone-piles column, and the board template's rows of
   * regions (lib/boardregions). It has no rules knowledge: grouping,
   * ordering and stacking come from regionRows, sizes from cardsizing, and
   * placement on the table from Board's one arrangement function.
   *
   * Every seat uses the viewer's template, so an opponent's creatures are
   * always where the viewer expects them. `mirrored` flips the row order so
   * row 1 (creatures, by default) sits nearest the centre on the far side of
   * the table — the default orientation; "same as mine" leaves it unflipped.
   *
   * The command zone draws at the front of the creatures region,
   * never in the piles column, so a castable commander
   * cannot be hidden when the column collapses.
   *
   * The keyed-each key is each group's RENDER key (the lead object's id), not
   * the mutable stacking key: a changing DOM key unmounts the tile and closes
   * an inspector the reader had open.
   *
   * `passiveHand` is a spectator's view of this seat's hand (Board decides who
   * gets one and sizes it): a band of read-only card faces along the seat's
   * rim — under the header for a seat across the table, along the bottom for
   * the seat drawn at the bottom — or at the right end of a focus side strip.
   * The band is a sibling of the rows, never over them.
   */
  let {
    player,
    colour,
    name = '',
    stack = [],
    options = null,
    rows = null,
    tucked = null,
    size = null,
    mirrored = false,
    middle = 0,
    lead = 0,
    tail = 0,
    landTail = tail,
    header = false,
    greyLost = true,
    strip = false,
    active = false,
    priority = false,
    glow = { target: false, attacked: false },
    onFocus = null,
    passiveHand = null,
  }: {
    player: PlayerView;
    colour: string;
    name?: string;
    stack?: StackView[];
    options?: CardOptions | null;
    /** the seat's template rows; computed from the layout store when absent */
    rows?: BoardRow[] | null;
    /** the whole table's tucked cards (an Aura may lie under another seat's permanent); this seat's alone when absent */
    tucked?: TuckedCards | null;
    /** the seat's computed card size; a nominal size when absent (SSR, fixtures) */
    size?: SeatSize | null;
    mirrored?: boolean;
    /** room kept clear in the middle of the far row, px: a life total stands there */
    middle?: number;
    /** room kept clear at the left of the far row, px: a phone's life totals stand there */
    lead?: number;
    /** room kept clear at the right of the far row, px: a phone on its side has its menu, stack or buttons there */
    tail?: number;
    /** the most `tail` can be: the lands leave that much from the start, or each spell on the stack would regroup them */
    landTail?: number;
    header?: boolean;
    /** grey out a player who has lost; off in a two-player game, where that is the final board and worth reading */
    greyLost?: boolean;
    strip?: boolean;
    active?: boolean;
    priority?: boolean;
    glow?: SeatGlow;
    onFocus?: (() => void) | null;
    passiveHand?: PassiveHandSpec | null;
  } = $props();

  const profile = $derived(layoutStore.profile);
  const table = $derived(tucked ?? tuckedCards([player]));
  /** the rows with every pile that alike permanents make; `board` is what is drawn, its lands spread out where they fit */
  const piled = $derived(rows ?? regionRows(player.battlefield ?? [], profile, { stacking: profile.cards.stacking, creaturesOnly: strip, tucked: table }));
  /** the commander tile's caption (name + zone) under its face, px */
  const CMD_CAPTION = 32;
  const NOMINAL: SeatSize = { cardH: 145, cardW: 104, compact: false, pileW: 0, rowsW: 1200 };
  const sz = $derived(size ?? NOMINAL);
  const overflow = $derived<Overflow>(profile.cards.overflow);
  /** a commander's face, narrow enough that it and its caption are no taller than a card in play */
  const cmdCardW = $derived(Math.max(24, Math.round((((sz.cardW * 457) / 626 + TILE_CHROME - CMD_CAPTION) * 63) / 88)));
  const who = $derived(name || player.name || `Seat ${player.seat}`);

  const TILE_FRAME = 3;
  const PAIR_GAP = 8;
  /** the number of a tapped pile stands out past its turned corner */
  const TURNED_NUMBER = 6;
  const turnedNumber = (g: RegionSlot['groups'][number]) => (g.cards.filter((c) => c.tapped).length > 1 ? TURNED_NUMBER : 0);
  /** an open pile's own padding, the mark that closes it and the gap before it (CardStack) */
  const OPEN_EXTRA = 36;
  /** the piles opened to their members, by render key */
  const open = $state<Record<string, boolean>>({});
  const isOpen = (g: RegionSlot['groups'][number]) => g.cards.length > 1 && open[g.render] === true;
  /** the width one group takes: a tapped tile leans, a part-tapped pile is two side by side */
  function groupWidth(slot: RegionSlot, i: number, cw: number): number {
    const g = slot.groups[i];
    if (isOpen(g)) return g.cards.reduce((s, c) => s + (c.tapped ? cw * TAPPED_TILE : cw) + TILE_FRAME, 0) + (g.cards.length - 1) * PAIR_GAP + OPEN_EXTRA;
    const w = g.cards.every((c) => c.tapped) ? cw * TAPPED_TILE : cw;
    // The coloured frame is outside the picture's width; so is the gap between two piles (CardStack).
    const beside = partTapped(g.cards) ? cw * TURNED_BESIDE + PAIR_GAP + TILE_FRAME : 0;
    return w + TILE_FRAME + turnedNumber(g) + beside + cw * heldWidth(table.under.get(g.cards[0].id));
  }
  const isSlim = (row: BoardRow) => row.some((s) => s.slim);
  /** a card's width in a row or one of its regions: only lands are smaller than the rest (boardregions slotScale) */
  function rowCardW(row: BoardRow, slot?: RegionSlot): number {
    if (slot?.slim || (!slot && isSlim(row))) return SLIM_W;
    return Math.max(16, Math.round(sz.cardW * (strip ? 1 : slot ? slotScale(slot) : rowScaleOf(row))));
  }
  function rowGrow(row: BoardRow): number {
    const h = strip ? 1 : rowScaleOf(row);
    // A tile's name line is the same height at every size.
    return sz.tiles ? (sz.cardW * h * 457) / 626 + TILE_CHROME : sz.cardH * h + ROW_PAD;
  }
  /** the height a row has left above an art tile (its name line, the art, the frame), for the strips of the cards under it */
  function tuckRoom(row: BoardRow): number {
    return Math.max(0, Math.round((sz.rowH ?? rowGrow(row)) - (rowCardW(row) * 457) / 626 - 24));
  }
  /** what a row of an art-tile board gets of the height, as the flex layout below shares it out */
  function rowHeight(row: BoardRow): number {
    const all = piled.reduce((s, r) => s + rowGrow(r), 0) || 1;
    return (((sz.rowsH ?? 0) - (piled.length - 1) * GAP) * rowGrow(row)) / all - 4;
  }
  const isFar = (row: BoardRow, ri: number) => ri === piled.length - 1 && piled.length > 1 && !row.some((s) => s.key === 'creatures');
  /** whether a row's regions stand side by side; else a life total parts them */
  const together = (clear: number) => clear <= GAP * 4;
  /** a region's share of its row by weight */
  function shareOf(row: BoardRow, slot: RegionSlot, clear: number): number {
    const total = row.reduce((s, r) => s + r.weight, 0) || 1;
    return ((sz.rowsW - clear - (row.length - 1) * GAP) * slot.weight) / total;
  }
  /** a scrolling region's own padding, and that of all the rows (the styles below) */
  const REGION_PAD = 12;
  const ROWS_PAD = 8;
  /** more room between two clusters of lands */
  const CLUSTER_GAP = 8;
  /** what the lands may take of their row: all that the other permanents leave, or their share of it */
  function landRoom(row: BoardRow, slot: RegionSlot, ri: number): number {
    const far = isFar(row, ri);
    const clear = far ? middle : 0;
    const share = shareOf(row, slot, far ? clear + lead + landTail : 0);
    if (overflow !== 'scroll') return share;
    if (!together(clear) || row.some((s) => s.key === 'creatures')) return share - ROWS_PAD - REGION_PAD;
    const all = sz.rowsW - ROWS_PAD - (far ? lead + landTail : 0);
    const others = row.find((s) => s.key === 'others');
    if (!others) return all - REGION_PAD;
    const beside = Math.max(clear, GAP) + REGION_PAD;
    if (others.groups.length === 0) return all - beside - REGION_PAD;
    const cw = rowCardW(row, others);
    const width = (gs: RegionSlot['groups'], tiles: (g: RegionSlot['groups'][number]) => number) => gs.reduce((s, g) => s + tiles(g) * (cw * (1 + heldWidth(table.under.get(g.cards[0].id))) + TILE_FRAME + GAP), 0);
    // Alike cards stand apart once some are tapped, and those new this turn from the rest: room for
    // every such pile is kept, so tapping one moves no land.
    const alike = stackIdentical(others.groups.flatMap((g) => g.cards), { ignoreTapped: true, ignoreSummonSick: true, hosts: table.under });
    const taken = Math.max(width(others.groups, () => 1), width(alike, (g) => {
      const fresh = g.cards.filter((c) => c.summon_sick).length;
      return Math.min(2, fresh) + Math.min(2, g.cards.length - fresh);
    }));
    return all - beside - Math.max(taken, sz.cardW + 28) - REGION_PAD;
  }
  // The last answer, whose piles spreadLands keeps while the window and the cards keep their size.
  // Asked again with its own answer it gives the same one, so this is no state to react to.
  let lastSpread: Spread | null = null;
  let lastSize = '';
  const lands = $derived.by(() => {
    const ri = piled.findIndex((r) => r.some((s) => s.key === 'lands' && s.groups.length > 0));
    const slot = piled[ri]?.find((s) => s.key === 'lands' && s.groups.length > 0);
    if (!slot) return null;
    const cw = rowCardW(piled[ri], slot);
    const at = `${sz.rowsW} ${cw}`;
    if (at !== lastSize) lastSpread = null;
    lastSize = at;
    const entry = new Map((player.battlefield ?? []).map((c, i) => [c.id, i]));
    lastSpread = spreadLands(slot.groups, {
      room: landRoom(piled[ri], slot, ri),
      // An art tile leans when it is tapped and takes no more of the row.
      single: (c) => cw * (1 + heldWidth(table.under.get(c.id))) + TILE_FRAME,
      pile: () => cw * (1 + TURNED_BESIDE) + 2 * TILE_FRAME + PAIR_GAP + TURNED_NUMBER,
      gap: GAP,
      clusterGap: overflow === 'scroll' ? CLUSTER_GAP : 0,
    }, (c) => entry.get(c.id) ?? c.id, lastSpread);
    return lastSpread;
  });
  const board = $derived(piled.map((row) => row.map((s) => (s.key === 'lands' && s.groups.length > 0 && lands ? { ...s, groups: lands.groups } : s))));
  // A pile that is gone, its lands spread out, does not come back open.
  $effect(() => {
    const piles = new Set(board.flatMap((r) => r.flatMap((s) => s.groups.filter((g) => g.cards.length > 1).map((g) => g.render))));
    for (const k of Object.keys(open)) if (!piles.has(k)) delete open[k];
  });
  /** a land that starts the next cluster */
  const startsCluster = (slot: RegionSlot, gi: number) => slot.key === 'lands' && slot.order === 'name' && overflow === 'scroll' && lands?.apart === true && gi > 0 && landCluster(slot.groups[gi].cards[0]) !== landCluster(slot.groups[gi - 1].cards[0]);
  function fitFor(row: BoardRow, slot: RegionSlot, clear = 0) {
    // Scrolling, the default: cards keep their size and their gap, and the row measures itself.
    if (overflow === 'scroll') return { mode: 'scroll' as const, spacing: GAP, scale: 1 };
    const cw = rowCardW(row, slot);
    const regionW = shareOf(row, slot, clear);
    const cmd = slot.key === 'creatures' && !strip ? (player.commanders?.length ?? 0) : 0;
    const widths = [...Array.from({ length: cmd }, () => cw), ...slot.groups.map((_, i) => groupWidth(slot, i, cw))];
    const fixed = slot.groups.reduce((s, g) => s + (isOpen(g) ? g.cards.length * TILE_FRAME + (g.cards.length - 1) * PAIR_GAP + OPEN_EXTRA : TILE_FRAME + turnedNumber(g) + (partTapped(g.cards) ? PAIR_GAP + TILE_FRAME : 0)), 0);
    // An open pile is there to be read card by card, so nothing in its row covers anything: it shrinks, then scrolls.
    if (slot.groups.some(isOpen)) return rowFit(regionW, widths, overflow, fixed, { rowH: 0, lineH: () => 1, scroll: true });
    if (slot.key === 'creatures' || !sz.tiles) return rowFit(regionW, widths, overflow, fixed, slot.key === 'creatures' ? null : { rowH: 0, lineH: () => 1, scroll: slot.key === 'lands' });
    // A tapped tile leans a little past its own height.
    const lineH = (scale: number) => (cw * scale * 457) / 626 + TILE_CHROME + cw * scale * 0.08;
    return rowFit(regionW, widths, overflow, fixed, { rowH: isSlim(row) ? 0 : rowHeight(row), lineH, scroll: slot.key === 'lands' });
  }
</script>

<section
  class="quadrant"
  class:lost={player.lost && greyLost}
  class:mirrored
  class:strip
  class:compact={sz.compact}
  class:outlines={profile.cards.outlines}
  style:--seat={colour}
  style:--card-w="{sz.cardW}px"
  style:--whole-w="{sz.cardW}px"
  data-seat={player.seat}
  data-motion-anchor={`${player.seat}:battlefield`}
  data-lost={player.lost}
>
  {#if header}
    <SeatHeader {player} name={who} {colour} {active} {priority} {glow} {options} {onFocus} />
  {/if}
  {#if passiveHand && passiveHand.at === 'top'}
    <div class="hand-band" style:height="{passiveHand.band}px">
      <PassiveHandFan seat={player.seat} name={who} cards={passiveHand.cards} faceH={passiveHand.faceH} width={passiveHand.width} />
    </div>
  {/if}
  <div class="body">
    {#if sz.pileW > 0 && !strip}
      <ZonePiles {player} {who} width={sz.pileW} {options} />
    {/if}
    <div class="rows">
      {#each board as row, ri (ri)}
        {@const far = isFar(row, ri)}
        {@const clear = far ? middle : 0}
        <div class="row" class:slim={isSlim(row)} data-board-row={ri} style:flex={isSlim(row) ? `0 0 ${SLIM_ROW_H}px` : undefined} style:--slim-art="{SLIM_ART}px" style:flex-grow={isSlim(row) ? undefined : rowGrow(row)} style:padding-left={far && lead > 0 ? `${lead}px` : undefined} style:padding-right={far && tail > 0 ? `${tail}px` : undefined} style:column-gap={clear > 0 ? `${clear}px` : undefined} style:--card-w="{rowCardW(row)}px" style:--tuck-room="{tuckRoom(row)}px">
          {#each row as slot (slot.key)}
            {@const fit = fitFor(row, slot, far ? clear + lead + tail : 0)}
            <div
              class="region"
              use:rowScroll
              data-zone-row={slot.key}
              data-anchor={slot.anchor}
              data-fit={fit.mode}
              class:covered={fit.spacing < 0}
              class:beside={slot.key === 'others' && row.length > 1 && together(clear)}
              class:vacant={slot.key === 'others' && slot.groups.length === 0 && together(clear) && row.some((s) => s.key === 'lands')}
              class:before={slot.key === 'lands' && together(clear) && row.some((s) => s.key === 'others' && s.groups.length > 0)}
              style:--weight={slot.weight}
              style:--spacing="{fit.spacing}px"
              style:--card-w="{Math.round(rowCardW(row, slot) * fit.scale)}px"
            >
              {#if profile.cards.outlines}
                <span class="region-label">{REGION_LABELS[slot.key]} · {ORDER_LABELS[slot.order]} · {ANCHOR_LABELS[slot.anchor].toLowerCase()}</span>
              {/if}
              {#if slot.key === 'creatures' && !strip}
                <!-- A commander tile carries a caption under its face, so its
                     face is shrunk by that caption to keep the tile inside the row. -->
                <div class="cmd-slot" style:--card-w="{cmdCardW}px">
                  <CommandArea {player} {stack} {options} />
                </div>
              {/if}
              {#each slot.groups as g, gi (g.render)}
                <div class="item" class:apart={startsCluster(slot, gi)} style:--lift={slot.groups.length - gi} style:--over={fit.spacing < 0 && gi > 0 ? `${Math.ceil(-fit.spacing)}px` : undefined}>
                  <CardStack group={g} bind:expanded={() => open[g.render] ?? false, (v) => (open[g.render] = v)} tucked={g.cards.length === 1 ? (table.under.get(g.cards[0].id) ?? []) : []} {options} art={true} />
                </div>
              {/each}
            </div>
          {/each}
        </div>
      {/each}
    </div>
    {#if passiveHand && passiveHand.at === 'side'}
      <div class="hand-side" style:width="{passiveHand.band}px">
        <PassiveHandFan seat={player.seat} name={who} cards={passiveHand.cards} faceH={passiveHand.faceH} width={passiveHand.width} />
      </div>
    {/if}
  </div>
  {#if passiveHand && passiveHand.at === 'bottom'}
    <div class="hand-band" style:height="{passiveHand.band}px">
      <PassiveHandFan seat={player.seat} name={who} cards={passiveHand.cards} faceH={passiveHand.faceH} width={passiveHand.width} />
    </div>
  {/if}
</section>

<style>
  .quadrant {
    position: relative;
    box-sizing: border-box;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    overflow: hidden;
    border-radius: var(--radius-control);
  }
  /* An eliminated seat reads as greyed out without lying about its life
     total. A ::after scrim tints what is painted below it while leaving the
     (body-portalled) inspector untouched, and pointer-events:none keeps every
     card inspectable through it. A plain tint, never backdrop-filter: that
     faults the GPU on AMD iGPUs (lib/visualfx.ts). */
  .quadrant.lost::after {
    content: '';
    position: absolute;
    inset: 0;
    z-index: 2;
    pointer-events: none;
    background: color-mix(in srgb, var(--felt-sunk) 78%, transparent);
  }
  /* A spectator's passive hand: a fixed band Board already took out of the
     panel's height (or, in a side strip, its width), so the rows keep the
     room they were sized for. */
  .hand-band {
    flex: none;
    box-sizing: border-box;
    padding: 0 6px;
    min-height: 0;
  }
  .hand-side {
    flex: none;
    min-width: 0;
    align-self: stretch;
  }
  .body {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: 12px;
    padding: 6px;
  }
  /* a tapped card leans past its slot */
  .rows:first-child { padding: 0 4px; }
  .body > :global(:first-child:not(.rows)) {
    padding-right: 10px;
    border-right: 1px solid color-mix(in srgb, var(--edge-felt) 90%, var(--ink-faint));
  }
  .rows {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  /* Mirrored: the far side of the table reads from its rim inward, so row 1
     sits nearest the centre bar. */
  /* A focus side strip: a slimmer bar and a hairline of padding (the
     sizing maths uses the same numbers, cardsizing STRIP_*). */
  .quadrant.strip {
    --seat-header-h: 28px;
  }
  .quadrant.strip .body {
    padding: 2px;
  }
  .quadrant.strip .region {
    padding-top: 0;
  }
  .quadrant.mirrored .rows {
    flex-direction: column-reverse;
  }
  .row {
    position: relative;
    flex: 1 1 0;
    min-height: 0;
    display: flex;
    gap: 6px;
  }
  .row.slim .region { padding-top: 0; }
  .row.slim :global(.card-tile.art-native .face .card-image--crop) { height: var(--slim-art); aspect-ratio: auto; }
  .row.slim :global(.card-tile.art-native .face .card-image--crop img) { object-fit: cover; object-position: 50% 30%; }
  .region {
    position: relative;
    flex: var(--weight, 1) 1 0;
    min-width: 0;
    display: flex;
    align-items: center;
    padding-top: 4px;
  }
  /* The other permanents stand at the side, never narrower than one card. Lands take the room they need,
     short of that, and the others have the rest. Beside the creatures (a phone on its side) it is the
     creatures that have the rest, and a line says which are which. */
  .region.before { flex: 0 0 auto; max-width: max(40%, calc(100% - var(--whole-w) - 34px)); }
  .region.beside { min-width: min(60%, calc(var(--whole-w) + 28px)); }
  .region.before ~ .region.beside { flex: 1 1 0; }
  /* Nothing there: the lands have the row. */
  .region.beside.vacant { flex: 0 0 auto; min-width: 0; }
  .region[data-zone-row='creatures'] ~ .region.beside { flex: 0 1 auto; max-width: 45%; border-left: 1px solid var(--edge-felt); padding-left: 8px; margin-right: 66px; }
  .region[data-anchor='start'] { justify-content: flex-start; }
  .region[data-anchor='center'] { justify-content: safe center; }
  .region[data-anchor='end'] { justify-content: safe flex-end; }
  .region > .cmd-slot:not(:empty) + .item,
  .region > .item + .item {
    margin-left: var(--spacing, 6px);
  }
  /* Lands stand in clusters: each basic, then the rest (CLUSTER_GAP). */
  .region > .item + .item.apart { margin-left: calc(var(--spacing, 6px) + 8px); }
  /* A row too full for its cards scrolls (lib/rowscroll says when it is). Room inside for what stands out
     of a card: its ring, a pile's number. */
  .region[data-fit='scroll'] {
    padding-inline: 4px 8px;
  }
  .region[data-fit='scroll']:global([data-over]) {
    justify-content: flex-start;
    overscroll-behavior-x: contain;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: thin;
  }
  .region[data-fit='overlap'] {
    justify-content: flex-start;
  }
  /* A row too full to lie side by side: each card lies over the one to its
     right, so every right edge, with the power and toughness, is in sight.
     Name and marks start where the card before it ends (--over, CardTile). */
  .region[data-fit='wrap'] {
    flex-wrap: wrap;
    align-content: center;
    row-gap: 4px;
  }
  .region[data-fit='wrap'] > .item + .item {
    margin-left: 6px;
  }
  .item,
  .cmd-slot {
    flex: none;
    position: relative;
    /* what stands out past a card's right edge, a pile's number, lies over the next */
    z-index: var(--lift, auto);
  }
  .cmd-slot:empty {
    display: none;
  }
  .region > .item:hover,
  .region > .item:focus-within {
    /* over its neighbours and what flies above the board (to 21); under the rail that holds an open question (30)
       and its own wheel of choices (45) */
    z-index: 29;
  }
  /* How many cards lie past this end of a row (lib/rowscroll). */
  .row > :global(.more) {
    position: absolute;
    z-index: 70;
    transform: translateY(-50%);
    min-width: 1.5rem;
    min-height: 2.25rem;
    padding: 0 3px;
    border: 1px solid var(--edge-felt);
    border-radius: var(--radius-control);
    background: color-mix(in srgb, var(--felt-sunk) 88%, transparent);
    color: var(--ink);
    font: 600 var(--t-14) var(--font-ui);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    cursor: pointer;
  }
  .row > :global(.more[hidden]) { display: none; }
  .row > :global(.more.calls) { border-color: var(--initiative); color: var(--initiative); }
  .quadrant.outlines .region {
    outline: 1px dashed color-mix(in srgb, var(--ink-faint) 70%, transparent);
    outline-offset: -1px;
    border-radius: var(--radius-control);
  }
  .region-label {
    position: absolute;
    top: 2px;
    left: 8px;
    z-index: 1;
    color: var(--ink-dim);
    font-size: var(--t-11);
    pointer-events: none;
  }
</style>
