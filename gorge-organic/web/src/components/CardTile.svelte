<script lang="ts">
  import { untrack } from 'svelte';
  import type { CardView } from '../protocol';
  import CardImage from './CardImage.svelte';
  import TapSymbol from './TapSymbol.svelte';
  import CardDetail from './CardDetail.svelte';
  import KeywordIcons from './KeywordIcons.svelte';
  import { HoverCard, type AnchorRect } from '../lib/carddetail.svelte';
  import OptionPicker from './OptionPicker.svelte';
  import TuckedCard from './TuckedCard.svelte';
  import { heldWidth, type Tucked } from '../lib/tucked';
  import { ACTION_GLYPHS, tileOptions as tileOptionsOf, type CardOptions } from '../lib/cardoptions';
  import { SICK_TAP_REASON, sickUntappableManaSource } from '../lib/sicktap';
  import { pointerRelease } from '../lib/pointer';
  import { botPick } from '../lib/botpick.svelte';
  import { combatBoard } from '../lib/combatboard.svelte';
  import { autoPayPreview } from '../lib/autopaypreview.svelte';
  import { landTaps } from '../lib/landtaps.svelte';
  import { changesPT, counterMark, counterTitle } from '../lib/playercounters';
  import { cardFrame } from '../lib/cardframe';
  import { images } from '../lib/images';
  import { imageFacts } from '../lib/imagefacts';

  /**
   * CardTile is the battlefield/stack/strip face of one object. It has no
   * rules knowledge: CardImage draws the face (art, or the typeset blank with
   * name/mana symbols/types/P-T); this wrapper only adds per-instance state
   * that is not part of the card's printed identity — tapped, attacking,
   * damage, counters, summoning sickness, attachments — plus the data-obj
   * anchor arrows use, and the hover/focus detail: a pointer dwell (~250ms)
   * or keyboard focus opens the large CardDetail panel, pointer leave / blur
   * / Escape close it.
   *
   * SIGNAL HIERARCHY. Four things compete for a 90px box, so each gets one
   * corner and one meaning, learned once and never moved:
   *
   *   the face      the card itself, and nothing is allowed to cover the art
   *                 except at its edges
   *   top left      keyword marks, at most three, then "+n" — what the object
   *                 CAN do, and the only strip that is about the printed card
   *   bottom left   damage and current power/toughness, on the edge that
   *                 stays in sight when cards overlap
   *   bottom right  what it can do, and the counters on it
   *                 P/T is drawn even when the art loads, because the art
   *                 shows the PRINTED numbers and the wire's are current, and
   *                 the blank's own corner numbers are turned off so the two
   *                 never print on top of each other.
   *
   * A red rim means attacking (XMage's convention, survey #16), so the
   * relationship the arrow draws is also readable on the permanent itself.
   *
   * Tapped is a real 90° turn, the physical convention, and the slot changes
   * shape with it so a tapped permanent takes the table space it actually
   * takes instead of overlapping its neighbours. The badges do not turn with
   * the card: a tapped creature's power still has to be readable.
   *
   * `keywords` on the wire are DERIVED (view.go reads ch.Keywords), so a
   * granted ability shows here exactly like a printed one. The abbreviations
   * below are display only; nothing here decides what a keyword does.
   */
  // hover and anchor are injectable so the repo's SSR test harness (no DOM,
  // no pointer events, no $effect) can drive the panel's lifecycle through
  // the same HoverCard the component owns; production renders never pass them
  // and the defaults are exactly what the component built for itself before.
  let { card, size = 'tile', tucked = [], hover = new HoverCard(), anchor: anchorProp = null, tileOptions = null, options = null, open0 = false, faceTapped = undefined, willTap = undefined, canPay = undefined, art = false, copies = 1, planned = 0 }: {
    /** how many cards this one face stands for (CardStack): a number in its top right corner when more than one */
    copies?: number;
    /** how many of them auto-pay would tap */
    planned?: number;
    card: CardView;
    size?: 'tile' | 'large';
    /** art renders the face as an ART TILE: the card's
     *  art crop with a name strip, for a seat whose cards are below the
     *  layout profile's art-tile width. The P/T and counter pills stay. */
    art?: boolean;
    /** the cards lying under this one (lib/tucked): Auras, Equipment, cards it holds in exile */
    tucked?: Tucked[];
    hover?: HoverCard;
    anchor?: AnchorRect | null;
    /** tileOptions is the pending decision's offers for THIS object (see
     *  lib/cardoptions.ts): null when the decision offers this card nothing,
     *  in which case the tile carries no options affordance and no mark. It
     *  is the SAME fact behind 'highlight cards with valid options' and
     *  'highlight valid targets', so a card that is a valid target and a card
     *  you may cast both get it — no kind is special-cased. */
    tileOptions?: import('../lib/cardoptions').TileOptions | null;
    /** options is the whole pending bundle (cardoptions.CardOptions), handed
     *  down so each card TUCKED under this one can look up its OWN object's offers:
     *  an attached Equipment is rendered as a rider
     *  under its host, so even when the Equip is on the wire as a
     *  potential action the rider had no affordance of its own. Each rider
     *  that carries options (live or float-gated later rows) renders its own
     *  OptionPicker beside its name. */
    options?: CardOptions | null;
    /** faceTapped overrides the face's ROTATION presentation (and the slot
     *  shape that follows it) regardless of card.tapped — undefined keeps the
     *  card's own tapped state. CardStack's collapsed pile passes it: the pile
     *  face is a representative of the whole pile, and a MIXED pile (some
     *  members tapped, some ready — only ever a lands pile, since only the
     *  lands row merges tapped) is definitionally NOT all tapped, so its face
     *  presents ready and the ready plate carries the counts.
     *  It is presentation only: the object's real state stays on card.tapped
     *  and the inspector reads that, and the data-obj anchor stays the lead. */
    faceTapped?: boolean;
    /** a pile answers for its members: whether auto-pay would tap one of them */
    willTap?: boolean;
    /** likewise, whether one of them can pay for the cast being paid for by hand */
    canPay?: boolean;
    /** open0 seeds the menu's open/closed state, injectable for the repo's
     *  SSR test harness just as `hover`/`anchor` are: this environment has no
     *  DOM and no pointer events, so a test cannot click the badge to open
     *  the menu, and the options affordance's own state is what a test drives
     *  by hand the way it drives the detail panel. Production never passes it
     *  and the default is closed. */
    open0?: boolean;
  } = $props();

  const hasHaste = $derived(
    (card.keywords ?? []).some((k) => k.toLowerCase().split(' ')[0] === 'haste'),
  );
  const isDevoid = $derived(
    (card.keywords ?? []).some((k) => /^devoid\b/i.test(k)),
  );

  // Counters, sorted so a map's iteration order can never reach the rendered
  // output (determinism contract). Each is written the way the card says it.
  // A planeswalker's LOYALTY counter is deliberately pulled OUT of the generic
  // counter list and printed once, in the stats position a creature prints P/T
  // in — the number a walker player scans for gets its own reading, not a
  // two-letter chip in the happened-to-it pile (CR 306.5b/306.8: it is the
  // walker's life). Spell damage removes loyalty rather than marking damage,
  // so a walker tile never shows a damage chip either.
  const isPlaneswalker = $derived(card.types.includes('Planeswalker'));
  const loyalty = $derived(card.counters?.['LOYALTY']);
  const walkerLoyalty = $derived(isPlaneswalker && loyalty !== undefined);
  const counters = $derived(
    Object.entries(card.counters ?? {})
      .filter(([kind, n]) => n > 0 && !(isPlaneswalker && kind === 'LOYALTY'))
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
  );

  const isCreature = $derived(card.types.includes('Creature'));
  // On a creature +1/+1 and -1/-1 counters show as the colour of the numbers
  // they changed, however they add up; the details list them. Without a power
  // and toughness to colour, they keep their label.
  const ptCounters = $derived(isCreature ? counters.filter(([kind]) => changesPT(kind)) : []);
  const labelled = $derived(counters.filter((c) => !ptCounters.includes(c)));
  const showStats = $derived((isCreature || card.damage > 0) && !isPlaneswalker);

  // The Auras and Equipment under this one, deepest first, so the first
  // attached lies nearest the host; and the cards it holds in exile, beside it.
  const attached = $derived(tucked.filter((t) => t.how === 'attached').reverse());
  const held = $derived(tucked.filter((t) => t.how === 'exiled').reverse());

  // The tap symbol beside the P/T: a reminder that a creature or artifact makes
  // mana, which its art does not say (a land needs none). It is a mark, not a
  // control, and dims while summoning sickness keeps it from tapping.
  const makesMana = $derived(card.produces != null && !card.types.includes('Land'));
  const sickTap = $derived(sickUntappableManaSource(card));

  // One hover state per tile: pointer dwell or keyboard focus opens the
  // detail; leave/blur/Escape close it. onOpen captures this tile's rect so
  // the fixed panel anchors where the card is. The tile is a tooltip
  // trigger in the ARIA sense (reveals extra info on hover/focus), which is
  // why the div carries role="button" + tabindex + aria-describedby; there
  // is deliberately no click activation.
  let root = $state<HTMLElement | null>(null);
  // The panel's anchor. In production only capture() sets it (from the tile's
  // rect once a pointer event arrives); a test injects one so the open panel
  // can be rendered without a DOM. initialAnchor reads the prop once, at
  // mount/SSR time, so the compiler never sees a prop read in a reactive
  // position — the injected anchor is a seed, not a stream.
  const initialAnchor = () => anchorProp ?? null;
  let anchor = $state<AnchorRect | null>(initialAnchor());

  // PANEL LIFETIME FOLLOWS THE OBJECT, NOT THE MOUNTING. When this tile's
  // object no longer exists (destroyed, bounced, merged into a stacked group)
  // the tile leaves the DOM under the pointer and pointerleave never fires
  // — and worse, when the board re-renders, Svelte can hand this same
  // instance a DIFFERENT card with no pointer event at all, silently
  // re-targeting the open panel to a card the reader never asked for (the
  // exact reported bug). So on every card change the tile re-feeds the id it
  // is now rendering and HoverCard closes a panel opened for another object
  // or re-points an armed dwell. superviseRendering is the rendering half of
  // the contract; supervise ("the object left the visible set") still serves
  // the hand fans, whose triggers are keyed per card and never re-used.
  $effect(() => {
    hover.superviseRendering(card.id);
  });

  // On the board a token's shape says that it is one; its label and its details keep the full name.
  const shownName = $derived(card.is_token ? card.name.replace(/ Token$/, '') : card.name);
  // The paired bot's pick names this card (to cast, activate, attack or block
  // with, or target), and the pending decision offers it something.
  const advised = $derived(tileOptions ? botPick.obj(card.id) : null);

  // Colour-matched border for battlefield art tiles so every permanent reads
  // as a distinct, physical piece on the felt (including multicolour & Devoid).
  const tileFrame = $derived(
    cardFrame(card.mana_cost ?? '', card.types, card.name, isDevoid).tileBorder,
  );

  const flies = $derived(isCreature && (card.keywords ?? []).some((k) => k.toLowerCase() === 'flying'));
  // It can neither attack nor tap for an ability yet.
  const sick = $derived(isCreature && card.summon_sick && !card.attacking && !hasHaste);

  // Whether the artwork is there; without it the tile is a typeset blank.
  let hasArt = $state(untrack(() => images.artUrl(card.printing.name, imageFacts(card)) !== null));

  // Board blocking (lib/combatboard): the attacker's letter, worn by the
  // attacker and by each creature picked to block it.
  const combatTag = $derived(combatBoard.tags.get(card.id) ?? null);
  function onTileClick(e: MouseEvent): void {
    // the number opens and closes the pile (CardStack)
    if ((e.target as Element | null)?.closest?.('.copies')) return;
    if (combatBoard.click(card.id)) {
      e.stopPropagation();
      return;
    }
    if (tileOptions && tileOptions.tone === 'initiative' && tileOptions.list.length === 1) {
      e.stopPropagation();
      tileOptions.post(tileOptions.list[0].index, false, e.ctrlKey || e.metaKey);
      return;
    }
    if (landTaps.click([card.id])) {
      e.stopPropagation();
      return;
    }
    // Nothing to do with it: read it. A pile opens to its cards instead (CardStack).
    if (!tileOptions && !(e.currentTarget as Element | null)?.closest?.('.stacked')) hover.tap(card.id, capture);
  }

  function capture(): void {
    const r = root?.getBoundingClientRect();
    anchor = r ? { left: r.left, top: r.top, right: r.right } : null;
  }
</script>

<div class="tile-wrap" class:flies class:named={art} class:has-under={attached.length > 0} class:has-held={held.length > 0} style:--under={attached.length || undefined} style:--held={held.length > 0 ? heldWidth(tucked) : undefined}>
<div
  class="card-tile card-tile--{size}"
  data-tone={tileOptions?.tone ?? ''}
  data-options={tileOptions ? tileOptions.list.length : undefined}
  data-bot-pick={advised !== null || undefined}
  data-selected={tileOptions && tileOptions.pickedOrder.length > 0 ? tileOptions.pickedOrder.join(',') : undefined}
  class:tapped={faceTapped ?? card.tapped}
  class:sick
  class:attacking={card.attacking}
  class:autopay-tap={willTap ?? autoPayPreview.has(card.id)}
  class:can-pay={canPay ?? landTaps.usable([card.id])}
  class:art
  class:token={card.is_token}
  class:pile={copies > 1}
  class:art-native={art && hasArt}
  style:--tile-frame={tileFrame}
  data-obj={card.id}
  data-combat-role={combatTag?.role}
  data-combat-declared={combatTag?.declared || undefined}
  style:--combat-tint={combatTag ? `var(--block-${combatTag.tint})` : undefined}
  data-combat-armed={combatTag?.armed || undefined}
  onclick={onTileClick}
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
  {#if copies > 1}<span class="copies" class:planned={planned > 0} data-stack-count aria-hidden="true">{planned > 0 && planned < copies ? `${planned} of ${copies}` : `×${copies}`}</span>{/if}
  <div class="slot">
    <div class="face"><CardImage {card} {size} pt={false} artOnly={art} onresolved={(v) => (hasArt = v)} />{#if sick}<span class="mist" role="img" aria-label="Summoning sick"></span>{/if}</div>
    {#if art}<span class="art-name" aria-hidden="true">{shownName}</span>{/if}

    {#if combatTag}
      <span class="combat-tag data" data-combat-tag={combatTag.letter} title={combatTag.role === 'attacker' ? `Attacker ${combatTag.letter}` : combatTag.letter === '?' ? 'Now click the attacker to block' : `Blocks attacker ${combatTag.letter}`}>{combatTag.role === 'blocker' && combatTag.letter !== '?' ? '⛨' : ''}{combatTag.letter}</span>
    {/if}

    {#if card.attacking && !combatTag}<span class="attack-tag" data-attacking title="Attacking">{ACTION_GLYPHS.attack}</span>{/if}

    <!-- The numbers stand in the right corner, as on a printed card; what the
         card can do stands in the left one. In a row too full to lie side by
         side the right edge is the one that stays in sight (Quadrant). -->
    {#if showStats || walkerLoyalty}
      <div class="stats">
        {#if isCreature}<span class="stats__pt data" class:changed={ptCounters.length > 0} class:damaged={card.damage > 0} title={ptCounters.length > 0 ? `Power and toughness, with ${ptCounters.map(([kind, n]) => counterTitle(kind, n)).join(' and ')}` : 'Power and toughness'}>{card.power}/{card.toughness}</span>{/if}
        {#if showStats && card.damage > 0}<span class="stats__dmg data" title="damage marked">{card.damage}</span>{/if}
        {#if walkerLoyalty}<span class="stats__loyalty data" title="loyalty">{loyalty}</span>{/if}
      </div>
    {/if}
    {#if labelled.length || makesMana || card.keywords?.length}
      <div class="abilities">
        {#if labelled.length}
          <div class="counters">
            {#each labelled as [kind, n] (kind)}
              <span class="chip" title={counterTitle(kind, n)}>{counterMark(kind, n)}</span>
            {/each}
          </div>
        {/if}
        {#if makesMana || card.keywords?.length}
          <div class="marks">
            {#if makesMana}<span class="makes-mana" class:sick-tap={sickTap} title={sickTap ? SICK_TAP_REASON : 'Makes mana'}><TapSymbol label={sickTap ? `Makes mana, ${SICK_TAP_REASON}` : 'Makes mana'} /></span>{/if}
            {#if card.keywords?.length}<KeywordIcons keywords={card.keywords} cap={3} size={15} />{/if}
          </div>
        {/if}
      </div>
    {/if}
  </div>
</div>

{#if tileOptions && (combatTag === null || combatTag.declared)}
  <!-- Outside the role=button tile: OptionPicker owns the one shared direct /
       radial / long-list affordance used by every board anchor. Suppressed while
       combatBoard renders the cleaner board-native attack/block badge. -->
  <OptionPicker {tileOptions} subject="for {card.name}" cardName={card.name} {open0} collapseTapActions />
{/if}

<!-- Behind the tile and beside it in the DOM, not inside its role="button":
     each has controls of its own. -->
{#each held as t, i (t.card.id)}
  <div class="held" style:--at={i}>
    <TuckedCard tucked={t} host={card} tileOptions={options ? tileOptionsOf(options, t.card.id) : null} castable={options?.elsewhere?.has(t.card.id) ?? false} />
  </div>
{/each}
{#each attached as t, i (t.card.id)}
  <div class="under" style:--at={i}>
    <TuckedCard tucked={t} host={card} tileOptions={options ? tileOptionsOf(options, t.card.id) : null} />
  </div>
{/each}
</div>

{#if hover.show && anchor}
  <CardDetail {card} anchor={anchor} />
{/if}

<style>
  /* The wrapper is one flow item in the row (it was the card-tile before:
     inline-block, so a row of cards is a row of tiles). The card-tile and
     any attached riders pack inside it exactly as they did, and the options
     affordance anchors to the wrapper so it can overlay the face without
     becoming a child of the role="button" tile. */
  .tile-wrap {
    /* how much of its left side the card before it covers: name and marks start past it */
    --hid: var(--over, 0px);
    position: relative;
    display: inline-block;
  }
  /* A creature that flies hangs a little over the table: raised, its shadow on
     the felt under it. The shadow lies flat whichever way the card is turned. */
  .tile-wrap.flies:not(.has-under) > .card-tile { top: -4px; }
  .tile-wrap.flies::before {
    content: '';
    position: absolute;
    inset: auto 1% -13px;
    height: 24px;
    background: radial-gradient(closest-side, rgb(0 0 0 / 0.9), rgb(0 0 0 / 0.65) 45%, transparent);
    pointer-events: none;
  }
  .card-tile {
    position: relative;
    /* its marks stay under the card that lies over it, whose power and toughness are there */
    isolation: isolate;
    display: inline-block;
  }
  /* The board marking: a tile whose object the pending decision
     offers something to wears the panel's own initiative/offered register,
     so 'cards you may act on' and 'valid targets' read as the SAME fact in
     the SAME two tones the seat panel already uses — a blocked decision
     (targets, blocks, modes) warms to --initiative, an open window (cast /
     activate) cools to --offered. This is a ring around the tile, separate
     from the attacking rim (which is an inset shadow on the slot and means
     something else), so the two never overwrite each other. */
  .card-tile[data-tone='initiative'] {
    box-shadow:
      0 0 0 2px var(--initiative);
  }
  .card-tile[data-tone='offered'] {
    box-shadow:
      0 0 0 2px var(--offered);
  }
  .card-tile[data-tone=''] {
    box-shadow: none;
  }
  /* The paired bot's pick: a dashed ring outside the offer ring, so it never
     reads as an offer or as the player's own selection. */
  .card-tile[data-bot-pick] {
    outline: 2px dashed var(--primary);
    outline-offset: 3px;
  }
  /* A tile with something already picked gets the strong edge as well as the
     ordinal chip, so a half-chosen board is readable in one pass. */
  .card-tile[data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--felt-sunk);
  }
  .card-tile[data-tone='initiative'][data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--initiative);
  }
  .card-tile[data-tone='offered'][data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--offered);
  }
  .card-tile--tile {
    --w: var(--card-w, 90px);
  }
  .card-tile--large {
    --w: var(--card-w-large, 220px);
  }

  /* The slot is the space the permanent occupies on the table. Untapped that
     is the card; tapped it is the card turned a quarter, which is wider and
     shorter — so the slot changes shape too and a tapped permanent stops
     colliding with whatever is beside it. */
  .slot {
    position: relative;
    width: var(--w);
    aspect-ratio: 63 / 88;
    transition: width 0.14s ease-out;
  }
  .card-tile.tapped .slot {
    width: calc(var(--w) * 88 / 63);
    aspect-ratio: 88 / 63;
  }
  .face {
    position: absolute;
    top: 50%;
    left: 50%;
    line-height: 0;
    transform: translate(-50%, -50%) rotate(0deg);
    transform-origin: center;
    /* Motion answers the action: a permanent turns when it taps. */
    transition: transform 0.14s ease-out;
  }
  .card-tile.tapped .face {
    transform: translate(-50%, -50%) rotate(90deg);
  }
  /* Art tile: the face zooms onto the art box of the normal card image (the
     upper half) and a name strip replaces the unreadable title line. The
     slot keeps the card's size, so the sizing maths is unchanged. */
  .card-tile.art .slot {
    overflow: hidden;
    border-radius: var(--radius-card);
    aspect-ratio: 626 / 457;
  }
  .card-tile.art:not(.art-native) .face :global(.blank__title) {
    display: none;
  }
  /* Uncropped native landscape art tile with a tactile coloured border and
     title bar ABOVE the art so nothing covers the artwork. */
  /* Uncropped native landscape art tile: title ABOVE the art, full art
     rectangle in the middle, keywords + P/T on ONE footer row BELOW the art —
     nothing overlaps the artwork at all. */
  .card-tile.art-native {
    padding: 1.5px;
    border-radius: calc(var(--radius-card) + 1px);
    background: var(--tile-frame, #7d828c);
    box-shadow: 0 2px 6px rgb(0 0 0 / 0.5), inset 0 1px 0 rgb(255 255 255 / 0.18);
    height: auto;
    transition: transform 0.14s ease-out, filter 0.14s ease-out;
  }
  /* The shadow above takes the offer ring's place; a card you can target gets the ring back. */
  :global(html[data-asking='target']) .card-tile.art-native[data-tone='initiative'] { box-shadow: 0 0 0 2px var(--initiative), 0 2px 6px rgb(0 0 0 / 0.5); }
  :global(html[data-asking='target']) .card-tile.art-native[data-tone='initiative'][data-selected] { box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--initiative); }
  /* A card whose picture is missing, or still on its way, leans the same, so nothing moves when it comes. */
  .card-tile.art.tapped {
    transform: rotate(9deg);
    filter: brightness(0.76) saturate(0.75);
  }
  .card-tile.art.tapped .slot { width: var(--w); aspect-ratio: 626 / 457; }
  .card-tile.art-native.tapped .slot { aspect-ratio: auto; }
  .card-tile.art:not(.art-native).tapped .face { transform: translate(-50%, -50%); }
  .card-tile.art-native .slot {
    display: flex;
    flex-direction: row;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    aspect-ratio: auto;
    height: auto;
    border-radius: calc(var(--radius-card) - 1px);
    overflow: hidden;
    background: color-mix(in srgb, var(--felt-sunk) 92%, #000);
  }
  .card-tile.art-native .art-name {
    position: static;
    order: -1;
    flex: 0 0 100%;
    width: 100%;
    box-sizing: border-box;
    padding: 2px 5px 2px calc(5px + var(--hid));
    background: color-mix(in srgb, var(--felt-sunk) 92%, #000);
    border-bottom: 1px solid rgb(255 255 255 / 0.12);
  }
  /* A token is no card: its top is an arch. */
  .card-tile.art-native.token { border-radius: 50% 50% calc(var(--radius-card) + 1px) calc(var(--radius-card) + 1px) / calc(var(--w) * 0.24) calc(var(--w) * 0.24) calc(var(--radius-card) + 1px) calc(var(--radius-card) + 1px); }
  .card-tile.art-native.token .slot { border-radius: 50% 50% calc(var(--radius-card) - 1px) calc(var(--radius-card) - 1px) / calc(var(--w) * 0.24 - 1px) calc(var(--w) * 0.24 - 1px) calc(var(--radius-card) - 1px) calc(var(--radius-card) - 1px); }
  .card-tile.art-native.token .art-name { padding: 4px 15% 0; text-align: center; }
  .card-tile.art-native.token .face :global(.card-image--crop img) { object-fit: cover; }
  /* many a token's picture has the black corners of its own arch: it is drawn a little larger, so they fall outside */
  .card-tile.art-native.token .face :global(.card-image--crop) { overflow: hidden; }
  .card-tile.art-native.token .face :global(.card-image--crop img) { transform: scale(1.18); transform-origin: 50% 85%; }
  .card-tile.art-native .face {
    position: relative;
    top: auto;
    left: auto;
    transform: none;
    flex: 0 0 100%;
    width: 100%;
    height: auto;
    line-height: 0;
  }
  .card-tile.art-native.tapped .face {
    transform: none;
  }
  .card-tile.art-native .face :global(.card-image--crop) {
    display: block;
    width: 100%;
    height: auto;
    aspect-ratio: 626 / 457;
    border-radius: 0;
  }
  .card-tile.art-native .face :global(.card-image--crop img) {
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
  }
  .art-name {
    position: absolute;
    left: 0;
    right: 0;
    top: 0;
    padding: 2px 4px;
    background: color-mix(in srgb, var(--felt-sunk) 82%, transparent);
    color: var(--ink);
    font-family: var(--font-narrow);
    font-size: var(--t-11);
    font-weight: 500;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    z-index: 2;
  }
  /* One face for several cards: the number on the top right corner, beside
     the name (or the arch of a token), and an edge as thick as a pile. */
  .copies {
    position: absolute;
    top: -4px;
    right: -4px;
    z-index: 4;
    padding: 0 4px;
    border-radius: var(--radius-card);
    box-shadow: 0 0 0 1px var(--felt-sunk);
    background: var(--primary);
    color: var(--on-primary);
    font: 700 var(--t-12)/1.35 var(--font-ui);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  /* room for a finger, away from the card */
  .copies::after { content: ''; position: absolute; inset: -8px -6px -2px -4px; }
  .copies.planned { background: var(--accent); color: var(--felt-sunk); }
  .card-tile.art.pile:not(.token) .art-name { padding-right: 1.25rem; }
  .card-tile.art.pile::before {
    content: '';
    position: absolute;
    z-index: -1;
    inset: 50% 0 -4px;
    border-radius: 0 0 var(--radius-card) var(--radius-card);
    background: color-mix(in srgb, var(--tile-frame, #7d828c) 45%, var(--felt-sunk));
  }
  /* Summoning sickness: the picture loses its colour under a swirl of mist. It
     stays still, and the name, the numbers and the marks lie over it. For
     creatures without haste only: a land that came in this turn still taps. */
  .card-tile.sick .face > :global(.card-image--crop) { filter: grayscale(0.85) brightness(0.82); }
  .mist {
    position: absolute;
    inset: 0;
    pointer-events: none;
    background: url('../assets/mist.svg') center / cover no-repeat;
  }
  /* a card without a picture is all words, and they stay readable */
  .card-tile:not(.art-native) .mist { opacity: 0.4; }
  /* The muted tap glyph: the same ↻ the live option draws, held at the
     bottom-right, dimmed and non-interactive, so a player reaching for a
     freshly-cast mana dork sees the affordance exist AND that it is not yet
     available. aria-disabled + the reason tooltip carry the why; the span
     remains pointer-targetable for the native title tooltip and has no click path. */
  /* Attacking is a red rim on the permanent itself, the same relationship the
     red arrow draws (survey #16). */
  .card-tile.attacking .slot::after {
    content: '';
    position: absolute;
    inset: 0;
    border-radius: var(--radius-card);
    box-shadow: inset 0 0 0 2px var(--danger);
    pointer-events: none;
  }

  /* Board blocking: the attacker's letter in a big disc, top right; the
     blockers picked for it wear the same letter in blue. The armed tile
     (clicked first, waiting for its partner) wears a double ring. */
  .combat-tag {
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    z-index: 3;
    min-width: 1.9em;
    height: 1.9em;
    padding: 0 0.35em;
    border-radius: 999px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: var(--t-16);
    font-weight: 700;
    line-height: 1;
    color: #fff;
    background: var(--danger);
    border: 3px solid var(--combat-tint, #fff);
    box-shadow: 0 2px 8px rgb(0 0 0 / 0.6);
    pointer-events: none;
  }
  .card-tile[data-combat-role='attacker'] .combat-tag { background: var(--attacker); color: var(--felt-sunk); }
  /* A declared attacker, where the badge that offered the attack was. */
  .attack-tag {
    position: absolute;
    top: 1.5rem;
    right: 2px;
    z-index: 2;
    display: grid;
    place-items: center;
    width: 1.375rem;
    height: 1.375rem;
    border: 1px solid var(--felt-sunk);
    border-radius: var(--radius);
    background: var(--attacker);
    color: var(--felt-sunk);
    font-size: var(--t-14);
    line-height: 1;
    pointer-events: none;
  }
  .card-tile[data-combat-role='blocker'] .combat-tag {
    background: var(--combat-tint);
    color: #10131a;
  }
  /* A phone's cards are small and overlap: the letter sits under the name, where
     the card is in sight, and leaves the picture alone. */
  :global(html:is([data-form='phone'], [data-form='short'])) .combat-tag {
    top: 1.3rem;
    left: calc(2px + var(--hid));
    transform: none;
    border-width: 2px;
    font-size: var(--t-12);
  }
  .card-tile[data-combat-role]:not([data-combat-declared]) {
    cursor: pointer;
  }
  .card-tile[data-combat-armed] {
    box-shadow: 0 0 0 3px #fff, 0 0 0 6px var(--accent) !important;
  }

  /* What the card can do, and the counters on it, tight in the left corner. */
  .abilities {
    position: absolute;
    left: var(--hid);
    bottom: 0;
    z-index: 2;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    max-width: calc(100% - 2.1rem - var(--hid));
  }
  .marks { display: flex; align-items: stretch; gap: 1px; }
  /* Three marks on a small tile: narrow enough for two in a row, or they stack up over the name. */
  .marks :global(.kw-icons:has(> :nth-child(3)) .kw-icon) { width: min(19px, calc(var(--w) * 0.22)); height: min(20px, calc(var(--w) * 0.23)); }
  .marks :global(.kw-icons:has(> :nth-child(3)) .kw-icon svg) { width: 80%; height: 80%; }
  /* While a cast is paid for by hand: a source that can pay for it. */
  .card-tile.can-pay {
    box-shadow: 0 0 0 1px var(--accent) !important;
    cursor: pointer;
  }
  /* Lands auto-pay would tap for the hand card pointed at: a solid ring, set
     off from the card's own coloured frame by a dark gap. */
  .card-tile.autopay-tap {
    box-shadow: 0 0 0 2px var(--felt-sunk), 0 0 0 5px var(--accent) !important;
  }

  /* A counter is a modification the player must SEE, not a number silently
     folded into power/toughness, so it is the one filled saturated mark on
     the face. (+1/+1 and -1/-1 are a colour of the power and toughness instead.) */
  .counters {
    display: flex;
    flex-wrap: wrap;
    gap: 1px;
    padding-left: 2px;
  }
  .chip {
    display: inline-flex;
    align-items: baseline;
    gap: 0.3em;
    background: var(--primary);
    color: var(--on-primary);
    font-size: var(--t-10);
    font-weight: 600;
    line-height: 1.35;
    letter-spacing: -0.03em;
    border-radius: var(--radius);
    padding: 0 2px;
  }

  .stats {
    position: absolute;
    right: 0;
    bottom: 0;
    z-index: 2;
    display: flex;
    align-items: stretch;
    background: color-mix(in srgb, var(--felt-sunk) 90%, transparent);
    border-radius: var(--radius) 0 0 0;
    overflow: hidden;
    font-size: var(--t-14);
    font-weight: 600;
    line-height: 1.35;
  }
  .makes-mana { display: inline-flex; align-items: center; padding: 2px 3px; background: color-mix(in srgb, var(--felt-sunk) 90%, transparent); border-radius: 0 var(--radius) 0 0; }
  .makes-mana.sick-tap { opacity: 0.45; }
  .stats__dmg {
    font-size: inherit;
    background: var(--danger);
    color: var(--mana-w);
    font-weight: 500;
    padding: 0 0.35em;
  }
  .stats__pt {
    font-size: inherit;
    color: var(--ink);
    font-weight: 700;
    padding: 0 0.35em;
  }
  .stats__pt.damaged { color: var(--ember); }
  /* damage keeps its own red number beside these */
  .stats__pt.changed { color: var(--pt-changed); }
  /* The walker's loyalty takes the same stats slot a creature's P/T takes:
     one number, bold, with a light edge so it reads as the walker's "life"
     rather than as a counter that happened to it (CR 306.5b). */
  .stats__loyalty {
    font-size: inherit;
    background: var(--primary);
    color: var(--on-primary);
    font-weight: 600;
    padding: 0 0.35em;
  }

  /* The cards under this one lie behind it, each showing its name strip
     (--peek) above the next. Quadrant gives the row's spare height as
     --tuck-room; with many cards the strips tighten to share it. */
  .tile-wrap.has-under {
    --peek: clamp(12px, calc(var(--tuck-room, 72px) / var(--under)), 20px);
    padding-top: calc(var(--peek) * var(--under));
  }
  /* An art tile's name is its top line; what the card offers hangs below it. */
  .tile-wrap.named > :global(.tile-actions) { top: 1.5rem; }
  /* The host's own offers stay on the host, not on the top strip. */
  .tile-wrap.has-under > :global(.tile-actions) { top: calc(var(--peek) * var(--under) + 1px); }
  .tile-wrap.named.has-under > :global(.tile-actions) {
    top: calc(var(--peek) * var(--under) + 1.5rem);
  }
  /* A card held in exile lies to the left, most of its picture showing. */
  .tile-wrap.has-held {
    --out: calc(var(--card-w, 90px) * var(--held));
    padding-left: var(--out);
  }
  .held {
    position: absolute;
    left: calc(var(--card-w, 90px) * 0.2 * var(--at));
    width: calc(var(--card-w, 90px) + 6px);
    top: calc(var(--under, 0) * var(--peek, 0px));
    bottom: 0;
  }
  .has-held > .card-tile,
  .has-under > .card-tile {
    z-index: 1;
  }
  .under {
    position: absolute;
    top: calc(var(--peek) * var(--at));
    left: var(--out, 0px);
    right: 0;
    bottom: calc(var(--peek) * (var(--under) - var(--at)) * 0.5);
  }
</style>
