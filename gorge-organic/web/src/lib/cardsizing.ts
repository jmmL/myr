import { HAND_SCALE_DEFAULT, type Overflow } from './layoutprofile';

/**
 * cardsizing is the pure maths behind the table's card sizes
 * (these replace per-zone scale):
 *
 *  - the board's height splits into the opponents' share (the centre bar's
 *    `split`), the centre strip, the viewer's rows and a peeking hand row,
 *    the last two from ONE row unit, so there is no fixed hand band;
 *  - a seat's card height is its rows box divided by its rows, then capped
 *    so the fullest region fits with at most ~40% overlap;
 *  - every full-size opponent uses the SMALLEST opponent size, so the table
 *    reads evenly; the viewer's own board is sized separately;
 *  - below the art-tile threshold a card renders as an art tile, and the
 *    zone-piles column hides (the header counts replace it);
 *  - the zone piles are one column of whole cards, one card wide, no overlap.
 *
 * No DOM: the component measures the board once (a ResizeObserver) and
 * everything else is computed here, so a drag of the centre bar only
 * changes numbers, never re-measures the board.
 */

/** card width : height */
export const CARD_RATIO = 63 / 88;
export const CARD_H_MIN = 28;
export const CARD_H_MAX = 260;
/** the most a card may be covered by its neighbour before a row stops shrinking (the ~40% rule) */
export const OVERLAP_CAP = 0.4;
/**
 * A row without creatures (lands, artifacts, enchantments) is drawn at this
 * fraction of the creature row's size, so the creatures (the cards a player
 * actually reads mid-game) get most of the seat's height. Lands stack by
 * name, so the small row still reads at a glance.
 */
export const SECONDARY_ROW_SCALE = 0.45;

/** rowScale is one row's size against the creature row: 1 for a row holding the creatures region, else SECONDARY_ROW_SCALE. */
export function rowScale(keys: readonly string[]): number {
  return keys.includes('creatures') ? 1 : SECONDARY_ROW_SCALE;
}

/** a hand card is this many row units tall */
export const HAND_K = 1.1;
/** the hand row never gets shorter than the seat box needs */
export const HAND_ROW_MIN = 96;
/** px between rows / regions / cards */
export const GAP = 6;
/** vertical breathing room inside a row for the pills that overhang a card */
export const ROW_PAD = 8;
/** an opponent's header bar */
export const HEADER_H = 34;
/** a focus side strip is denser: a slimmer bar, a hairline of padding, smaller cards allowed */
export const STRIP_HEADER_H = 28;
export const STRIP_PAD = 2;
export const STRIP_CARD_H_MIN = 16;
/** piles narrower than this are not worth drawing */
export const PILE_MIN_W = 24;
export const PILE_MAX_W = 64;

export interface SplitInput {
  boardH: number;
  stripH: number;
  split: number;
  ownRows: number;
  hand: boolean;
  handVisible: number;
  handScale?: number;
  /** extra px for the hand row (a phone puts the seat box and action button under the hand) */
  handExtra?: number;
}

export interface SplitHeights {
  oppH: number;
  ownH: number;
  handH: number;
  /** a hand card's full height */
  handCardH: number;
}

/** splitHeights divides the board's height between the opponents, the strip, the viewer's rows and the hand. */
export function splitHeights(i: SplitInput): SplitHeights {
  const avail = Math.max(0, i.boardH - i.stripH);
  const oppH = Math.round(avail * i.split);
  const rest = avail - oppH;
  if (!i.hand) return { oppH, ownH: rest, handH: 0, handCardH: 0 };
  const handScale = i.handScale ?? HAND_SCALE_DEFAULT;
  const handUnit = HAND_K * handScale;
  const unit = (rest - GAP * 2) / (i.ownRows + i.handVisible * handUnit);
  const handCardH = Math.max(60, unit * handUnit);
  const handH = Math.min(rest, Math.max(HAND_ROW_MIN, Math.round(handCardH * i.handVisible)) + (i.handExtra ?? 0));
  return { oppH, ownH: rest - handH, handH, handCardH };
}

/**
 * shortHeights divides a phone screen on its side: no centre strip and no
 * header bars, two equal boards, and the top
 * edge of the hand (HAND_TUCK).
 */
export function shortHeights(boardH: number): SplitHeights {
  const handH = HAND_TUCK;
  const oppH = Math.round((boardH - handH) / 2);
  return { oppH, ownH: boardH - handH - oppH, handH, handCardH: Math.round(Math.min(200, Math.max(120, boardH * 0.46))) };
}
/** the turn steps and the buttons under an upright phone's hand, px */
export const PHONE_BOTTOM = 100;

/**
 * phoneHeights divides an upright phone: two equal boards, the opponent's under
 * the life totals (`headH`), and the top edge of the hand over the turn steps
 * and the buttons.
 */
export function phoneHeights(boardH: number, stripH: number, headH = 0): SplitHeights {
  const handCardH = Math.round(Math.min(168, Math.max(110, boardH * 0.22)));
  const handH = HAND_TUCK + PHONE_BOTTOM;
  const rest = Math.max(0, boardH - stripH - handH - headH);
  const oppH = Math.round(rest / 2) + headH;
  return { oppH, ownH: rest + headH - oppH, handH, handCardH };
}
/**
 * On a phone the hand rests tucked: only this much of it shows, the names and
 * costs, and the boards get the rest. Opened, it lies over the board, so
 * nothing moves (BoardStage).
 */
export const HAND_TUCK = 52;

/** One region's demand: its width share and how many card widths it holds. */
export interface RegionDemand {
  weight: number;
  units: number;
}

export interface SeatBoxInput {
  /** the rows box: the panel minus header, piles column and padding */
  rowsW: number;
  rowsH: number;
  rows: RegionDemand[][];
  /** each row's size against the base card (rowScale); default all 1 */
  scales?: number[];
  /** vertical room per row for overhanging pills (default ROW_PAD) */
  rowPad?: number;
  /** the smallest card height allowed (default CARD_H_MIN) */
  minH?: number;
  /** the most a card may be covered (default OVERLAP_CAP) */
  cap?: number;
}

/** seatCardHeight is one seat's card height from its rows box, capped by its fullest region. */
export function seatCardHeight(i: SeatBoxInput): number {
  const n = Math.max(1, i.rows.length);
  const scales = i.rows.map((_, k) => i.scales?.[k] ?? 1);
  const sum = scales.reduce((s, x) => s + x, 0) || 1;
  const pad = i.rowPad ?? ROW_PAD;
  const cap = i.cap ?? OVERLAP_CAP;
  let h = (i.rowsH - (n - 1) * GAP - n * pad) / sum;
  for (const [k, row] of i.rows.entries()) {
    const sc = scales[k] || 1;
    const total = row.reduce((s, r) => s + r.weight, 0) || 1;
    const regionGaps = (row.length - 1) * GAP;
    for (const r of row) {
      if (r.units <= 0) continue;
      const w = ((i.rowsW - regionGaps) * r.weight) / total;
      // The fullest region fits when each card but the last shows (1 - cap) of itself.
      const cw = w / (r.units * (1 - cap) + cap);
      h = Math.min(h, cw / CARD_RATIO / sc);
    }
  }
  return Math.round(Math.min(CARD_H_MAX, Math.max(i.minH ?? CARD_H_MIN, h)));
}

/**
 * THE PILE COLUMN. A seat's library, exile and graveyard draw as ONE column
 * of whole cards, one card wide, PILE_GAP apart: library, then exile, then
 * graveyard. No pile covers another, so every pile shows its whole card and
 * count. PILE_COUNT piles make the column.
 */
export const PILE_COUNT = 3;
export const PILE_GAP = 4;

/** pileStep is the distance from one pile's top to the next pile's: a whole card plus the gap, 0 when the column is hidden. */
export function pileStep(pileW: number): number {
  return pileW > 0 ? Math.ceil(pileW / CARD_RATIO) + PILE_GAP : 0;
}

/** pileStackHeight is the whole column's height: PILE_COUNT whole cards and the gaps between them, 0 when hidden. */
export function pileStackHeight(pileW: number): number {
  return pileW > 0 ? Math.ceil(pileW / CARD_RATIO) + (PILE_COUNT - 1) * pileStep(pileW) : 0;
}

/** pileWidth sizes one zone pile so the whole column fits the panel body's height; 0 means the column is hidden. */
export function pileWidth(bodyH: number, compact: boolean): number {
  if (compact) return 0;
  let w = Math.floor(Math.min(PILE_MAX_W, ((bodyH - (PILE_COUNT - 1) * PILE_GAP) / PILE_COUNT) * CARD_RATIO));
  while (w >= PILE_MIN_W && pileStackHeight(w) > bodyH) w--;
  return w < PILE_MIN_W ? 0 : w;
}

/** pilesColumnWidth is the column's total width (one pile wide, plus the gap to the rows), 0 when hidden. */
export function pilesColumnWidth(pileW: number): number {
  return pileW > 0 ? pileW + GAP : 0;
}

/** the most an upright phone's row shows side by side: four cards and part of the next, which says there is more */
export const PHONE_SEEN = 4.4;
/** the height a row keeps over its cards for what stands out of them: a pile's number, a tapped card's lean */
export const ROW_SPARE = 10;

export interface BoardCardInput {
  form: 'desk' | 'phone' | 'short';
  /** each full-size seat's height for its rows */
  seatH: number[];
  boardW: number;
}

/**
 * boardCardW is the ONE width of every nonland card on the table. It follows
 * from the screen alone, never from how many cards are out: a crowded row
 * scrolls. It leaves room for two rows of full-size tiles (a phone on its
 * side: one, over the slim row of lands).
 */
export function boardCardW(i: BoardCardInput): number {
  const least = Math.round(CARD_H_MIN * CARD_RATIO);
  const widths = i.seatH.map((seatH) => {
    const bodyH = seatH - GAP * 2;
    const tileH = i.form === 'short' ? bodyH - SLIM_ROW_H - GAP - ROW_SPARE : (bodyH - GAP) / 2 - ROW_SPARE;
    const fits = ((tileH - TILE_CHROME) * 626) / 457;
    if (i.form === 'phone') return Math.min(fits, TILE_MAX_W, (i.boardW - GAP * 2) / PHONE_SEEN - GAP);
    if (i.form === 'short') return Math.min(fits, TILE_MAX_W);
    const usual = Math.min(CARD_H_MAX, (bodyH - GAP - 2 * ROW_PAD) / (1 + SECONDARY_ROW_SCALE)) * CARD_RATIO;
    return Math.min(fits, usual);
  });
  return Math.round(Math.max(least, Math.min(...widths)));
}

export interface SeatPanelInput {
  panelW: number;
  panelH: number;
  header: boolean;
  /** a focus side strip: creatures only, no piles */
  strip: boolean;
  rows: RegionDemand[][];
  /** each row's size against the base card (rowScale) */
  scales?: number[];
  artBelow: number;
  /**
   * Art tiles on a phone. An art tile is a name line
   * over a landscape picture, much shorter than a card, so the width follows
   * from the height the tile really takes, tapped tilt included. The pile
   * column gives its width to the cards; the seat's counts open the piles.
   */
  tiles?: boolean;
  /** false: no pile column; the life total opens the piles (LifePuck) */
  piles?: boolean;
}

/** an art tile: its name line and frame, px, and the picture's height per px of width (457/626) plus the 9 degree tapped tilt */
export const TILE_CHROME = 23;
/**
 * On a phone on its side lands and other permanents keep a row of their own,
 * but height is short: their tiles show the name over a slice of the art.
 */
export const SLIM_W = 66;
export const SLIM_ART = 22;
export const SLIM_ROW_H = 52;
/** the width a phone on its side gives the turn steps and buttons in its corner; they are no taller than the hand and the slim row (ActionCluster) */
export const SIDE_W = 150;
/** a tapped art tile leans 9 degrees rather than turning a quarter, so it needs only this many card widths */
export const TAPPED_TILE = 1.12;
export const TILE_ASPECT = 457 / 626 + 0.12;
export const TILE_MAX_W = 112;
/** cards overlap rather than shrink below this */
export const TILE_READABLE_W = 76;

export interface SeatSize {
  cardH: number;
  cardW: number;
  compact: boolean;
  pileW: number;
  rowsW: number;
  /** sized as art tiles (SeatPanelInput.tiles) */
  tiles?: boolean;
  /** the one row's real height, taller than its card */
  rowH?: number;
  /** the height all the rows share, for art tiles */
  rowsH?: number;
}

/**
 * seatSize sizes one seat panel. The piles column is sized first from the
 * panel's body height; the rows box is what is left. A card below the
 * art-tile threshold makes the panel compact, which hides the piles and
 * re-sizes the rows with that width back.
 */
export function seatSize(i: SeatPanelInput): SeatSize {
  const pad = i.strip ? STRIP_PAD : GAP;
  const bodyH = Math.max(0, i.panelH - (i.header ? (i.strip ? STRIP_HEADER_H : HEADER_H) : 0) - pad * 2);
  if (i.tiles) {
    const rowsW = Math.max(0, i.panelW - pad * 2);
    const n = Math.max(1, i.rows.length);
    const sum = i.rows.reduce((t, _, k) => t + (i.scales?.[k] ?? 1), 0) || 1;
    const byH = Math.min(TILE_MAX_W, (bodyH - n * TILE_CHROME - (n - 1) * GAP) / (TILE_ASPECT * sum));
    // Side by side while that keeps the cards readable; only a crowd overlaps.
    const across = (cap: number) => seatCardHeight({ rowsW, rowsH: CARD_H_MAX * 2, rows: i.rows, scales: i.scales, cap }) * CARD_RATIO;
    const byW = Math.max(across(0) - 8, Math.min(TILE_READABLE_W, across(OVERLAP_CAP)));
    const cardW = Math.round(Math.max(CARD_H_MIN * CARD_RATIO, Math.min(byH, byW)));
    return { cardH: Math.round(cardW / CARD_RATIO), cardW, compact: false, pileW: 0, rowsW, tiles: true, rowH: n === 1 ? bodyH : undefined, rowsH: bodyH };
  }
  const size = (pileW: number): SeatSize => {
    const rowsW = Math.max(0, i.panelW - pilesColumnWidth(pileW) - pad * 2);
    const cardH = i.strip
      ? seatCardHeight({ rowsW, rowsH: bodyH, rows: i.rows, scales: i.scales, rowPad: STRIP_PAD, minH: STRIP_CARD_H_MIN })
      : seatCardHeight({ rowsW, rowsH: bodyH, rows: i.rows, scales: i.scales });
    const cardW = Math.round(cardH * CARD_RATIO);
    return { cardH, cardW, compact: cardW < i.artBelow, pileW, rowsW };
  };
  const first = size(i.strip || i.piles === false ? 0 : pileWidth(bodyH, false));
  if (first.compact && first.pileW > 0) return { ...size(0), compact: true };
  return first;
}

/**
 * shareOpponentSize applies "all opponents share the smallest opponent card
 * size" to the full-size opponents (strips keep their own). The compact flag
 * is re-derived at the shared size.
 */
export function shareOpponentSize(sizes: SeatSize[], strip: boolean[], artBelow: number): SeatSize[] {
  const full = sizes.filter((_, i) => !strip[i]);
  if (full.length === 0) return sizes;
  const h = Math.min(...full.map((s) => s.cardH));
  return sizes.map((s, i) => {
    if (strip[i]) return s;
    const cardW = Math.round(h * CARD_RATIO);
    return { ...s, cardH: h, cardW, compact: cardW < artBelow };
  });
}

export interface RowFit {
  mode: 'fit' | 'overlap' | 'scroll' | 'wrap';
  /** px between one card's right edge and the next card's left edge; negative overlaps */
  spacing: number;
  /** 0.5 when a wrap halves the cards onto two lines; a little under 1 when the row is drawn smaller to fit */
  scale: number;
}

/** the least of a card that stays visible under overlap */
export const MIN_VISIBLE = 0.22;
/** and never less than its power and toughness take, px */
export const MIN_VISIBLE_PX = 40;
/** a row a little too full is drawn smaller, down to this, before any card covers another */
export const ROW_SHRINK = 0.8;
/** lands and other permanents go down to this: a pile's number must stay in sight, its picture and colour say the rest */
export const PILE_SHRINK = 0.5;

/**
 * rowFit decides how one region lays its cards out when they may not fit:
 * overlap first draws the cards a little smaller (ROW_SHRINK), then tightens
 * the spacing (never hiding more than 78% of a card or its power and
 * toughness, then scrolls), scroll keeps the gap and scrolls, wrap halves the cards onto two
 * lines and falls back to overlap when even that does not fit — so no
 * permanent is ever hidden. `fixed` is the part of the widths that does not
 * shrink with the cards (frames, gaps inside a pile). A row of piles (`piles`)
 * takes a second line where the row is tall enough for it (`lineH`, one line's
 * height at a scale, against `rowH`) and shrinks further before it overlaps.
 */
export interface PileRow {
  rowH: number;
  lineH: (scale: number) => number;
  /** part-tapped piles are two cards wide: covering one could hide its untapped cards, so the row scrolls instead */
  scroll: boolean;
}

export function rowFit(regionW: number, widths: number[], overflow: Overflow, fixed = 0, piles: PileRow | null = null): RowFit {
  const n = widths.length;
  const sum = widths.reduce((a, b) => a + b, 0);
  if ((n <= 1 && !piles) || sum + (n - 1) * GAP <= regionW) return { mode: 'fit', spacing: GAP, scale: 1 };
  const overlap = (): RowFit => {
    const scale = Math.floor(((regionW - (n - 1) * GAP - fixed) / (sum - fixed)) * 100) / 100;
    if (scale >= ROW_SHRINK) return { mode: 'fit', spacing: GAP, scale };
    if (piles) {
      const two = twoLines(regionW, widths, fixed / n, piles);
      if (two > Math.max(scale, PILE_SHRINK)) return { mode: 'wrap', spacing: GAP, scale: two };
      if (scale >= PILE_SHRINK) return { mode: 'fit', spacing: GAP, scale };
      if (piles.scroll) return { mode: 'scroll', spacing: GAP, scale: PILE_SHRINK };
    }
    if (n <= 1) return { mode: 'scroll', spacing: GAP, scale: PILE_SHRINK };
    const spacing = (regionW - sum) / (n - 1);
    const least = Math.min(...widths);
    const floor = -Math.max(0, least - Math.max(least * MIN_VISIBLE, MIN_VISIBLE_PX));
    return spacing >= floor ? { mode: 'overlap', spacing, scale: 1 } : { mode: 'scroll', spacing: floor, scale: 1 };
  };
  if (overflow === 'scroll') return { mode: 'scroll', spacing: GAP, scale: 1 };
  if (overflow === 'wrap') {
    // Two lines of half-size cards: greedy line fill.
    let lines = 1;
    let x = 0;
    for (const w of widths.map((v) => v / 2)) {
      if (x > 0 && x + GAP + w > regionW) {
        lines++;
        x = w;
      } else x += (x > 0 ? GAP : 0) + w;
    }
    if (lines <= 2) return { mode: 'wrap', spacing: GAP, scale: 0.5 };
    return overlap();
  }
  return overlap();
}

/** twoLines is the largest scale at which the piles stand in two lines inside the row, 0 when none does. */
function twoLines(regionW: number, widths: number[], fixed: number, row: PileRow): number {
  for (let pct = 100; pct >= PILE_SHRINK * 100; pct -= 2) {
    const scale = pct / 100;
    if (2 * row.lineH(scale) + 4 > row.rowH) continue;
    let lines = 1;
    let x = 0;
    for (const w of widths) {
      const at = (w - fixed) * scale + fixed;
      if (x > 0 && x + GAP + at > regionW) {
        lines++;
        x = 0;
      }
      x += at + GAP; // every pile after the first carries its gap, on the second line too
    }
    if (lines <= 2) return scale;
  }
  return 0;
}
