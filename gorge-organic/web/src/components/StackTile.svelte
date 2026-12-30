<script lang="ts">
  import type { StackView, View } from '../protocol';
  import { visibleHand } from '../lib/board';
  import { isTheirs, placeOf, stackLinks, type End, type Zone } from '../lib/arrows';
  import { stackTarget, type CardOptions } from '../lib/cardoptions';
  import { stackPick } from '../lib/stackpick.svelte';
  import { stackYieldKey } from '../lib/yields';
  import CardImage from './CardImage.svelte';
  import OracleText from './OracleText.svelte';
  import CardDetail from './CardDetail.svelte';
  import { HoverCard, type AnchorRect } from '../lib/carddetail.svelte';
  import { pointerRelease } from '../lib/pointer';
  import { form } from '../lib/formfactor.svelte';

  /**
   * StackTile is one stack entry: a band coloured by kind, its card face
   * when it has one, its text, and its targets. Resolving a target's object
   * id to a display name is a rendering concern — it reads every visible
   * zone in `view` but decides nothing about the game. emphasized/dimmed
   * express survey item 10 (the top of the stack reads by contrast): the
   * seat view passes emphasized for the top entry and dimmed for the rest;
   * the spectator path renders them unset, unchanged.
   *
   * Density (U-rail-2, "we can hardly see 1 card"): the art is drawn at a
   * fixed, smaller `--card-w` than the board's own tiles — a stack entry is
   * read for identity and targets, not inspected at battlefield size, and
   * the large read is one hover away (below) — and the oracle-ish text line
   * is clamped to two lines rather than running to a paragraph, so several
   * entries fit in the stack's now-larger, but still finite, flex share.
   *
   * ART FALLBACK: `stack.card` is nil for a trigger or activated
   * ability today (an ability object has no card face — view/view.go), a gap
   * the Go side closes by falling back to the source
   * permanent's own card view. This component's job is only to use it
   * whenever it is there and do nothing when it is not: `{#if stack.card}`
   * already does exactly that, and needs no change here to pick up the Go
   * fix — a stack entry with no card face simply keeps rendering as it does
   * today, text only, no broken image, no placeholder box.
   *
   * HOVER: a stack card could not be inspected the way a
   * battlefield card can — no hover at all was wired. Wired here to the same
   * HoverCard dwell/focus/CardDetail mechanism CardTile and the hand fans use.
   * `hover.supervise` is the lifecycle half of that contract (carddetail.
   * svelte.ts): it takes the object id the panel is CURRENTLY showing and an
   * INDEPENDENT list of the objects still present, and closes the panel when
   * the id is no longer in that list — e.g. this entry's card leaves the
   * stack (resolves, is countered) while the pointer is still over it, which
   * never fires pointerleave. The list passed here is every card CURRENTLY
   * on the stack across every entry (`view.stack`), read fresh off `view` —
   * not `[stack.card]`, which would make the check ask whether stack.card's
   * id is in a list containing only stack.card's id: always true, the exact
   * tautology CardTile once shipped and that this rail must not repeat.
   */
  // hover and anchor are injectable so the repo's SSR test harness (no DOM,
  // no pointer events, no $effect) can drive the panel's lifecycle through
  // the same HoverCard the component owns — mirrors CardTile.svelte exactly;
  // production renders never pass them.
  let {
    stack,
    view,
    options = null,
    emphasized = false,
    dimmed = false,
    full = false,
    face = false,
    cameFrom = null,
    hover = new HoverCard(),
    anchor: anchorProp = null,
    yields = null,
    onYield = null,
    viewerSeat = null,
  }: {
    stack: StackView; view: View; options?: CardOptions | null; emphasized?: boolean; dimmed?: boolean;
    /** all of its words, in reading size (PlayBeat) */
    full?: boolean;
    /** the whole card, large, for the spell next to resolve: it carries its own name and words */
    face?: boolean;
    /** the zone a spell was cast from, when that was not the hand */
    cameFrom?: Zone | null;
    hover?: HoverCard; anchor?: AnchorRect | null;
    /** yields is the game-scoped always-pass set (lib/yields.ts); null (spectator) renders no marker. */
    yields?: ReadonlySet<string> | null;
    /** onYield is the menu action's write path — the caller (Table → Rail) adds the key to the seat panel's game-scoped set. Null renders no menu. */
    onYield?: ((key: string) => void) | null;
    /** viewerSeat is the seat this stack is rendered for; an entry owned by ANOTHER seat offers the always-yield menu, this seat's own does not. */
    viewerSeat?: number | null;
  } = $props();

  function nameFor(obj: number): string | null {
    for (const p of view.players) {
      for (const list of [p.battlefield, visibleHand(p) ?? [], p.graveyard, p.exile]) {
        const c = list.find((x) => x.id === obj);
        if (c) return c.name;
      }
    }
    for (const s of view.stack) if (s.card?.id === obj || s.id === obj) return s.card?.name ?? s.name ?? null;
    return null;
  }

  function playerName(seat: number): string {
    // The wire's player name is preferred over the 0-based `Seat N`
    // placeholder, exactly as IdentityBar does (the live table route can
    // hand an empty `seats` while view.players still carries the names).
    return view.players.find((p) => p.seat === seat)?.name ?? `Seat ${seat}`;
  }

  const links = $derived(stackLinks(stack));
  // Only a spell has a card of its own to read; an ability wears its source's, which would show other words.
  const whole = $derived(face && stack.kind === 'spell' && stack.card !== undefined && stack.card !== null);
  function targetName(end: End): string {
    return 'seat' in end ? (end.seat === view.viewer ? 'you' : playerName(end.seat)) : (nameFor(end.obj) ?? 'a card that has left');
  }
  // The two kinds of target, each in its line's colour (Arrows).
  const aims = $derived([false, true].map((theirs) => ({ theirs, ends: links.targets.filter((t) => isTheirs(view, stack, t) === theirs) })).filter((g) => g.ends.length));
  const WHERE: Record<Zone, string> = { battlefield: 'the battlefield', stack: 'a spell on the stack', hand: 'the hand', graveyard: 'the graveyard', exile: 'exile' };
  // On a computer a line runs to the permanent an ability came from (Arrows), so the item need not name it.
  // A phone's list covers part of the board, so there it does.
  const onBoard = $derived(form.value === 'desk' && links.source !== null && 'obj' in links.source && placeOf(view, links.source.obj)?.zone === 'battlefield');
  const from = $derived.by(() => {
    if (cameFrom) return `From ${WHERE[cameFrom]}`;
    if (!links.source || !('obj' in links.source)) return null;
    const at = placeOf(view, links.source.obj);
    if (onBoard) return null;
    return at ? `From ${WHERE[at.zone]}` : 'Its source has left';
  });

  // While it can be a target, clicking the item chooses it, as on the board.
  const target = $derived(stackTarget(options, stack));
  const chosen = $derived(target !== null && options!.picked.includes(target.index));
  // Otherwise clicking it marks its source and its targets on the board (Arrows).
  const picked = $derived(stackPick.id === stack.id);
  function pick(e: MouseEvent): void {
    if ((e.target as Element).closest('.yield-host')) return;
    // On a phone a tap on the picture reads the card; the rest of the item is the target.
    if (target && stack.card && form.compact && (e.target as Element).closest('.art')) return hover.tap(stack.card.id, capture);
    if (target && options) options.post(target.index, false, e.ctrlKey);
    else stackPick.toggle(stack.id);
  }
  // Another item was clicked, and this one is its source or its target.
  const mark = $derived.by(() => {
    const other = view.stack.find((s) => s.id === stackPick.id);
    if (!other) return null;
    const l = stackLinks(other);
    const is = (end: End | null) => end !== null && 'obj' in end && end.obj === stack.id;
    return is(l.source) ? 'source' : l.targets.some(is) ? (other.controller === stack.controller ? 'target' : 'target-theirs') : null;
  });

  let root = $state<HTMLElement | null>(null);
  // Seeded from the prop (a test's injected rect) at mount/SSR time only —
  // in production only capture() ever sets it, from a real pointer event.
  const initialAnchor = () => anchorProp ?? null;
  let anchor = $state<AnchorRect | null>(initialAnchor());

  // Every card currently on the stack, independent of which entry (if any)
  // this tile's own hover is showing — the "present" list supervise needs.
  const stackCards = $derived(view.stack.map((s) => s.card).filter((c): c is NonNullable<typeof c> => c != null));

  // Re-checked whenever `view` changes (stackCards depends on it): if the
  // card this tile is showing the panel for has left the stack, close it.
  // Cannot run under the repo's SSR component tests (no $effect there, see
  // StackTile.svelte.test.ts) — the mutation test in that file exercises
  // hover.supervise directly instead, the same way CardTile.svelte.test.ts
  // does for superviseRendering.
  $effect(() => {
    if (stack.card) hover.supervise(stack.card.id, stackCards);
  });

  function capture(): void {
    const r = root?.getBoundingClientRect();
    anchor = r ? { left: r.left, top: r.top, right: r.right } : null;
  }

  // ---- always-yield -------------------------------------------
  // yielded reports whether this entry's key is in the game-scoped set: the
  // tile shows a small "yielding" marker, so a pass the player will never
  // be asked about is visible as such. The key is the SAME three facts the
  // tile renders (controller, source name, text) — what was yielded is
  // exactly what was read.
  const yielded = $derived(yields !== null && yields.has(stackYieldKey(stack)));
  // canYield gates the menu to an opponent-owned entry: yielding is a stand
  // against an opponent's recurring ability; the own-object rules are a
  // settings concern, not a per-ability yield.
  const theirs = $derived(viewerSeat !== null && stack.controller !== viewerSeat);
  const canYield = $derived(theirs);
  // Said in words: both players can have the same card on the stack.
  const owner = $derived(theirs ? "Opponent's " : '');
  let menuOpen = $state(false);

  function yieldThis(): void {
    menuOpen = false;
    onYield?.(stackYieldKey(stack));
  }
</script>

<!-- The name is the button for the keyboard; the rest of the tile is a larger place to click. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="stack-tile kind-{stack.kind}" class:emphasized class:full class:whole class:dimmed={dimmed && !picked && !mark && !target} class:picked class:target={target !== null} class:chosen data-mark={mark} data-stack-item data-obj={stack.id} onclick={pick}>
  {#if yielded}<span class="yielding" data-yielding>yielding</span>{/if}
  {#if whole && stack.card}
    <!-- data-obj-face: what flies to the battlefield when it resolves (lib/motion). -->
    <div class="card-face" data-obj-face={stack.id}>
      <CardImage card={stack.card} full words={stack.text} />
      <!-- On the picture: it takes no height, which a phone has none of to spare. -->
      {#if theirs}<p class="whose" data-whose>Opponent's</p>{/if}
    </div>
  {:else if stack.card}
    {@const card = stack.card}
    <div
      class="art"
      bind:this={root}
      tabindex="0"
      role="button"
      use:pointerRelease
      onpointerenter={() => hover.arm(card.id, capture)}
      onpointerleave={() => hover.close()}
      onfocus={() => hover.open(card.id, capture)}
      onblur={() => hover.close()}
      onkeydown={(e) => hover.keydown(e)}
      aria-describedby={hover.show ? `card-detail-${card.id}` : undefined}
    >
      <CardImage {card} />
    </div>
    {#if hover.show && anchor}<CardDetail {card} {anchor} />{/if}
  {/if}
  <div class="info">
    <header>
      {#if whole}
        <button type="button" class="name said" aria-pressed={picked} title={target ? `Target ${stack.name}` : 'Show what it targets'} use:pointerRelease>{owner}{stack.name}</button>
      {:else if onBoard}
        <button type="button" class="name kind" aria-pressed={picked} aria-label={`${owner}${stack.kind}: ${stack.name}`} title={target ? `Target ${stack.name}` : 'Show what it targets'} use:pointerRelease>{owner}{stack.kind}</button>
      {:else}
        <!-- Theirs says so on the name of a spell ("Spell" goes, to make room) and on the kind of anything else. -->
        {#if !(theirs && stack.kind === 'spell')}<span class="kind">{owner}{stack.kind}</span>{/if}
        <button type="button" class="name" aria-pressed={picked} title={target ? `Target ${stack.name}` : 'Show where it came from and what it targets'} use:pointerRelease>{theirs && stack.kind === 'spell' ? owner : ''}{stack.name}</button>
      {/if}
      {#if canYield && onYield}
        <span class="yield-host">
          <button
            class="yield-menu-btn"
            type="button"
            aria-label="Always pass options for {stack.name}"
            aria-haspopup="true"
            aria-expanded={menuOpen}
            data-yield-menu
            use:pointerRelease
            onclick={() => (menuOpen = !menuOpen)}
          >⋯</button>
          {#if menuOpen}
            <span class="yield-menu" role="menu" data-yield-popover>
              <button role="menuitem" type="button" data-yield-action use:pointerRelease onclick={yieldThis}>
                Always pass for {stack.name}: {stack.text || stack.kind}
              </button>
            </span>
          {/if}
        </span>
      {/if}
    </header>
    {#if stack.text && !whole}<p class="text">{#if full}<OracleText text={stack.text} />{:else}{stack.text}{/if}</p>{/if}
    {#if from || links.targets.length}
      <ul class="links">
        {#if from}<li class="source"><svg viewBox="0 0 22 8" aria-hidden="true"><path d="M1 4H15" /><path class="tip" d="M14 0L22 4L14 8z" /></svg>{from}</li>{/if}
        {#each aims as g (g.theirs)}<li class="target" class:theirs={g.theirs}><svg viewBox="0 0 22 8" aria-hidden="true"><path d="M1 4H15" /><path class="tip" d="M14 0L22 4L14 8z" /></svg>Targets {g.ends.map(targetName).join(', ')}</li>{/each}
      </ul>
    {/if}
  </div>
</div>

<style>
  .stack-tile { position: relative; display: flex; gap: .5rem; padding: .3rem .4rem; border-radius: var(--radius-control); background: var(--instrument-raised); margin-bottom: .3rem; --card-w: 56px; }
  .stack-tile { cursor: pointer; }
  .stack-tile.dimmed { opacity: .55; }
  .stack-tile.picked { box-shadow: inset 0 0 0 1px var(--ink-dim); }
  .stack-tile[data-mark='source'] { outline: 2px dashed var(--ink); outline-offset: -2px; }
  .stack-tile:is([data-mark='target'], [data-mark='target-theirs']) { outline: 3px solid var(--aim-own); outline-offset: -3px; }
  .stack-tile[data-mark='target-theirs'] { outline-color: var(--aim-theirs); }
  .stack-tile.target { outline: 2px solid var(--accent); outline-offset: -2px; }
  .stack-tile.chosen { box-shadow: inset 0 0 0 4px var(--ink); }
  .art { flex: none; cursor: default; }
  .art:focus-visible { outline: 2px solid var(--initiative); outline-offset: 1px; }
  .info { min-width: 0; flex: 1; }
  header { display: flex; gap: .4rem; align-items: baseline; }
  .kind { font-size: var(--t-11); color: var(--ink-dim); }
  .kind::first-letter { text-transform: capitalize; }
  .name { padding: 0; border: 0; background: none; color: inherit; font: 600 .8rem / 1.3 var(--font-ui); text-align: left; cursor: pointer; }
  /* Clamped rather than run to full length (U-rail-2): several entries have
     to fit in the stack's own share of the rail, and the full text is one
     hover away on the card itself. */
  .text {
    margin: .15rem 0;
    font-size: .7rem;
    opacity: .85;
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow: hidden;
  }
  .full { --card-w: 72px; margin-bottom: var(--sp-2); }
  .full .name { font-size: var(--t-16); }
  .full .text { font-size: var(--t-14); line-height: 1.35; opacity: 1; white-space: pre-line; -webkit-line-clamp: 11; line-clamp: 11; }
  /* The whole card: the tile is the card, with where it came from and what it aims at under it. */
  .whole { flex-direction: column; align-items: center; gap: .25rem; padding: 0; background: none; --card-w: var(--face-w, 16rem); }
  .whole.dimmed { opacity: 1; }
  .card-face { position: relative; flex: none; width: var(--card-w); max-width: 100%; }
  .whose { position: absolute; top: 2.4rem; left: .5rem; max-width: calc(100% - 1rem); margin: 0; padding: .1rem .45rem; border-radius: var(--radius-control); background: var(--instrument); color: var(--turn-theirs); font: 600 var(--t-14) var(--font-ui); pointer-events: none; }
  /* It may be flying to the board, outside the tile that sized it. */
  .card-face :global(.card-image) { width: 100%; }
  .whole .info { flex: none; align-self: stretch; }
  .whole .info:not(:has(li, .yield-host)) { height: 0; }
  /* The card says its name; a keyboard still finds the button that marks its targets. */
  .name.said { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .whole .links { padding: .2rem .4rem .3rem; border-radius: var(--radius-control); background: var(--instrument-raised); }
  .whole .links:empty { display: none; }
  /* A phone on its side is low: less picture, and no more card than its words need. */
  :global(html[data-form='short']) .card-face :global(.card-image--full) { min-height: 0; }
  :global(html[data-form='short']) .card-face :global(.vec__art) { aspect-ratio: 626 / 135; }
  :global(html[data-form='short']) .card-face :global(.vec__rules:not(.vec__rules--basic)) { font-size: 11px; line-height: 1.2; }
  .whole:has(.name:focus-visible) { outline: 2px solid var(--initiative); outline-offset: 2px; }
  /* Under the card: the mana cost keeps its corner, and the menu has room to open. */
  .whole .yielding { top: auto; bottom: .1rem; right: 1.6rem; }
  .whole .yield-menu { top: auto; bottom: 100%; }
  /* On a computer or tablet the card is as tall as its words and its picture, which lib/aboveturn sizes. */
  :global(html[data-form='desk']) .card-face :global(.card-image--full) { min-height: 0; }
  :global(html[data-form='desk']) .card-face :global(.vec__art) { aspect-ratio: auto; height: var(--art-h, 9rem); }
  :global(html[data-form='desk']) .card-face :global(.vec__rules:not(.vec__rules--basic)) { font-size: clamp(11px, 4.5cqw, 13px); }
  .links { margin: .2rem 0 0; padding: 0; list-style: none; font-size: var(--t-12); color: var(--ink-inst); }
  .links li { display: flex; align-items: center; gap: .4rem; }
  .links svg { flex: none; width: 22px; height: 8px; fill: none; stroke-width: 2; }
  .links li { --line: var(--ink); }
  .links .target { --line: var(--aim-own); }
  .links .target.theirs { --line: var(--aim-theirs); }
  .links svg { stroke: var(--line); stroke-dasharray: 3 2.5; }
  .links .tip { fill: var(--line); stroke: none; }
  /* The always-yield affordances: the marker sits in the tile's top
     right so an already-yielded entry is readable at a glance; the kebab
     opens a one-action menu anchored to the header. The menu is absolutely
     positioned within the tile (position: relative above) — it hangs BELOW
     the header, inside the stack's scroll region, which the marker and a
     short one-line menu never overflow. */
  .yielding {
    position: absolute;
    top: .25rem;
    right: .35rem;
    font-size: .58rem;
    color: var(--ink-dim);
    opacity: .85;
    pointer-events: none;
  }
  .yield-host { position: relative; margin-left: auto; flex: none; }
  .yield-menu-btn {
    border: 0;
    background: transparent;
    color: var(--ink-faint, #888);
    font-size: .8rem;
    line-height: 1;
    padding: 0 .15rem;
    cursor: pointer;
  }
  .yield-menu-btn:hover, .yield-menu-btn[aria-expanded='true'] { color: var(--ink, #fff); }
  .yield-menu {
    position: absolute;
    top: 100%;
    right: 0;
    z-index: 6;
    display: block;
    min-width: 12rem;
    max-width: 16rem;
    background: var(--instrument);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius);
    padding: .15rem;
    box-shadow: 0 4px 14px rgba(0, 0, 0, .5);
  }
  .yield-menu button {
    display: block;
    width: 100%;
    text-align: left;
    border: 0;
    background: transparent;
    color: var(--ink-inst);
    font-size: .68rem;
    line-height: 1.35;
    padding: .3rem .35rem;
    border-radius: var(--radius);
    cursor: pointer;
  }
  .yield-menu button:hover { background: var(--instrument-raised); color: var(--ink); }
</style>
