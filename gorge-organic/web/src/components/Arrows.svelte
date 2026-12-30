<script lang="ts">
  import type { View } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import { arrowsFor, hoverArrowFor, nextLinks, placeOf, previewArrowsFor } from '../lib/arrows';
  import { promptHover } from '../lib/prompts/hover.svelte';
  import type { Arrow, End } from '../lib/arrows';
  import { hovered } from '../lib/hovered.svelte';
  import { stackPick } from '../lib/stackpick.svelte';
  import { BLOCK_TINTS, blockTints, pickedCombatPairs } from '../lib/prompts/combat';

  /**
   * Arrows overlays the board with one line per arrowsFor(view) result. It
   * has no rules knowledge itself — arrows.ts already decided which ends to
   * connect; this component only resolves each End to its DOM anchor
   * ([data-obj] / [data-seat] — some of which live outside the board's own
   * subtree: the stack is rendered in the rail, identity bars are siblings
   * of Board) and draws a line relative to this overlay's own box. A
   * missing anchor (not rendered yet, or already gone) simply draws
   * nothing for that arrow rather than throwing.
   */
  let { view, options = null }: { view: View; options?: CardOptions | null } = $props();

  interface Line { x1: number; y1: number; x2: number; y2: number; kind: Arrow['kind']; /** a block's colour: its attacker's (lib/prompts/combat blockTints) */ tint: number; theirs: boolean }

  // Arrow colour encodes the KIND of relationship, XMage's convention
  // (survey #9, #16): blue blocks, the initiative colour targets. Attacks are
  // AttackTrails, behind the cards.
  // The values live in CSS so they stay the palette's, not this file's — the
  // three hexes here were hand-picked and drifted from every token.

  let root = $state<HTMLDivElement | undefined>(undefined);
  let lines = $state<Line[]>([]);

  function anchorEl(end: End): Element | null {
    // A player end lands on the seat's header bar or seat box (their
    // [data-seat-anchor] root) -- never `[data-seat]`, which Quadrant's whole
    // board box also carries (an arrow used to land on that box's corner).
    // The first one that is laid out wins (a collapsed strip has no box).
    if (!('obj' in end)) return shown(`[data-seat-anchor="${end.seat}"]`);
    // A card under others of its name has no tile of its own; one in a pile is behind that pile's count.
    const own = shown(`[data-obj="${end.obj}"]`) ?? [...document.querySelectorAll('[data-obj-group]')].find((el) => el.getAttribute('data-obj-group')?.split(',').includes(String(end.obj)));
    if (own) return own;
    const at = placeOf(view, end.obj);
    const pile = at ? shown(`[data-motion-anchor="${at.seat}:${at.zone}"]`) : null;
    // An opened hand can lie over the counts in the corner: a line to one of them would point at a card in it.
    const r = pile?.getBoundingClientRect();
    return r && document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest('.handtrack') ? null : pile;
  }

  function shown(selector: string): Element | null {
    for (const el of document.querySelectorAll(selector)) {
      // A sheet or a pile lies over the board for a moment: a line to a card in it would be left pointing at nothing.
      if (el.closest('.sheet-root, [data-pile-modal]')) continue;
      const r = el.getBoundingClientRect();
      // the side panel waits past the right edge, with its own copy of the stack
      if (r.width > 0 && r.height > 0 && r.right > 0 && r.left < window.innerWidth) return el;
    }
    return null;
  }

  /** A ring round a stack item's source or target: the element's own box, corners and turn. */
  interface Ring { kind: 'source' | 'target'; theirs: boolean; /** the same card is source and target: this ring goes outside the other */ outer: boolean; x: number; y: number; w: number; h: number; turn: number; radius: string }
  let rings = $state<Ring[]>([]);
  function ringOf(el: Element, base: DOMRect, kind: Ring['kind'], theirs: boolean): Ring {
    const box = el as HTMLElement;
    let turn = 0;
    for (let e: Element | null = el; e; e = e.parentElement) {
      const css = getComputedStyle(e);
      if (css.transform !== 'none') { const m = new DOMMatrix(css.transform); turn += (Math.atan2(m.b, m.a) * 180) / Math.PI; }
      if (css.rotate !== 'none') turn += parseFloat(css.rotate);
    }
    const c = centre(el, base);
    return { kind, theirs, outer: false, x: c.x, y: c.y, w: box.offsetWidth, h: box.offsetHeight, turn, radius: getComputedStyle(el).borderRadius };
  }

  /** where the line from a box's middle towards `to` leaves the box */
  function edge(el: Element, base: DOMRect, to: { x: number; y: number }): { x: number; y: number } {
    const r = el.getBoundingClientRect();
    const c = centre(el, base);
    const dx = to.x - c.x;
    const dy = to.y - c.y;
    const k = Math.min(dx ? (r.width / 2 + 5) / Math.abs(dx) : Infinity, dy ? (r.height / 2 + 5) / Math.abs(dy) : Infinity, 1);
    return { x: c.x + dx * k, y: c.y + dy * k };
  }

  function centre(el: Element, base: DOMRect): { x: number; y: number } {
    const r = el.getBoundingClientRect();
    let y = r.top + r.height / 2;
    // An item scrolled out of the floating stack: the line stops at the side it left by.
    const list = el.closest('[data-floating-stack]')?.getBoundingClientRect();
    if (list) y = Math.min(Math.max(y, list.top + 44), list.bottom - 8);
    // The same for a card scrolled out of its row.
    let x = r.left + r.width / 2;
    const row = el.closest('.region[data-over]')?.getBoundingClientRect();
    if (row) x = Math.min(Math.max(x, row.left + 8), row.right - 8);
    return { x: x - base.left, y: y - base.top };
  }

  function recompute(): void {
    if (!root) return;
    const base = root.getBoundingClientRect();
    const next: Line[] = [];
    const marks: Ring[] = [];
    // Proposed arrows belong to a pending TARGET choice only: fanning lines
    // from a resolving spell to every card a discard or search offers is the
    // spaghetti this rules out.
    const preview = view.decision?.kind === 'target' ? previewArrowsFor(options) : [];
    const hover = hoverArrowFor(options, promptHover.link);
    // Combat picked but not yet confirmed: draw it as if declared.
    const pend: Arrow[] = [];
    if (view.decision && options && (view.decision.kind === 'attackers' || view.decision.kind === 'blockers')) {
      const pairs = pickedCombatPairs(view.decision, options.picked);
      for (const b of pairs.blocks) pend.push({ from: { obj: b.from }, to: { obj: b.to }, kind: 'block' });
    }
    const tints = blockTints(view);
    const nextOnes = lookedAt === null ? nextLinks(view) : [];
    for (const arrow of [...arrowsFor(view, lookedAt), ...nextOnes, ...pend, ...preview, ...(hover ? [hover] : [])]) {
      const from = anchorEl(arrow.from);
      const to = anchorEl(arrow.to);
      if (!from || !to) continue;
      let a = centre(from, base);
      let b = centre(to, base);
      if (arrow.kind === 'source' || arrow.kind === 'target') {
        const middle = a;
        const end = arrow.kind === 'source' ? from : to;
        // Two items on the stack are neighbours, so their line runs from middle to middle, and the item wears its
        // mark itself (StackTile).
        if (!end.closest('[data-stack-item], [data-floating-stack]')) {
          a = edge(from, base, b);
          b = edge(to, base, middle);
          marks.push(ringOf(end, base, arrow.kind, arrow.theirs === true));
        }
        // To the stack and back to the same card: two lines side by side, not one over the other.
        const back = next.find((l) => l.kind === 'source' && arrow.kind === 'target' && Math.hypot(l.x1 - b.x, l.y1 - b.y) < 2);
        if (back) {
          const long = Math.hypot(b.x - a.x, b.y - a.y) || 1;
          const [ox, oy] = [(-(b.y - a.y) / long) * 6, ((b.x - a.x) / long) * 6];
          for (const at of [a, b]) { at.x += ox; at.y += oy; }
          back.x1 -= ox; back.x2 -= ox; back.y1 -= oy; back.y2 -= oy;
          const first = marks.find((m) => m.kind === 'source');
          if (first) first.outer = true;
        }
      }
      next.push({ x1: a.x, y1: a.y, x2: b.x, y2: b.y, kind: arrow.kind, tint: arrow.kind === 'block' && 'obj' in arrow.to ? tints.get(arrow.to.obj) ?? 0 : 0, theirs: arrow.theirs === true });
    }
    lines = next;
    rings = marks;
  }

  // Redraw whenever the view changes. requestAnimationFrame defers the
  // measurement past this tick's DOM update so the new frame's tiles have
  // laid out before we read their positions.
  // A stack item's lines and rings: the one clicked, or else the one under the pointer, or else the one that resolves next.
  const hoveredStack = $derived(hovered.obj !== null && view.stack.some((s) => s.id === hovered.obj) ? hovered.obj : null);

  const lookedAt = $derived(stackPick.id ?? hoveredStack);
  $effect(() => stackPick.attach(document));
  $effect(() => {
    if (stackPick.id !== null && !view.stack.some((s) => s.id === stackPick.id)) stackPick.id = null;
  });

  $effect(() => {
    void view;
    void options;
    void lookedAt;
    void promptHover.link;
    const id = requestAnimationFrame(recompute);
    return () => cancelAnimationFrame(id);
  });

  // Redraw on layout changes that don't themselves change `view` — window
  // resize, a panel collapsing, fonts loading in — anything that moves the
  // board or its anchors without a new frame arriving.
  $effect(() => {
    if (!root) return;
    const ro = new ResizeObserver(() => recompute());
    ro.observe(root);
    return () => ro.disconnect();
  });

  // Redraw when a card's box changes: the board sizes and turns its cards
  // after the frame that carried the view (measured rows, the tapped width's
  // transition), which moves the neighbours too. Measured only once, an arrow
  // kept pointing where its card had been, onto the card beside it.
  $effect(() => {
    void view;
    if (!root) return;
    const ro = new ResizeObserver(() => recompute());
    for (const el of (root.parentElement ?? document).querySelectorAll('.card-tile, .stacked')) ro.observe(el);
    return () => ro.disconnect();
  });

  // Redraw when any internal scroller scrolls: the
  // stack rail's section.stack is a real overflow-y container, scroll does
  // not bubble, and a scrolled tile moves under a line whose endpoints were
  // measured at the old scroll offset. A capture-phase listener on
  // `document` sees every descendant scroller's scroll (capture propagation
  // reaches the target even for non-bubbling events) and the document's own
  // scroll; passive, never polling, cleaned up with the component.
  $effect(() => {
    if (!root) return;
    const onScroll = () => recompute();
    document.addEventListener('scroll', onScroll, { capture: true, passive: true });
    return () => document.removeEventListener('scroll', onScroll, { capture: true });
  });
</script>

{#snippet drawn(some: Line[])}
  {#each some as l, i (i)}
    <line class="line line--{l.kind}" class:theirs={l.theirs} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke-width={l.kind === 'target-hover' || l.kind === 'block' ? 3 : 2} stroke-linecap="round" style:stroke={l.kind === 'block' ? `var(--block-${l.tint})` : undefined} marker-end={`url(#arrow-${l.kind === 'target-preview' ? 'target-hover' : l.kind === 'target' && l.theirs ? 'target-theirs' : l.kind === 'block' ? `block-${l.tint}` : l.kind})`} />
  {/each}
{/snippet}

<div class="arrows" bind:this={root}>
  <svg>
    <defs>
      <marker id="arrow-target" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path class="head head--target" d="M0,0 L10,5 L0,10 z" />
      </marker>
      <marker id="arrow-target-theirs" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path class="head head--target-theirs" d="M0,0 L10,5 L0,10 z" />
      </marker>
      <marker id="arrow-source" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path class="head head--source" d="M0,0 L10,5 L0,10 z" />
      </marker>
      <marker id="arrow-target-hover" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path class="head head--target-hover" d="M0,0 L10,5 L0,10 z" />
      </marker>
      {#each { length: BLOCK_TINTS } as _, t (t)}
        <marker id="arrow-block-{t}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" style:fill="var(--block-{t})" />
        </marker>
      {/each}
    </defs>
    {@render drawn(lines.filter((l) => l.kind !== 'source' && l.kind !== 'target'))}
  </svg>
  <!-- over the hand and the life totals, which a stack item can target; still under the stack -->
  <svg class="over">{@render drawn(lines.filter((l) => l.kind === 'source' || l.kind === 'target'))}</svg>
  {#each rings as r, i (i)}
    <div class="ring ring--{r.kind}" class:theirs={r.theirs} class:outer={r.outer} data-ring={r.kind} style:left="{r.x - r.w / 2}px" style:top="{r.y - r.h / 2}px" style:width="{r.w}px" style:height="{r.h}px" style:rotate="{r.turn}deg" style:border-radius={r.radius}></div>
  {/each}
</div>

<style>
  .arrows { position: absolute; inset: 0; pointer-events: none; overflow: visible; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  /* From a stack item's source to the item, white, and on to its targets: green for its controller's own, orange for
     another player's. Broken lines, so that none looks like an attack or a block; the arrowheads give the direction. */
  .over { z-index: 12; }
  .ring { position: absolute; z-index: 12; outline: 3px solid var(--aim-own); outline-offset: 2px; }
  .ring--target.theirs { outline-color: var(--aim-theirs); }
  .ring--source { outline: 2px dashed var(--ink); }
  .ring--source.outer { outline-offset: 6px; }
  .line--source { stroke: var(--ink); stroke-dasharray: 5 5; }
  .head--source { fill: var(--ink); }
  /* Verdigris for a choice being made, ember for attacks. */
  .line--target { stroke: var(--aim-own); stroke-dasharray: 5 5; }
  .line--target.theirs { stroke: var(--aim-theirs); }
  .line--target-preview {
    stroke: var(--accent);
    stroke-dasharray: 7 6;
    opacity: 0.58;
  }
  /* The hovered prompt option's arrow: accent, "a choice being made"
     solid and a step heavier than the dashed previews. */
  .line--target-hover { stroke: var(--accent); }
  .head--target-hover { fill: var(--accent); }
  .head--target { fill: var(--aim-own); }
  .head--target-theirs { fill: var(--aim-theirs); }
</style>
