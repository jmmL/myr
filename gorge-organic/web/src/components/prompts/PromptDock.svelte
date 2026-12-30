<script lang="ts">
  import { onMount } from 'svelte';
  import type { View } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { allInHand } from '../../lib/discard';
  import { promptAnatomy } from '../../lib/prompts/anatomy';
  import { cardPicks } from '../../lib/cardpicks';
  import { dockAnswers, rendererFor } from '../../lib/prompts/renderer';
  import { manaWindow } from '../../lib/announcepay';
  import { promptHover, type HoverEnd } from '../../lib/prompts/hover.svelte';
  import { dockFromProfile, dockYields, effectivePlacement, fractionOf, nextPlacement, placeFloating, profilePlacement, tableAnchor, type Box, type DockPlacement, type DockPoint, type TableAnchor } from '../../lib/prompts/dock';
  import { layoutStore } from '../../lib/layouts.svelte';
  import { pointerRelease } from '../../lib/pointer';
  import { form } from '../../lib/formfactor.svelte';
  import ArtCrop from './ArtCrop.svelte';
  import OracleText from '../OracleText.svelte';
  import PromptBody from './PromptBody.svelte';

  /**
   * PromptDock is the prompt system's shell: the source
   * card's art as a banner (rail) or spine (floating), the source line, a
   * serif title that asks the question, one plain-language line, the
   * decision's renderer (numbered options), and the renderer's footer.
   *
   * Placement: rail bottom by default, rail top, near-table or floating
   * (dragged by its grip). For older saved layouts with near-table selected,
   * payment decisions still dock in the rail to leave the board unobscured.
   * The layout profile owns placement (`layoutStore.prompt`: the
   * placement, and the floating spot as viewport fractions, saved on drag);
   * the `placement`/`position` props override it for fixtures and tests.
   * Client-side only, never posted.
   *
   * It answers every decision except priority (the action button) and the
   * London mulligan (dockAnswers). While mounted it bumps the seat's
   * dockCount, so the ACTIONS strip points here instead of drawing a second
   * answer surface.
   *
   * No placement covers the persistent Feedback button: the rail's lower slot
   * reserves its corner (PromptRailSlot), and floating / near-table docks are
   * kept clear of it by placeFloating / tableAnchor.
   */
  let { view, logic, seat, placement: placementProp = undefined, position: positionProp = undefined, onPlacementChange = undefined, onPositionChange = undefined }: {
    view: View;
    logic: SeatPanelState;
    seat: number;
    placement?: DockPlacement;
    position?: DockPoint | null;
    onPlacementChange?: (p: DockPlacement) => void;
    onPositionChange?: (p: DockPoint) => void;
  } = $props();

  // Combat declarations are answered by the action cluster's CombatBar beside the board, not here,
  // and so is a payment whose lands are clicked on the board (PayBar).
  const decision = $derived(dockAnswers(logic.active) && logic.active?.kind !== 'attackers' && logic.active?.kind !== 'blockers' && !(logic.tapsByClick && manaWindow(logic.active)) ? logic.active : null);
  const fromProfile = $derived(dockFromProfile(layoutStore.prompt, typeof window === 'undefined' ? { w: 0, h: 0 } : viewport()));
  const placement = $derived(placementProp ?? effectivePlacement(layoutStore.prompt, decision));
  const saved = $derived(positionProp !== undefined ? positionProp : fromProfile.position);
  function setPlacement(p: DockPlacement): void {
    if (onPlacementChange) onPlacementChange(p);
    else layoutStore.edit((q) => (q.panels.prompt.placement = profilePlacement(p)));
  }
  function setPosition(p: DockPoint): void {
    if (onPositionChange) onPositionChange(p);
    else {
      const f = fractionOf(p, viewport());
      layoutStore.setPromptPosition(f.x, f.y);
    }
  }

  onMount(() => {
    logic.dockCount += 1;
    return () => {
      logic.dockCount -= 1;
      promptHover.clear();
    };
  });

  // Cards are read here: the box needs their room.
  const cards = $derived(decision && ['target', 'list'].includes(rendererFor(decision, view)) ? cardPicks(decision, view) : null);
  const anatomy = $derived(decision ? promptAnatomy(decision, view) : null);

  // A hover belongs to the decision it was made on.
  $effect(() => {
    void decision?.seq;
    promptHover.clear();
  });

  // ---- the board highlight for a hovered option ------------------------
  // The anchors are the ones Arrows.svelte resolves ([data-obj] tiles and
  // the seat box / header bar [data-seat-anchor]). The attribute is display-only; the global
  // rule below rings it in accent ("a legal choice").
  function anchorEl(end: HoverEnd): Element | null {
    return 'obj' in end ? document.querySelector(`[data-obj="${end.obj}"]`) : document.querySelector(`[data-seat-anchor="${end.seat}"]`);
  }
  $effect(() => {
    const link = promptHover.link;
    if (link === null || typeof document === 'undefined') return;
    const els = [link.to, ...(link.from ? [link.from] : [])].map(anchorEl).filter((e): e is Element => e !== null);
    for (const el of els) el.setAttribute('data-prompt-hover', '');
    return () => {
      for (const el of els) el.removeAttribute('data-prompt-hover');
    };
  });

  // ---- floating placement and drag -------------------------------------
  let root = $state<HTMLElement | null>(null);
  let pos = $state<DockPoint | null>(null);
  let drag: { dx: number; dy: number; id: number } | null = null;

  function viewport() {
    return { w: window.innerWidth, h: window.innerHeight };
  }
  /** The persistent Feedback button's rect: the one obstacle no placement may cover. Null when none is mounted. */
  function feedbackBox(): Box | null {
    const r = document.querySelector('[data-feedback-button]')?.getBoundingClientRect();
    return r && r.width > 0 && r.height > 0 ? { left: r.left, right: r.right, top: r.top, bottom: r.bottom } : null;
  }
  /** place is the single position rule for restore, resize, drag and nudge (see placeFloating). */
  function place(p: DockPoint): DockPoint {
    return placeFloating(p, size(), viewport(), feedbackBox());
  }
  function size() {
    const r = root?.getBoundingClientRect();
    return { w: r?.width ?? 420, h: r?.height ?? 320 };
  }
  // Resolve the floating position once the dock has a size: the saved spot
  // clamped into this viewport, or a default over the lower board.
  $effect(() => {
    if (placement !== 'floating' || root === null || decision === null) return;
    if (drag !== null) return;
    pos = place(saved ?? { x: 0, y: 0 });
  });
  onMount(() => {
    const onResize = () => {
      if (placement === 'floating' && pos !== null) pos = place(pos);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  });

  function gripDown(e: PointerEvent): void {
    if (placement !== 'floating' || root === null) return;
    const r = root.getBoundingClientRect();
    drag = { dx: e.clientX - r.left, dy: e.clientY - r.top, id: e.pointerId };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    e.preventDefault();
  }
  function gripMove(e: PointerEvent): void {
    if (drag === null || e.pointerId !== drag.id) return;
    pos = place({ x: e.clientX - drag.dx, y: e.clientY - drag.dy });
  }
  function gripUp(e: PointerEvent): void {
    if (drag === null || e.pointerId !== drag.id) return;
    drag = null;
    if (pos !== null) setPosition(pos);
  }
  /** Arrow keys nudge a floating dock, so moving it never requires dragging. */
  function gripKey(e: KeyboardEvent): void {
    if (placement !== 'floating' || pos === null) return;
    const step = e.shiftKey ? 40 : 10;
    const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (!d) return;
    e.preventDefault();
    pos = place({ x: pos.x + d[0], y: pos.y + d[1] });
    setPosition(pos);
  }

  // While it asks beside the board, the stack stands above the turn steps: under them the question, Undo and the cog
  // leave it no room (FloatingStack reads this).
  $effect(() => {
    if (renderedPlacement !== 'table' || root === null || typeof ResizeObserver === 'undefined') return;
    const steps = document.querySelector('[data-centre-strip]');
    const half = document.querySelector('[data-own-board]');
    if (steps === null || half === null) return;
    const page = document.documentElement.style;
    const tell = () => page.setProperty('--prompt-clear', `${Math.round(window.innerHeight - steps.getBoundingClientRect().top + 8)}px`);
    // your half changes height with the window and with the line between the boards
    const ro = new ResizeObserver(tell);
    ro.observe(half);
    tell();
    return () => {
      ro.disconnect();
      page.removeProperty('--prompt-clear');
    };
  });

  // ---- near-table placement -------------------------------------------
  // Pinned above the action button ([data-action-cluster]) inside the board;
  // re-measured whenever either resizes or the window does.
  let anchor = $state<TableAnchor | null>(null);
  // The near-table auto-yield (promptdock2): if the dock's own interactive
  // controls would FULLY cover a board option carrier, no click aimed at that
  // carrier can reach the board, so the dock falls back to the rail. It is a
  // per-question latch, not a live derivation: once yielded it stays yielded
  // until the decision changes, so re-measuring the (now rail-mounted) dock
  // can never flip it back and flap. The user's chosen placement is untouched
  // — this only changes where the question is DRAWN.
  let yielded = $state(false);
  // A phone has one place for a question: a sheet over the lower board (or the
  // side column), which folds away so the board under it can be read.
  const renderedPlacement = $derived<DockPlacement | 'sheet'>(form.compact ? 'sheet' : yielded ? 'rail' : placement);
  let folded = $state(false);
  $effect(() => {
    void decision?.seq;
    folded = false;
  });
  let sheetBottom = $state(0);
  $effect(() => {
    if (form.value !== 'phone' || decision === null) return;
    // Your life and the action button stay in view under the sheet.
    const measure = () => {
      // At a table of two the turn steps are what stands under the hand, over your life total.
      const seatBox = (document.querySelector('[data-lives]') && document.querySelector('[data-action-cluster] [data-turn-chip]')) || document.querySelector(`[data-seat-box="${seat}"]`);
      sheetBottom = seatBox ? Math.max(0, Math.round(window.innerHeight - seatBox.getBoundingClientRect().top + 4)) : 0;
    };
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  });

  /**
   * dockControls are the dock's own interactive surfaces: exactly the
   * elements `.table` keeps `pointer-events: auto` on (the tools buttons,
   * and every control inside the body). These are the rects that can swallow
   * a click; everything else in the dock passes it through to the board.
   */
  function dockControls(): Box[] {
    if (root === null) return [];
    const out: Box[] = [];
    for (const el of root.querySelectorAll<HTMLElement>('.tool, .body button, .body input, .body select, .body textarea')) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) out.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    }
    return out;
  }

  /**
   * boardCarriers are the board elements that afford options: the option-
   * bearing tiles ([data-options]) and the picker affordances a player clicks
   * to reach a card's options (the OptionPicker badge / single-action icon).
   * Selecting by role rather than a hand-built list means a new affordance is
   * covered the moment it renders one of these.
   */
  function boardCarriers(board: Element): Box[] {
    const out: Box[] = [];
    const add = (el: Element) => {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) out.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    };
    for (const el of board.querySelectorAll('[data-options], [data-single-action], button.badge[aria-haspopup="menu"]')) add(el);
    return out;
  }

  $effect(() => {
    if (form.compact || placement !== 'table' || decision === null || typeof document === 'undefined') {
      yielded = false;
      return;
    }
    // A new question re-measures from the table layout: the yield is decided
    // once per decision, when it is posed.
    yielded = false;
    // Keep the lift local to this decision. A reactive read in measure()
    // would restart this effect when the first collision raises the dock.
    let raised = false;
    let frame = 0;
    const measure = () => {
      const board = document.querySelector('.board');
      if (board === null) return;
      const action = document.querySelector('[data-action-cluster]');
      anchor = tableAnchor(action?.getBoundingClientRect() ?? null, board.getBoundingClientRect(), viewport(), feedbackBox(), raised ? (document.querySelector('[data-hand-slot]')?.getBoundingClientRect() ?? null) : null, document.querySelector('[data-centre-strip]')?.getBoundingClientRect() ?? null);
      // The anchor is applied by Svelte's flush after this effect; read the
      // dock's rects on the next frame, when they reflect the table layout.
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (yielded) return;
        const carriers = boardCarriers(board);
        if (carriers.length === 0) return;
        if (!dockYields(dockControls(), carriers)) return;
        if (!raised && document.querySelector('[data-rail-side="hidden"]') !== null) {
          raised = true;
          measure();
        } else yielded = true;
      });
    };
    measure();
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    for (const el of [document.querySelector('.board'), document.querySelector('[data-own-board]'), document.querySelector('[data-action-cluster]')]) if (el) ro?.observe(el);
    window.addEventListener('resize', measure);
    return () => {
      cancelAnimationFrame(frame);
      ro?.disconnect();
      window.removeEventListener('resize', measure);
    };
  });

  const floatStyle = $derived(
    renderedPlacement === 'sheet'
      ? `--sheet-bottom:${sheetBottom}px`
      : renderedPlacement === 'floating' && pos !== null
      ? `left:${pos.x}px;top:${pos.y}px`
      : renderedPlacement === 'table' && anchor !== null
        ? `right:${anchor.right}px;bottom:${anchor.bottom}px;max-height:${anchor.maxHeight}px`
        : undefined,
  );
  const toggleTitle = $derived(
    { sheet: '', table: 'Dock the prompt at the top of the rail', rail: 'Dock the prompt at the bottom of the rail', 'rail-bottom': 'Float the prompt over the board', floating: 'Pin the prompt above the action button' }[renderedPlacement],
  );
</script>

{#if decision && anatomy}
  {#key decision.seq}
  <section
    class="prompt-dock {renderedPlacement}"
    class:folded={folded && renderedPlacement === 'sheet'}
    class:slim={(renderedPlacement === 'table' || renderedPlacement === 'sheet') && anatomy.renderer === 'discard' && allInHand(decision, view, seat)}
    bind:this={root}
    style={floatStyle}
    data-prompt-dock
    data-placement={renderedPlacement}
    data-renderer={anatomy.renderer}
    data-cards={cards !== null || undefined}
    data-answer-surface="true"
    aria-label={anatomy.title}
  >
    <div class="art"><ArtCrop card={anatomy.source?.card ?? null} shape="banner" /></div>
    <div class="body">
      <div class="tools">
        {#if renderedPlacement === 'floating'}
          <button
            class="tool grip"
            type="button"
            title="Drag to move (arrow keys nudge)"
            aria-label="Move the prompt"
            data-dock-grip
            use:pointerRelease
            onpointerdown={gripDown}
            onpointermove={gripMove}
            onpointerup={gripUp}
            onpointercancel={gripUp}
            onkeydown={gripKey}
          >⋮⋮</button>
        {/if}
        {#if renderedPlacement === 'sheet'}
          <button class="tool fold" type="button" data-dock-fold aria-expanded={!folded} onclick={() => (folded = !folded)}>{folded ? 'Show choices' : 'See board'}</button>
        {:else}
        <button
          class="tool"
          type="button"
          data-dock-placement-toggle
          use:pointerRelease
          title={toggleTitle}
          aria-label={toggleTitle}
          onclick={() => setPlacement(nextPlacement(renderedPlacement))}
        >{renderedPlacement === 'table' ? '⇥' : renderedPlacement === 'rail' ? '⇩' : renderedPlacement === 'rail-bottom' ? '⧉' : '⤓'}</button>
        {/if}
      </div>
      {#if anatomy.source}<p class="src" data-prompt-source>{anatomy.source.line}</p>{/if}
      <h2 class="title" class:long={anatomy.title.length > 32} data-prompt-title><OracleText text={anatomy.title} /></h2>
      {#if anatomy.plain}<p class="plain" data-prompt-plain><OracleText text={anatomy.plain} /></p>{/if}
      {#if logic.error}<p class="error" role="alert">{logic.error}</p>{/if}
      <PromptBody {decision} {view} {logic} {seat} placement="dock" />
    </div>
  </section>
  {/key}
{/if}

<style>
  .prompt-dock {
    position: relative;
    display: grid;
    background: var(--instrument);
    color: var(--ink);
    font-family: var(--font-ui);
    min-width: 0;
  }
  /* It is the one lifted thing on the table while it asks. */
  .prompt-dock { box-shadow: 0 0 0 1px var(--edge-inst), var(--shadow-lift); }
  /* Docked: the art is a banner across the top, the body overlaps its fade. */
  .prompt-dock.rail,
  .prompt-dock.rail-bottom {
    grid-template-rows: 3.25rem auto;
    padding: 0;
    border-bottom: 1px solid var(--edge-inst);
    max-height: 70vh;
    overflow-y: auto;
  }
  .prompt-dock.rail-bottom { border-top: 1px solid var(--edge-inst); border-bottom: 0; }
  .rail .art,
  .rail-bottom .art { position: relative; min-height: 0; }
  .rail .art::after,
  .rail-bottom .art::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(180deg, transparent 30%, var(--instrument));
  }
  .rail .body,
  .rail-bottom .body { padding: 0 var(--sp-4) var(--sp-3); margin-top: -1.6rem; position: relative; min-width: 0; }
  /* Floating: the art is a spine down the left edge. */
  .prompt-dock.floating {
    position: fixed;
    z-index: 40;
    left: 50%;
    top: 55%;
    width: min(36rem, calc(100vw - 2rem));
    /* Never taller than the room above the Feedback button's corner. */
    max-height: min(70vh, 40rem, max(6rem, calc(100vh - var(--feedback-clear, 0px))));
    grid-template-columns: 7rem 1fr;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-panel);
    overflow: hidden;
  }
  /* Near the table: pinned above the action button (right/bottom/max-height
     come from tableAnchor), the art a spine like floating.

     The panel deliberately covers the board, so its chrome is
     pointer-transparent: a click aimed at a board target underneath
     reaches the board. `pointer-events: none` on the root inherits into
     every descendant; the dock's OWN interactive surfaces opt back in — the
     tools buttons, and the renderer's controls (option rows, target chips,
     submit buttons, filter inputs). Everything else — the art spine, the
     title/plain text, the body's padding — passes clicks and wheel through
     to the board.

     The trade: the body keeps `overflow-y: auto` but cannot be
     wheel-scrolled over its padding, and its scrollbar thumb is not
     draggable, because the scrollable element itself is transparent. A wheel
     over any option row or control still scrolls it (the wheel scrolls the
     nearest scrollable ancestor of the event target), keyboard scrolling of
     a focused control still works, and the option lists the dock answers are
     short — so every non-control pixel is bought for the board. Floating is
     untouched: the player chose to put a panel there. */
  .prompt-dock.table {
    position: fixed;
    z-index: 40;
    right: 1rem;
    bottom: 6rem;
    width: min(30rem, calc(100vw - 2rem));
    max-height: 60vh;
    grid-template-columns: 6rem 1fr;
    border-radius: var(--radius-panel);
    overflow: hidden;
    pointer-events: none;
  }
  /* Whole cards are read here before one is chosen. */
  .prompt-dock.table:is([data-cards], [data-renderer='arrange'], [data-renderer='search'], [data-renderer='discard']):not(.slim) { width: min(36rem, calc(100vw - 2rem)); }
  /* The pinned footer brings its own space; under it nothing may show. */
  .prompt-dock:is(.table, .floating) .body:has(:global([data-prompt-footer])) { padding-bottom: 0; }
  /* The cards to choose from are in the hand: a note over the action button, no wider than it. */
  .prompt-dock.table.slim { width: 13.5rem; grid-template-columns: minmax(0, 1fr); }
  .table.slim .art { display: none; }
  .table.slim .body { padding-left: var(--sp-4); }
  .table.slim .title { font-size: 1rem; padding-right: 1.6rem; }
  .prompt-dock.table .tool,
  .prompt-dock.table .body :global(button),
  .prompt-dock.table .body :global(input),
  .prompt-dock.table .body :global(select),
  .prompt-dock.table .body :global(textarea) {
    pointer-events: auto;
  }
  .table .art { position: relative; }
  .table .art::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(90deg, transparent 55%, var(--instrument));
  }
  .table .body { padding: var(--sp-3) var(--sp-4) var(--sp-3) var(--sp-3); min-width: 0; overflow-y: auto; }
  .floating .art { position: relative; }
  .floating .art::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(90deg, transparent 55%, var(--instrument));
  }
  .floating .body { padding: var(--sp-3) var(--sp-4) var(--sp-3) var(--sp-3); min-width: 0; overflow-y: auto; }
  /* Taller than the dock, the body scrolls (and its footer stays pinned)
     instead of being cut off. */
  .prompt-dock.table,
  .prompt-dock.floating { grid-template-rows: minmax(0, 1fr); }
  /* On a phone the art spine is room the answers need. */
  @media (max-width: 30rem), (max-height: 30rem) {
    .prompt-dock.table,
    .prompt-dock.floating { grid-template-columns: minmax(0, 1fr); }
    .table .art,
    .floating .art { display: none; }
    .table .body,
    .floating .body { padding-left: var(--sp-4); padding-bottom: 2px; }
  }
  @media (max-height: 30rem) {
    [data-renderer='damage'] .src,
    [data-renderer='damage'] .plain { display: none; }
    [data-renderer='damage'] .title { font-size: 1.15rem; }
  }
  .prompt-dock.sheet {
    position: fixed;
    z-index: 40;
    left: 6px;
    right: 6px;
    bottom: var(--sheet-bottom, 0);
    max-height: 56%;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr);
    border-radius: var(--radius-panel);
    overflow: hidden;
  }
  :global(html[data-form='short']) .prompt-dock.sheet {
    left: auto;
    right: 6px;
    bottom: 6px;
    width: min(24rem, 56vw);
    max-height: calc(100% - 12px);
  }
  /* A target is picked on the board as often as in the list: cover less of it. */
  :global(html[data-form='short']) .prompt-dock.sheet[data-renderer='target']:not([data-cards]) { width: 17rem; }
  /* The hand has opened at the bottom for this one: the note goes to the top. */
  .prompt-dock.sheet.slim,
  :global(html[data-form='short']) .prompt-dock.sheet.slim { top: 6px; bottom: auto; }
  :global(html[data-form='short']) .prompt-dock.sheet.slim { left: 6px; right: auto; width: 21rem; }
  /* Clear of the opponent's life total in the corner, at a table of two. */
  :global(html[data-form='phone']:has([data-lives])) .prompt-dock.sheet.slim { top: 42px; }
  :global(html[data-form='short']:has([data-lives])) .prompt-dock.sheet.slim { left: 214px; right: 98px; width: auto; max-width: 21rem; }
  /* ... and of Undo and the menu in the other. */
  :global(html[data-form='short']:has([data-lives])) .prompt-dock.sheet { max-height: calc(100% - 46px); }
  .sheet.slim .fold { display: none; }
  .sheet .art { display: none; }
  :global(html[data-form='phone']) .prompt-dock.sheet[data-renderer='target']:not([data-cards]) { max-height: 40%; }
  .sheet .body { padding: var(--sp-2) var(--sp-3) 0; min-width: 0; overflow-y: auto; }
  .sheet .src,
  .sheet .title { padding-right: 6.5rem; }
  .sheet .title { font-size: 1.05rem; }
  .sheet .title.long { font-size: 0.95rem; }
  .sheet .fold {
    min-height: 34px;
    padding: 0 12px;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    color: var(--ink);
  }
  .sheet .body :global(.foot .btn),
  .sheet .body :global(.row) { min-height: 40px; }
  .folded .body > :global(:not(.tools, .title)) { display: none; }
  .tools {
    position: absolute;
    top: 0.4rem;
    right: 0.6rem;
    display: flex;
    gap: 4px;
    z-index: 3;
  }
  .rail .tools,
  .rail-bottom .tools { top: -1.25rem; }
  /* Beside the art spine there is no banner to hold the tools, so the words
     stop short of them. */
  .floating .src,
  .floating .title,
  .table .src,
  .table .title { padding-right: 3.5rem; }
  .tool {
    border: 0;
    border-radius: var(--radius);
    background: var(--instrument-raised);
    color: var(--ink-dim);
    font: 600 var(--t-12)/1.4 var(--font-ui);
    padding: 1px 7px;
    cursor: pointer;
  }
  .tool:hover { color: var(--ink); }
  .grip { cursor: grab; letter-spacing: 1px; touch-action: none; }
  .grip:active { cursor: grabbing; }
  .src { margin: 0; font-size: var(--t-12); color: var(--ink-dim); }
  .title {
    margin: 0.15rem 0 0.1rem;
    font: 600 1.15rem/1.25 var(--font-ui);
    letter-spacing: 0.005em;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  /* A server-worded question (a `choose`) can run long; it stays the title
     but steps down a size so it never pushes the options off the dock. */
  .title.long { font-size: 1rem; line-height: 1.2; }
  .plain { margin: 0 0 var(--sp-2); font-size: var(--t-12); line-height: 1.45; color: var(--ink-dim); }
  .error {
    margin: 0 0 var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border-left: 3px solid var(--danger);
    background: color-mix(in srgb, var(--danger) 20%, var(--instrument));
    font-size: var(--t-12);
  }
  /* The board anchor of the hovered option (see the hover effect above). */
  :global([data-prompt-hover]) {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-card);
  }
</style>
