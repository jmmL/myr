<script lang="ts">
  import type { CardView, Option, PaymentAction, PlayerView } from '../protocol';
  import { visibleHand } from '../lib/board';
  import { handFanLayout, PLAY_CARD_WIDTH, type HandFanSpec } from '../lib/handfan';
  import type { CardOptions, OffHandPlay } from '../lib/cardoptions';
  import { ACTION_GLYPHS, actionAccessibleLabel, laterLabel, isHandPick, singleActionIcon, tileScenario, tileOptions } from '../lib/cardoptions';
  import { inMenuOrder, needsRules, plannedOption, playWords, unpaidOption, unpaidPlays, unpaidReason, type PlayOption, type PlayWords } from '../lib/playwords';
  import { oracle } from '../lib/oracle';
  import CardImage from './CardImage.svelte';
  import OracleText from './OracleText.svelte';
  import ZoneIcon from './ZoneIcon.svelte';
  import CardDetail from './CardDetail.svelte';
  import { HoverCard, type AnchorRect } from '../lib/carddetail.svelte';
  import { pointerRelease } from '../lib/pointer';
  import { botPick } from '../lib/botpick.svelte';
  import { autoPayPreview, plannedTaps } from '../lib/autopaypreview.svelte';
  import { accessibilityStore } from '../lib/accessibility.svelte';

  /**
   * HandFan is the SEATED PLAYER'S OWN hand, drawn as real card faces along
   * the bottom edge — the competitive-client layout (Arena, MTGO, XMage:
   * full-size faces in a centred row that overlaps rather than shrinks as the
   * hand grows). In the resting state the fan sits half a card LOW and the
   * board clips the lower half (the peek): a hand card shows its top 50%
   * until it is hovered or keyboard-focused, when it rises the same half back
   * into the board (see the .handfan/.card:hover notes in the style block).
   * It is NOT PassiveHandFan, the spectator's read-only view of a hand drawn
   * in that seat's own panel on the board: the two share the face rendering
   * (CardImage), the overlap maths (lib/handfan) and the inspector contract,
   * but only this fan carries the decision's card options, the CAST/PLAY
   * shortcuts and the options menu.
   *
   * It renders ONLY for the seated player's own seat — `player` here is the
   * viewer's own PlayerView, whose hand is never redacted (view.go fills Hand
   * for the viewer's seat under every visibility). A spectator never mounts
   * it (Table.svelte gates on `seated`), but it still degrades honestly if it
   * is ever handed a null hand: a Go nil slice marshals to a literal JSON
   * `null` (view.go), and `handFan`/`visibleHand` both treat that as empty and
   * render nothing rather than throwing (the exact shape that once broke the
   * whole client — see the note in e2e/smoke.spec.ts).
   *
   * Hover/focus opens the SAME CardDetail panel every other card surface
   * opens, through the same HoverCard machinery — pointer dwell arms it,
   * keyboard focus opens it, leave/blur/Escape close it, and supervise keeps
   * a panel from hanging on a card that has since left the hand. The card
   * faces are CardImage (width from the `--card-w` custom property set on the
   * fan's container — never the `.card-image` width directly), so a hand card
   * gets exactly the same blank-vs-art treatment as a board tile.
   *
   * THE SAME OPTIONS AFFORDANCE AS A BOARD TILE, FROM THE SAME INDEX.
   * The board's tiles mark and menu the cards a pending decision offers
   * something to; a hand card was the blind spot — casting a card from hand
   * is the commonest decision a seat makes, and `tileOptions` (lib/cardoptions)
   * already returns exactly what a hand card needs: this card's options, its
   * picked ordinals, the tone, and the post callback. One mechanism, one
   * index, one post path: the affordance here is a FAN-SPECIFIC
   * PRESENTATION of the same data, not a second index or a second post path.
   * Each hand card wears the tone ring marking; one offer is a direct icon,
   * while several get a count badge and menu of the server's own labels. Both
   * post each option's own index, with a picked chip in click order — exactly what a board tile gets,
   * adapted to the fan's geometry. The shape
   * differs (the fan overlaps; a menu must open UP, the hand sits at the
   * board's bottom edge; and the tile's all-four-corners signal hierarchy
   * has no purchase on a bare face, so the badge marks the card's top edge).
   *
   * The fan never covers the seat panel's decision UI (that panel floats at
   * the TOP of the board, this fan at the BOTTOM) and never intercepts a
   * click meant for anything else: the container is pointer-events:none and
   * only each card face accepts the pointer, so the empty gutter between
   * cards and the area behind them stay click-through to the board below.
   */

  let {
    player,
    /** the room the fan may occupy, px. Left at 0 the component measures its own container width; a unit test passes a concrete number. */
    width = 0,
    /** the pending decision's card-indexed offers (the CardOptions bundle),
     *  or null for a spectator / when nothing is pending. A hand card the
     *  decision offers something to is marked and carries the same options
     *  menu as a board tile (each item posts the option's own index). */
    options = null,
    /** cards playable from outside the hand (cardoptions.offHandPlays), shown
     *  after the hand with the same controls and a tag naming their zone. */
    offHand = [],
    paymentActions = [],
    /** autoPay is the seat's Auto-pay preference: it only changes the CAST
     *  shortcut's wording ("with suggested mana" vs "then choose mana"); the
     *  route itself is SeatPanelState.castAction's. */
    autoPay = true,
    onCastPayment = null,
    /** open0 seeds the fan's open menu (by card id), injectable for the repo's
     *  SSR test harness just as CardTile's `open0` is: this environment has no
     *  DOM and no pointer events, so a test cannot click a badge to open the
     *  menu; the affordance's own state is what a test drives by hand the way
     *  it drives the detail panel. Production never passes it and the default
     *  is that no menu is open. */
    open0 = null,
    /** one face's width, px: the layout profile's hand size (one row unit x 1.1, cardsizing.splitHeights). */
    cardWidth = PLAY_CARD_WIDTH,
    /** the fraction of a face visible at rest (the layout profile's hand.visible). */
    visible = 0.5,
    /** whether a face rises to full height on hover (the profile's hand.raise); keyboard focus always raises. */
    raise = true,
    /** a phone held upright: a hand too wide for one readable row stands in two, the back row showing its top half */
    twoRows = false,
    /** a phone's tucked hand: a tap opens it instead of playing the card under the finger; dragging a card out still plays it */
    onOpen = null,
    /** explicit override for the accessibility CAST/PLAY chip toggle (defaults to accessibilityStore.showPlayChips). */
    /** the cards held as a fan: tilted, along an arc */
    arc = false,
    showChips = undefined,
  }: { arc?: boolean; onOpen?: (() => void) | null; twoRows?: boolean; cardWidth?: number; visible?: number; raise?: boolean; showChips?: boolean; player: PlayerView; width?: number; options?: CardOptions | null; offHand?: OffHandPlay[]; open0?: number | null; paymentActions?: PaymentAction[]; autoPay?: boolean; onCastPayment?: ((action: PaymentAction, holdPriority: boolean) => void) | null } = $props();

  /** intoView shifts the menu of a card at the edge of the screen back onto it. */
  function intoView(node: HTMLElement) {
    const { left, right } = node.getBoundingClientRect();
    const dx = left < 4 ? 4 - left : Math.min(0, window.innerWidth - 4 - right);
    if (dx !== 0) node.style.translate = `${dx}px 0`;
  }

  const chipsVisible = $derived(showChips ?? accessibilityStore.showPlayChips);

  const hand = $derived([...(visibleHand(player) ?? []), ...offHand.map((play) => play.card)]);
  const zoneOf = $derived(new Map(offHand.map((play) => [play.card.id, play.zone])));

  const GAP = 10;
  // The constraint is the room the BOARD has, so the fan never grows past the
  // viewport and the overlap tightens instead.
  //
  // This measures the full-width track element, NOT the fan row inside it.
  // Observing the fan itself measured this component's own output -- the row's
  // width is set from layout.rowWidth, so maxWidth settled at whatever width
  // the fan had already chosen and the constraint never bound. The overlap
  // path was reachable only from a unit test passing `width` explicitly; in a
  // real client a large hand simply ran off the board. The track is laid out
  // by the board and never by the fan, which is what makes it a real
  // measurement.
  let container = $state<HTMLElement | null>(null);
  let measured = $state(0);
  $effect(() => {
    if (container === null) return;
    const ro = new ResizeObserver((es) => {
      measured = es[0]?.contentRect.width ?? 0;
    });
    ro.observe(container);
    return () => ro.disconnect();
  });
  const room = $derived(width > 0 ? width : measured);
  /** how much of a back-row card shows above the front row */
  const BACK_SHOWS = 0.5;
  const inTwo = $derived(twoRows && hand.length > 5);
  const faceW = $derived(Math.max(24, Math.round(inTwo ? cardWidth * 0.85 : cardWidth)));
  const perRow = $derived(inTwo ? Math.ceil(hand.length / 2) : hand.length);
  const maxW = $derived(room > 0 ? Math.max(faceW, room) : Number.MAX_SAFE_INTEGER);
  // The layout MATH and the CSS --card-w take the same face width, so step
  // and overlap tighten against the real face size.
  const spec: HandFanSpec = $derived({ cardWidth: faceW, gap: GAP, maxWidth: maxW });
  const layout = $derived(handFanLayout(perRow, spec));
  const leftOf = (i: number): number => (i % perRow) * layout.step + (i >= perRow ? ((2 * perRow - hand.length) * layout.step) / 2 : 0);
  /** the hand held as a fan: each card's tilt, and its drop along the arc the tilts make */
  const TILT = 2.5;
  const SPREAD = 14;
  function pose(i: number): { tilt: number; drop: number } {
    const n = hand.length;
    if (!arc || inTwo || n < 2) return { tilt: 0, drop: 0 };
    const each = Math.min(TILT, SPREAD / n);
    const tilt = (i - (n - 1) / 2) * each;
    const rad = (tilt * Math.PI) / 180;
    return { tilt, drop: (layout.step / ((each * Math.PI) / 180)) * (1 - Math.cos(rad)) };
  }
  // The resting peek: the fan sits (1 - visible) of a card LOW and the board
  // clips it; a raised face pays that back. data-peek keeps the three named
  // readings for anything keyed on them.
  const peek = $derived(Math.max(0, Math.min(1, 1 - visible)));
  const peekMode = $derived(visible >= 1 ? 'always' : raise ? 'hover' : 'never');

  // One hover state for the whole fan, same contract as CardTile/PassiveHandFan.
  const hover = new HoverCard();
  let hovered = $state<CardView | null>(null);
  let anchor = $state<AnchorRect | null>(null);

  // The options menu is this hand's own open/closed state: at most one card's
  // menu is open at a time (the same single-open contract a board tile has),
  // tracked here because a fan's cards are per-item instances and the fan
  // keeps per-card menu state in one place, keyed by card id. Nothing on the
  // wire drives it and nothing outside reads it.
  // svelte-ignore state_referenced_locally
  let openCard = $state<number | null>(open0);
  // A menu ends with the decision it was opened at: left open through a pass, it came back at the next one.
  $effect(() => {
    if (openCard !== null && !(options && tileOptions(options, openCard)) && !paymentActions.some((action) => action.cast.object === openCard)) openCard = null;
  });
  // A cast the hand card's chips show apart from the plain CAST: a cast
  // through a mode word (kicked, flashback, ...) or an alternative cost.
  function isCastVariant(o: PlayOption): boolean {
    return o.kind === 'cast' && (!!o.mode || (o.alt_cost_index ?? 0) > 0);
  }
  function variantWord(o: Option): string {
    return o.mode || 'alt_cost';
  }
  // The printed text of the cards one of whose plays it helps to name (a second kicker, an alternative cost).
  let rules = $state<Record<string, string>>({});
  $effect(() => {
    let gone = false;
    for (const c of hand) {
      const ways: PlayOption[] = [
        ...(options ? tileOptions(options, c.id)?.list ?? [] : []),
        ...paymentActions.filter((action) => action.cast.object === c.id).map(plannedOption),
        ...unpaidPlays(player.potential_actions ?? [], c.id).map(unpaidOption),
      ];
      if (!ways.some(needsRules)) continue;
      void oracle.text(c.name).then((text) => {
        if (!gone && text?.oracle_text) rules[c.name] = text.oracle_text;
      });
    }
    return () => { gone = true; };
  });
  function words(o: PlayOption, c: CardView): PlayWords {
    return playWords(o, c.name, player.potential_actions ?? [], rules[c.name] ?? '');
  }
  function handAbilityChip(o: Option): string | null {
    if (o.kind !== 'ability' && o.kind !== 'activate') return null;
    if (/\bcycling\b/i.test(o.label)) return 'Cycle';
    if (/\bchannel\b/i.test(o.label)) return 'Channel';
    if (/\bninjutsu\b/i.test(o.label)) return 'Ninjutsu';
    if (/\bforetell\b/i.test(o.label)) return 'Foretell';
    if (/\btransmute\b/i.test(o.label)) return 'Transmute';
    return null;
  }
  function hasSecondLandPlay(list: readonly Option[]): boolean {
    return list.filter((o) => o.kind === 'play_land').length > 1;
  }
  function toggleCard(id: number) {
    openCard = openCard === id ? null : id;
  }
  function openForCard(id: number) {
    return openCard === id;
  }
  function closeMenuOnEscape(event: KeyboardEvent): void {
    if (event.key !== 'Escape') return;
    if (drag !== null) {
      event.preventDefault();
      cancelDrag();
      return;
    }
    if (openCard === null) return;
    event.preventDefault();
    openCard = null;
  }

  // Drag-onto-battlefield to cast/play a directPlay hand card: lifting a card
  // above the hand track (or >= 72px upward) arms the drop and releasing plays
  // or casts it; releasing back inside the hand or pressing Escape cancels.
  interface DragState {
    cardId: number;
    pointerId: number;
    startX: number;
    startY: number;
    dx: number;
    dy: number;
    active: boolean;
    overBoard: boolean;
    verb: 'cast' | 'play' | 'cycle' | 'choose';
    run: (holdPriority: boolean) => void;
    payment?: PaymentAction;
  }
  const DRAG_THRESHOLD_PX = 8;
  const DRAG_UP_FALLBACK_PX = 72;
  let drag = $state<DragState | null>(null);
  let suppressClickUntil = 0;

  // A tucked hand (onOpen) only opens: by a tap or by drawing it up. Its cards
  // wear no buttons, and until the finger that opened it is well gone nothing
  // under it answers, so a quick second tap cannot play a card.
  const OPEN_GUARD_MS = 400;
  let drawnOpen = false;
  function openHand(): void {
    suppressClickUntil = Date.now() + OPEN_GUARD_MS;
    onOpen?.();
  }
  function guardClick(event: MouseEvent): void {
    if (Date.now() >= suppressClickUntil) return;
    event.stopPropagation();
    event.preventDefault();
  }

  function startDrag(
    event: PointerEvent,
    cardId: number,
    verb: 'cast' | 'play' | 'cycle' | 'choose',
    run: (holdPriority: boolean) => void,
    payment?: PaymentAction,
  ): void {
    if (event.button !== 0 || !event.isPrimary) return;
    // Prevent native browser image/text drag-and-drop from hijacking card drags
    // when the user grabs the artwork <img> or rules text.
    event.preventDefault();
    drag = {
      cardId,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      dx: 0,
      dy: 0,
      active: false,
      overBoard: false,
      verb,
      run,
      payment,
    };
  }

  function onDragMove(event: PointerEvent): void {
    if (drag === null || event.pointerId !== drag.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (!drag.active) {
      if (Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) return;
      if (onOpen) {
        if (dy > -DRAG_THRESHOLD_PX) return;
        drag = null;
        drawnOpen = true;
        clearHover();
        openHand();
        return;
      }
      hover.close();
      autoPayPreview.set(plannedTaps(drag.payment));
    }
    const trackTop = container?.getBoundingClientRect().top ?? 0;
    const overBoard = (trackTop > 0 && event.clientY < trackTop - 12) || dy <= -DRAG_UP_FALLBACK_PX;
    drag = { ...drag, dx, dy, active: true, overBoard };
  }

  function onDragUp(event: PointerEvent): void {
    if (drawnOpen) {
      drawnOpen = false;
      suppressClickUntil = Date.now() + OPEN_GUARD_MS;
      return;
    }
    if (drag === null || event.pointerId !== drag.pointerId) return;
    const current = drag;
    drag = null;
    if (!current.active) return;
    suppressClickUntil = Date.now() + 250;
    autoPayPreview.clear();
    if (current.overBoard) {
      current.run(event.ctrlKey || event.metaKey);
    }
  }

  function cancelDrag(): void {
    drawnOpen = false;
    if (drag === null) return;
    if (drag.active) {
      suppressClickUntil = Date.now() + 250;
      autoPayPreview.clear();
    }
    drag = null;
  }

  // TIE THE PANEL TO THE OBJECT, NOT TO A POINTER EVENT: if the hovered card
  // leaves the hand (played, discarded, exiled) while the pointer is still
  // over it, its element is removed and pointerleave never fires — the panel
  // would hang on a card that no longer exists. Re-feed the present set on
  // every change; HoverCard closes when the one it shows is gone.
  $effect(() => {
    if (hovered !== null) hover.supervise(hovered.id, hand);
  });

  function rectOf(el: HTMLElement): AnchorRect {
    const r = el.getBoundingClientRect();
    return { left: r.left, top: r.top, right: r.right };
  }
  function armFor(c: CardView, el: HTMLElement, payment?: PaymentAction) {
    hovered = c;
    autoPayPreview.set(plannedTaps(payment));
    hover.arm(c.id, () => {
      anchor = rectOf(el);
    });
  }
  function openFor(c: CardView, el: HTMLElement, payment?: PaymentAction) {
    hovered = c;
    autoPayPreview.set(plannedTaps(payment));
    hover.open(c.id, () => {
      anchor = rectOf(el);
    });
  }
  function clearHover() {
    autoPayPreview.clear();
    hover.close();
  }
  $effect(() => () => autoPayPreview.clear());
</script>

<!-- The menu may be open while focus is on a card face or the document body,
     so Escape belongs at window scope. The capture-phase table hotkey guard
     sees the still-open role=menu first; this bubble handler then closes only
     the hand picker, leaving an End Turn/hard-skip run intact. -->
<svelte:window onkeydown={closeMenuOnEscape} onpointermove={onDragMove} onpointerup={onDragUp} onpointercancel={cancelDrag} />

{#if hand.length > 0}
  <!-- The track spans the board and is the measured element; the fan row is
       packed per the layout setting (data-align, default centred) inside it.
       Both are pointer-transparent; only a face claims the pointer — and the
       resize stepper (ZoneStepper), which re-enables the pointer on itself. -->
  <div class="handtrack" role="presentation" bind:this={container} onclickcapture={guardClick}>
  <div class="handfan" class:overlap={layout.overlap > 0} data-motion-anchor={`${player.seat}:hand`} style:width="{layout.rowWidth}px" style:--card-w="{faceW}px" style:--back="{inTwo ? BACK_SHOWS : 0}" data-rows={inTwo ? 2 : 1} style:--overlap="{layout.overlap}px" style:--peek={peek} data-peek={peekMode} data-align="center">
    {#each hand as c, i (c.id)}
      <!-- A hand card is NOT a board permanent: no tapped/attacking/counters
           chrome, just the face plus the shared hover inspector. When the
           pending decision offers this card something it also carries the
           same options affordance a board tile gets — the tone ring, the
           options badge + menu (each item posting its own index),
           and the picked chip — adapted to the fan. -->
      {@const opt = options ? tileOptions(options, c.id) : null}
      {@const payment = paymentActions.find((action) => action.cast.object === c.id)}
      {@const planned = payment ? words(plannedOption(payment), c) : null}
      {@const landPlay = opt?.list.find((action) => action.kind === 'play_land')}
      <!-- An option the hand card's chips carry (the lone land play, every
           cast variant) is taken out of the badge's count and menu. A cast
           variant is a cast with a mode (kicked, flashback, ...) or through an
           alternative cost (alt_cost_index, mode "": Flare of Malice's
           sacrifice), which must be told apart from the plain CAST: it went
           unseen as a second cast glyph or a bare CAST chip (arena, 21 Dec
           2026). -->
      <!-- Auto Mana already supplies CAST for its matching base cast. Keep
           unrelated offers visible, but remove that exact legacy duplicate. -->
      {@const legacyActions = opt?.list.filter((action) => action.index !== payment?.base_option_index && !(payment && isCastVariant(action)) && !(payment && action === landPlay && !hasSecondLandPlay(opt.list))) ?? []}
      <!-- A card with a CAST shortcut may also be offered other ways to cast it
           (kicked, flashback, ...: the option's mode). Each gets its own worded
           chip under CAST, so the choice is as visible as the plain cast instead
           of a lone glyph whose meaning shows only on hover. -->
      {@const castVariants = payment && opt ? opt.list.filter((action) => isCastVariant(action) && action.index !== payment.base_option_index) : []}
      <!-- With a CAST chip up, a lone land play (a modal DFC's land back face:
           Boggart Trawler's Boggart Bog) gets its PLAY chip under the cast
           variants; it was hidden behind CAST (arena, 21 Dec 2026). -->
      {@const landChip = payment && landPlay && !hasSecondLandPlay(opt?.list ?? []) ? landPlay : null}
      <!-- The float-gated abilities a hand card would gain once mana floats
           (laterByObj): a plan-less cast is one of them, so a hand card with
           no live option and no payment action still gets a badge whose menu
           opens to a disabled "(tap other mana first)" row. The badge is now
           a pure count of live + later rows. -->
      <!-- A "later" row is dropped once the card already has a live cast: on an
           engine that pays for itself (dirac) "(tap other mana first)" is never
           actionable, and beside the live cast it reads as a second, broken one. -->
      {@const late = !payment && opt && !legacyActions.some((action) => action.kind === 'cast') ? (opt.later ?? []) : []}
      <!-- A lone cast with no payment plan (a cast the planner cannot price, such
           as Eaten Alive's either-or cost) gets the same worded CAST chip as a
           planned one, instead of a glyph; the cost choice follows as a prompt. -->
      {@const soloCast = !payment && late.length === 0 && legacyActions.length === 1 && legacyActions[0].kind === 'cast' ? legacyActions[0] : null}
      {@const actionCount = soloCast ? 0 : legacyActions.length + late.length}
      <!-- A question about the hand itself ("discard a card") is answered on the
           card: the glow says it can be picked and the whole face picks it, so
           no badge covers the next card's name. -->
      {@const pick = !payment && late.length === 0 && legacyActions.length === 1 && isHandPick(legacyActions[0]) ? legacyActions[0] : null}
      {@const showAffordance = !!opt && actionCount > 0 && !(actionCount === 1 && late.length === 0 && legacyActions[0] === landPlay)}
      <!-- A lone land with no drop left this turn is dimmed with a tooltip
           instead of a wide text banner that spills across neighbouring cards. -->
      {@const spentLand = c.types.includes('Land') && !!options && !payment && !landPlay && player.land_drop_spent === true}
      <!-- A card with BOTH Cast and another hand play (e.g. Jolted Awake's
           Cast + Cycling, Burst Lightning's Kicker, or an MDFC's land back
           face) opens a clear Arena-style choice popover on click or drag so
           the player can never accidentally cycle when trying to cast. -->
      <!-- The ways only their cost keeps from being offered stand in the menu too, greyed out:
           a card cast without its kicker, one land short, is seen to have had one. -->
      {@const unpaid = opt || payment ? unpaidPlays(player.potential_actions ?? [], c.id) : []}
      {@const hasMultiPlay = (unpaid.length > 0 && ((!!payment && !!onCastPayment) || legacyActions.length > 0)) || (!!payment && !!onCastPayment && (castVariants.length > 0 || !!landChip || legacyActions.length > 0)) || (!payment && legacyActions.length > 1 && legacyActions.some((a) => a.kind === 'cast' || a.kind === 'play_land'))}
      <!-- One-click or drag-to-battlefield cast/play when the card has a single unambiguous default action. -->
      {@const directPlay = !hasMultiPlay && (!!pick || (!!payment && castVariants.length === 0 && !landChip && !!onCastPayment) || (!!soloCast && !!opt) || (!!landPlay && !payment && !!opt))}
      {@const soloHandAbility = !payment && !soloCast && !landPlay && late.length === 0 && legacyActions.length === 1 ? handAbilityChip(legacyActions[0]) : null}
      {@const canDrag = (directPlay && !pick) || hasMultiPlay || (soloHandAbility === 'Cycle' && !!opt)}
      {@const hasVariants = (payment && (castVariants.length > 0 || !!landChip || isCastVariant(plannedOption(payment)))) || (!!soloCast && isCastVariant(soloCast))}
      {@const isDragging = drag !== null && drag.active && drag.cardId === c.id}
      {@const dragVerb = hasMultiPlay ? 'choose' : soloHandAbility === 'Cycle' ? 'cycle' : landPlay && !payment ? 'play' : 'cast'}
      <!-- The paired bot's pick names this card: what it would cast or play. -->
      {@const advised = opt || payment ? botPick.obj(c.id) : null}
      <div
        class="card"
        class:marked={!!opt}
        class:elsewhere={zoneOf.has(c.id)}
        class:direct-play={directPlay}
        class:can-drag={canDrag}
        class:dragging={isDragging}
        class:drop-ready={isDragging && drag?.overBoard}
        data-obj={c.id}
        data-dragging={isDragging ? (drag?.overBoard ? 'ready' : 'active') : undefined}
        style:left="{leftOf(i)}px"
        style:--tilt="{pose(i).tilt}deg"
        style:--drop="{pose(i).drop}px"
        style:top={inTwo && i >= perRow ? 'calc(var(--card-w) * 88 / 63 * var(--back))' : undefined}
        style:transform={isDragging ? `translate(${drag!.dx}px, ${drag!.dy}px) scale(1.04)` : undefined}
      >
        <div
          class="face"
          class:spent-land={spentLand}
          data-tone={opt?.tone ?? (canDrag ? 'offered' : '')}
          data-bot-pick={advised !== null || undefined}
          data-options={opt ? opt.list.length : undefined}
          data-selected={opt && opt.pickedOrder.length > 0 ? opt.pickedOrder.join(',') : undefined}
          title={spentLand ? 'No land drop left this turn' : hasMultiPlay ? `Click or drag to choose how to play ${c.name}` : soloHandAbility === 'Cycle' ? `${legacyActions[0].label} (cannot cast right now)` : pick ? pick.label : directPlay ? (landPlay && !payment ? `${landPlay.label} (drag to battlefield or click)` : payment ? (autoPay ? `Drag to battlefield or click to cast ${c.name} with suggested mana` : `Drag to battlefield or click to cast ${c.name}`) : `${soloCast ? words(soloCast, c).text : ''} (drag to battlefield or click)`) : undefined}
          tabindex="0"
          role="button"
          use:pointerRelease
          ondragstart={(e) => e.preventDefault()}
          onpointerdown={(e) => {
            if (!canDrag && !onOpen) return;
            const run = (hold: boolean) => {
              if (hasMultiPlay) openCard = c.id;
              else if (soloHandAbility === 'Cycle' && opt) opt.post(legacyActions[0].index, false, hold);
              else if (payment && onCastPayment) onCastPayment(payment, hold);
              else if (soloCast && opt) opt.post(soloCast.index, false, hold);
              else if (landPlay && !payment && opt) opt.post(landPlay.index, false, hold);
            };
            startDrag(e, c.id, dragVerb, run, payment);
          }}
          onpointerenter={(e) => { if (!drag?.active) armFor(c, e.currentTarget, payment); }}
          onpointerleave={() => { if (!drag?.active) clearHover(); }}
          onfocus={(e) => openFor(c, e.currentTarget, payment)}
          onblur={clearHover}
          onkeydown={(e) => {
            hover.keydown(e);
            if ((e.key === 'Enter' || e.key === ' ') && (directPlay || hasMultiPlay) && !e.defaultPrevented) {
              e.preventDefault();
              if (onOpen) openHand();
              else if (hasMultiPlay) toggleCard(c.id);
              else if (pick) opt?.post(pick.index, false);
              else if (payment && castVariants.length === 0 && !landChip && onCastPayment) onCastPayment(payment, e.ctrlKey || e.metaKey);
              else if (soloCast && opt) opt.post(soloCast.index, false, e.ctrlKey || e.metaKey);
              else if (landPlay && !payment && opt) opt.post(landPlay.index, false, e.ctrlKey || e.metaKey);
            }
          }}
          onclick={(e) => {
            if (onOpen) {
              openHand();
              return;
            }
            if (hasMultiPlay) {
              toggleCard(c.id);
              return;
            }
            if (!directPlay) return;
            if (pick) opt?.post(pick.index, false);
            else if (payment && castVariants.length === 0 && !landChip && onCastPayment) onCastPayment(payment, e.ctrlKey || e.metaKey);
            else if (soloCast && opt) opt.post(soloCast.index, false, e.ctrlKey || e.metaKey);
            else if (landPlay && !payment && opt) opt.post(landPlay.index, false, e.ctrlKey || e.metaKey);
          }}
          aria-describedby={hover.show && hovered?.id === c.id ? `card-detail-${c.id}` : undefined}
        >
          <CardImage card={c} />
        </div>
        {#if isDragging}
          <span class="drag-pill" class:ready={drag?.overBoard} data-drag-hint aria-live="polite">
            {drag?.overBoard ? `Release to ${drag.verb}` : 'Drag to battlefield'}
          </span>
        {/if}
        {#if hasMultiPlay && openForCard(c.id)}
          <ul class="menu menu--choice" role="menu" use:intoView data-hand-choice-menu aria-label="Choose how to play {c.name}">
            {#if payment && onCastPayment}
              <li role="none">
                <button class="menu__item menu__item--primary" type="button" role="menuitem" use:pointerRelease onclick={(event) => { openCard = null; onCastPayment(payment, event.ctrlKey || event.metaKey); }}>
                  <OracleText text={planned?.text ?? ''} />
                </button>
              </li>
            {/if}
            {#each castVariants as v (v.index)}
              <li role="none">
                <button class="menu__item" type="button" role="menuitem" use:pointerRelease onclick={(event) => { openCard = null; opt?.post(v.index, false, event.ctrlKey || event.metaKey); }}>
                  <OracleText text={words(v, c).text} />
                </button>
              </li>
            {/each}
            {#if landChip}
              <li role="none">
                <button class="menu__item" type="button" role="menuitem" use:pointerRelease onclick={(event) => { openCard = null; opt?.post(landChip.index, false, event.ctrlKey || event.metaKey); }}>
                  <OracleText text={words(landChip, c).text} />
                </button>
              </li>
            {/if}
            {#each inMenuOrder(legacyActions) as o (o.index)}
              <li role="none">
                <button class="menu__item" type="button" role="menuitem" use:pointerRelease onclick={(event) => { openCard = null; opt?.post(o.index, false, event.ctrlKey || event.metaKey); }}>
                  <OracleText text={words(o, c).text} />
                </button>
              </li>
            {/each}
            {#each inMenuOrder(unpaid) as a, j (`unpaid-${j}`)}
              <li role="none">
                <button class="menu__item menu__item--unpaid" type="button" role="menuitem" aria-disabled="true" data-unpaid onclick={(event) => event.stopPropagation()}>
                  <OracleText text={words(unpaidOption(a), c).text} />
                  <span class="unpaid__why"><OracleText text={unpaidReason(a)} /></span>
                </button>
              </li>
            {/each}
          </ul>
        {/if}
        {#if showAffordance && !onOpen}
          <!-- The options affordance sits OUTSIDE the role="button" face so a
               real button is never nested inside one; it anchors near the
               card's TOP EDGE (a bare face has no corner meaning to preserve).
               In an overlap fan it sits above the later face but clears that
               card's exposed left edge so the raise hover remains reachable. -->
          {@const scenario = late.length > 0 ? null : tileScenario(opt)}
          <div class="tile-actions">
            {#if pick}
              <!-- the face is the button -->
            {:else if legacyActions.length === 1 && late.length === 0}
              {@const action = legacyActions[0]}
              {@const icon = singleActionIcon(action)}
              {@const abilityWord = handAbilityChip(action)}
              <button
                class="action-icon badge--{opt.tone}"
                class:action-word={abilityWord !== null}
                class:selected={opt.pickedOrder.length > 0}
                type="button"
                data-single-action
                use:pointerRelease
                data-action-icon={icon}
                aria-label={actionAccessibleLabel(action)}
                title={actionAccessibleLabel(action)}
                onclick={(event) => opt.post(action.index, false, event.ctrlKey || event.metaKey)}
              >
                {#if abilityWord}
                  <span aria-hidden="true">{abilityWord}</span>
                {:else}
                  <span aria-hidden="true">{ACTION_GLYPHS[icon]}</span>
                {/if}
              </button>
            {:else}
              <button
                class="badge badge--{opt.tone}"
                class:selected={opt.pickedOrder.length > 0}
                type="button"
                aria-haspopup="menu"
                aria-expanded={openForCard(c.id)}
                aria-label={scenario
                  ? `${actionCount} ${scenario.noun} for ${c.name}`
                  : `${actionCount} actions for ${c.name}`}
                title="Options for {c.name}"
                data-action-icon={scenario?.icon}
                use:pointerRelease
                onclick={() => toggleCard(c.id)}
              >
                {#if scenario}
                  <span class="badge__icon" aria-hidden="true">{ACTION_GLYPHS[scenario.icon]}</span>
                {/if}
                <span class="badge__n data">{actionCount}</span>
              </button>
            {/if}
            {#if opt.pickedOrder.length > 0}
              <span class="sel data" aria-label="picked {opt.pickedOrder.join(', ')}">{opt.pickedOrder.join(',')}</span>
            {/if}
            {#if !hasMultiPlay && openForCard(c.id) && (actionCount > 1 || late.length > 0)}
              <ul class="menu" role="menu" aria-label="Options for {c.name}">
                {#each legacyActions as o (o.index)}
                  <li role="none">
                    <button class="menu__item" type="button" role="menuitem" use:pointerRelease onclick={(event) => opt.post(o.index, false, event.ctrlKey || event.metaKey)}>
                      <OracleText text={words(o, c).text} />
                    </button>
                  </li>
                {/each}
                {#each late as a, j (`later-${a.obj}-${a.ability}-${j}`)}
                  <li role="none">
                    <button class="menu__item menu__item--later" type="button" role="menuitem" aria-disabled="true" data-later-ability={a.ability} onclick={(event) => event.stopPropagation()}>
                      {laterLabel(a)}
                    </button>
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
        {/if}
        {#if zoneOf.has(c.id)}
          {@const zone = zoneOf.get(c.id)!}
          <span class="zone-tag data" class:zone-tag--word={zone === 'command'} data-offhand-zone={zone} role="img" aria-label={`In ${zone === 'exile' ? 'exile' : `the ${zone}`}`} title={`In ${zone === 'exile' ? 'exile' : `the ${zone}`}`}>
            {#if zone === 'command'}{zone}{:else}<ZoneIcon {zone} />{/if}
          </span>
        {/if}
        <!-- Gate on the object ID, never object identity: every live view
             refresh hands this keyed each a FRESH CardView for the same id,
             so `hovered === c` flipped false and unmounted the open panel
             while the pointer never left the (kept) element. Render the
             fresh `c` so the open inspector shows the refreshed data, the
             same contract a board tile's CardDetail has. -->
        <!-- An open menu stands where the inspector would: the menu wins. -->
        {#if hover.show && hovered?.id === c.id && anchor && !(openForCard(c.id) && (hasMultiPlay || (showAffordance && (actionCount > 1 || late.length > 0))))}
          <CardDetail card={c} anchor={anchor} />
        {/if}
        {#if (chipsVisible || hasVariants) && !onOpen}
          {#if payment}
            <button class="payment-shortcut" type="button" data-payment-card={payment.id} use:pointerRelease aria-label={autoPay ? `${planned?.text} with suggested mana` : `${planned?.text}, then choose mana`} title={autoPay ? 'Cast with suggested mana' : 'Cast, then choose the mana to pay with'} onclick={(event) => onCastPayment?.(payment, event.ctrlKey || event.metaKey)}>{planned?.chip}</button>
            {#each castVariants as v, j (v.index)}
              <button class="payment-shortcut cast-variant" type="button" data-cast-variant={variantWord(v)} style:top="calc(1.55rem + {j + 1} * 1.5rem)" use:pointerRelease aria-label={words(v, c).text} title={words(v, c).text} onclick={(event) => opt?.post(v.index, false, event.ctrlKey || event.metaKey)}>{words(v, c).chip}</button>
            {/each}
            {#if landChip}
              <button class="payment-shortcut cast-variant" type="button" data-play-land={landChip.index} style:top="calc(1.55rem + {castVariants.length + 1} * 1.5rem)" use:pointerRelease aria-label={landChip.label} title={landChip.label} onclick={(event) => opt?.post(landChip.index, false, event.ctrlKey || event.metaKey)}>Play</button>
            {/if}
          {:else if soloCast && opt}
            <button class="payment-shortcut" type="button" data-solo-cast={soloCast.index} use:pointerRelease aria-label={words(soloCast, c).text} title={words(soloCast, c).text} onclick={(event) => opt.post(soloCast.index, false, event.ctrlKey || event.metaKey)}>{words(soloCast, c).chip}</button>
          {:else if landPlay && opt}
            <button class="payment-shortcut" type="button" data-play-land={landPlay.index} use:pointerRelease aria-label={landPlay.label} title={landPlay.label} onclick={(event) => opt.post(landPlay.index, false, event.ctrlKey || event.metaKey)}>Play</button>
          {/if}
        {/if}
      </div>
    {/each}
  </div>
  </div>
{/if}

<style>
  /* The fan floats along the bottom of the felt, centred, above the viewer's
     own board (their quadrant's lands row), the bottom edge of the play area.
     pointer-events:none on the row means only a card face (set back to auto
     below) ever claims the pointer — the empty gutter and the space behind
     the fan stay click-through, and the fan can never eat a click or hover
     meant for the seat panel's decision UI (which floats at the TOP of the
     board, the opposite edge). */
  .handtrack {
    position: absolute;
    left: var(--own-seat-w, 0px);
    right: 0;
    bottom: 0;
    z-index: 6;
    pointer-events: none;
  }
  /* The dotted outline: up while the hand's resize
     stepper is being used (handHover) and for FLASH_MS after any hand
     adjustment — including one made in the Game Options panel, which pulses
     the same shared store this track reads. */
  /* The fan owns the bottom edge after the fixed identity bay; together they
     make one seat strip. The track, not the cards, consumes --own-seat-w, so
     overlap tightening still follows the actual room available.

     The peek: the whole fan sits half a card
     LOW so the board's own overflow:hidden (Table.svelte .board) clips the
     lower half — the normal state exposes exactly the top 50% of every hand
     card. The offset is relative (50% of the fan's own height, which is one
     card height in the 63:88 ratio), so it stays exactly half whatever
     --play-card-w becomes; no pixel constant. A card's hovered/focused
     translateY(-50%) (below) pays exactly that half back, so its full face
     returns inside the board on hover/focus. */
  .handfan {
    position: relative;
    margin-inline: auto;
    height: calc(var(--card-w) * 88 / 63 * (1 + var(--back, 0)));
    transform: translateY(calc(var(--peek, 0.5) * 100%));
    pointer-events: none;
    transition: transform 0.16s ease-out;
  }
  /* The peek modes (the three
     readings of "slide up"):
     - hover (the shipped default): the half-clipped rest above, raised on
       hover/focus — the base rules, unchanged.
     - always: full cards, never clipped — the fan rests inside the board.
       The hover raise stays as emphasis.
     - never: no slide-up at all — the half-clipped rest stays and the hover
       raise is suppressed (the pointer arm below); the keyboard arm
       (.card:has(:focus-visible)) deliberately KEEPS its raise, because a
       keyboard user must still be able to bring the focused card into view.
       The hover CardDetail inspector still reads a card in this mode. */
  .handfan[data-peek='always'] {
    transform: translateY(0);
  }
  .handfan[data-peek='never'] .card:hover {
    transform: translateY(0);
  }
  /* Cards are positioned by the layout's step. At rest their faces paint in
     DOM order: the later card covers the earlier face in the shared band.
     Keep the resting card free of stacking contexts (including transform and
     filter), so its z-indexed controls can rise above neighbouring faces.
     Those controls are then anchored clear of the neighbour's exposed left
     edge (see .tile-actions below) — escaping alone would paint them over
     the exact strip the raise hover reads. */
  .card {
    position: absolute;
    top: var(--drop, 0px);
    width: var(--card-w);
    aspect-ratio: 63 / 88;
    pointer-events: auto;
    cursor: pointer;
    transition: transform 0.12s ease-out;
  }
  /* The hovered / focused face lifts off the row, the competitive raise, and
     the faces behind it go under rather than over it. The raise is the same
     relative half the fan shifted down (the fan's height IS one card height),
     so a hovered card's full face sits back inside the board — the peek is
     repaid in full, and the card keeps the z-index that holds it above the
     neighbours it overlaps.

     The focus arm is `.card:has(:focus-visible)`, NOT `.card:focus-visible`:
     tabindex lives on the inner .face, not the card (so a real
     options button is never nested inside a role=button), the element the
     keyboard focuses is the FACE, and a :focus-visible on .card itself could
     never match again — the old selector was dead, leaving a keyboard user
     with neither the raise nor the outline (caught by the geometry fixture,
     HandFan.geometry.test.ts). :has() restores the parity structurally, off
     the element that is actually focused.

     The descendant form has NO .face qualifier on purpose: a card's options
     affordance puts MORE focusables inside the card — the direct-action
     icon, the count badge and (once open) its menu items, all real buttons
     beside the role="button" face. Tabbing from the face onto any of them
     blurs the face, so a `.face:focus-visible`-qualified :has() would drop
     the card back to its half-clipped rest while keyboard focus stayed on
     that card's action — the raise must follow ANY focused descendant, which
     is also what keeps the badge and its open menu usable inside the raised
     card (caught by the geometry fixture's action-control steps). A mouse
     click on those controls does not set :focus-visible, but the pointer arm
     `.card:hover` already holds the card up then. The outline stays on the
     face for the same reason as before (below). */
  .card.direct-play .face,
  .card.can-drag .face {
    cursor: grab;
    user-select: none;
    -webkit-user-drag: none;
    touch-action: none;
  }
  .card.dragging {
    z-index: 40;
    transition: none;
    pointer-events: none;
  }
  .card.dragging .face {
    cursor: grabbing;
    filter: brightness(1.06);
    box-shadow: 0 14px 32px rgb(0 0 0 / 0.65), 0 0 0 2px var(--offered);
    border-radius: var(--radius-card);
  }
  .card.drop-ready .face {
    box-shadow: 0 18px 40px rgb(0 0 0 / 0.72), 0 0 0 2.5px var(--primary);
  }
  .drag-pill {
    position: absolute;
    top: -1.75rem;
    left: 50%;
    transform: translateX(-50%);
    white-space: nowrap;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--instrument);
    border: 1px solid var(--edge-inst);
    color: var(--ink-dim);
    font-family: var(--font-ui);
    font-size: var(--t-11);
    font-weight: 600;
    box-shadow: 0 3px 10px rgb(0 0 0 / 0.55);
    pointer-events: none;
  }
  .drag-pill.ready {
    background: var(--primary);
    border-color: var(--primary);
    color: var(--felt-sunk);
  }
  .card:hover,
  .card:has(:focus-visible) {
    transform: translateY(calc(var(--peek, 0.5) * -100% - var(--drop, 0px)));
    z-index: 10;
  }
  /* The buttons keep their place on the screen while the card rises behind them: riding up with it, they left the pointer that was
     on its way to them. Same distance and timing as the rise above. A menu still opens from the card's risen top. */
  .payment-shortcut,
  .badge,
  .action-icon {
    transition: transform 0.12s ease-out;
  }
  .handfan:not([data-peek='never']) .card:hover:not(.dragging) :is(.payment-shortcut, .badge, .action-icon),
  .card:not(.dragging):has(:focus-visible) :is(.payment-shortcut, .badge, .action-icon) {
    transform: translateY(calc(var(--peek, 0.5) * var(--card-w) * 88 / 63 + var(--drop, 0px)));
  }
  .card:hover .face,
  .card.dragging .face,
  .card:has(:focus-visible) .face { transform: none; }
  .handfan[data-peek='never'] .card:hover:not(.dragging) .face { transform: rotate(var(--tilt, 0deg)); }
  .card:hover .face,
  .card:has(:focus-visible) .face {
    filter: brightness(1);
  }
  /* The paired bot's pick: a dashed ring outside the offer ring, so it never
     reads as an offer or as the player's own selection. Focus overrides it. */
  .face[data-bot-pick] {
    outline: 2px dashed var(--primary);
    outline-offset: 3px;
  }
  .face:focus-visible {
    outline: 2px solid var(--initiative);
    outline-offset: 1px;
  }
  /* The board marking, restated on a hand card: a card the pending decision
     offers something to wears the seat panel's own initiative/offered
     register (see lib/seatpanel toneOf) — blocked (targets/blocks/modes)
     warms to --initiative, an open window (cast/activate) cools to
     --offered. This is a ring around the face, the same grammar the board
     tiles use. */
  .face[data-tone='initiative'] {
    box-shadow:
      0 0 0 2px var(--initiative);
    border-radius: var(--radius-card);
    filter: brightness(1.02);
  }
  .face[data-tone='offered'] {
    box-shadow:
      0 0 0 2px var(--offered);
    border-radius: var(--radius-card);
    filter: brightness(1.02);
  }
  .face[data-tone=''] {
    box-shadow: none;
  }
  /* KEYBOARD FOCUS MUST NOT SCROLL THE BOARD. The resting face's lower half
     lies outside the board's overflow:hidden box, and a browser reveals a
     newly focused element by scrolling every scrollable ancestor — an
     overflow:hidden box IS one — so Tab-focusing a hand card scrolled the
     whole board up by the clip depth (measured 73-75px: the felt jumps, the
     board's top row is cut). A negative scroll-margin shrinks the reveal rect
     past the clipped half, so the face is already fully "revealed" and the
     board never scrolls; it changes nothing else (no other scroll-into-view
     targets a hand card — the transcript scroller is unrelated). The margin
     is deliberately more than the exact half (44/63) so sub-pixel rounding at
     the clip edge cannot leave a 1-2px scroll behind, and it stays relative
     to the card width like every other offset here. Measured via
     HandFan.geometry.test.ts. */
  .face {
    /* As in CardTile and PassiveHandFan: the box's line box must not add
       descender space below the CardImage, or a fallback font changes the
       card's measured height from its 63:88 shape. */
    line-height: 0;
    /* the tilt is on the face, not the card, so the card's buttons stay level and above its neighbours */
    transform: rotate(var(--tilt, 0deg));
    scroll-margin-bottom: calc(var(--card-w) * -50 / 63);
    filter: brightness(0.88);
    transition: filter 0.12s ease-out, transform 0.12s ease-out;
  }
  .face[data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--felt-sunk);
    border-radius: var(--radius-card);
  }
  .face[data-tone='initiative'][data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--initiative);
  }
  .face[data-tone='offered'][data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 0 4px var(--offered);
  }

  /* The options affordance, anchored to the card's TOP edge. Unlike a board
     tile, a bare face has no corner that already means something (no keyword
     marks, no state band), and the hand must OPEN UPWARD — it sits at the
     board's bottom, so a menu that opened down would leave the felt. The
     later faces cover earlier faces in the shared band; because each face
     carries its own dim filter while the card stays free of a stacking
     context, this z-indexed affordance joins the handfan's shared stacking
     context and paints above every resting face. */
  .tile-actions {
    position: absolute;
    top: 1px;
    right: 1px;
    z-index: 20;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 2px;
    line-height: 1;
  }
  /* A phone's hand cards are small: the name keeps its line. */
  :global(html:is([data-form='phone'], [data-form='short'])) .tile-actions { top: 1.35rem; }
  /* In an OVERLAPPING fan a card's own top-right corner lies UNDER the next
     card's face, so the affordances are anchored to the card's VISIBLE right
     edge instead: left = the next card's left edge (100% of a face minus the
     fan's overlap) plus a small gap. Anchoring from the LEFT, not the right,
     is load-bearing: a right-anchored box of any real width extends back
     across the neighbour's exposed left strip and wins the hit-test there, so
     the raise gesture — `.card:hover`, and Playwright's hover actionability —
     landed on the affordance instead of the neighbour's face (the mirror of
     the buried-button bug). Starting the box a few px
     inside the neighbour leaves its leftmost edge its own face, while the
     affordance centre still sits over the neighbour's face (asserted in
     HandFan.geometry.test.ts). The last card has no next face to clear, so it
     keeps the corner anchor. */
  .handfan.overlap .tile-actions {
    right: auto;
    left: calc(100% - var(--overlap) + 4px);
  }
  /* In an overlapping fan, anchor CAST/PLAY on the card's own exposed left
     strip (below the title/mana bar) so it stays visually attached to its own
     card and never covers the neighbour's artwork or exposed left edge. */
  .handfan.overlap .payment-shortcut {
    right: auto;
    left: 4px;
  }
  .handfan.overlap .card:last-child .tile-actions {
    left: auto;
    right: 1px;
  }
  .handfan.overlap .card:last-child .payment-shortcut {
    left: auto;
    right: 4px;
  }
  .badge,
  .action-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 2px;
    /* +25% over 1.1rem, matching OptionPicker's badge. */
    min-width: 1.375rem;
    height: 1.375rem;
    padding: 0 0.25rem;
    border-radius: var(--radius);
    border: var(--edge-w) solid var(--edge-inst);
    background: var(--instrument);
    color: var(--ink);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    font-weight: 600;
    cursor: pointer;
  }
  .badge--initiative {
    background: var(--initiative);
    border-color: var(--initiative);
    color: var(--felt-sunk);
  }
  .badge--offered {
    background: var(--offered);
    border-color: var(--offered);
    color: var(--felt-sunk);
  }
  .badge.selected,
  .action-icon.selected {
    outline: 2px solid var(--ink);
    outline-offset: 1px;
  }
  .action-icon {
    width: 1.6875rem;
    padding: 0;
    font-size: calc(var(--t-14) * 1.25);
    line-height: 1;
  }
  .action-icon.action-word {
    width: auto;
    padding: 0 0.4rem;
    font-size: var(--t-10);
    font-weight: 700;
  }
  .sel {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 1rem;
    height: 1rem;
    padding: 0 0.2rem;
    border-radius: var(--radius);
    background: var(--ink);
    color: var(--felt-sunk);
    font-size: var(--t-10);
    font-weight: 600;
  }
  .badge__n {
    font-size: inherit;
  }
  .badge:hover,
  .badge[aria-expanded='true'],
  .action-icon:hover {
    border-color: var(--ink-dim);
    color: var(--ink);
  }
  /* The payment shortcut is deliberately a word, not the generic star
     glyph: it is the card's primary action and should stay legible in a
     densely fanned hand.  Land plays use the same direct affordance so a
     hand land never requires opening the ACTIONS panel. */
  /* A card beside the hand can be played from where it sits: it glows, and wears its zone's mark
     below the title bar so the card's top-edge controls stay clear. */
  .card.elsewhere:not(.dragging) .face {
    box-shadow: var(--elsewhere-glow);
    border-radius: var(--radius-card);
    filter: brightness(1.02);
  }
  .card.elsewhere:not(.dragging) .face[data-selected] {
    box-shadow: 0 0 0 2px var(--ink), 0 0 12px 4px var(--elsewhere);
  }
  .zone-tag {
    position: absolute;
    top: 1.5rem;
    left: 2px;
    z-index: 21;
    display: grid;
    place-items: center;
    width: 1.375rem;
    height: 1.375rem;
    border-radius: 999px;
    border: 1px solid var(--elsewhere);
    background: #2a1740;
    color: #ecdcff;
    pointer-events: none;
  }
  /* A phone's hand writes each cost under the name: the mark stands above the card instead, upright or on its side. */
  :global(html:is([data-form='phone'], [data-form='short'])) .zone-tag {
    top: -1.125rem;
    left: 0.375rem;
  }
  /* on its side the counters float just above the hand, so the mark sits lower, across the card's edge */
  :global(html[data-form='short']) .zone-tag {
    top: -0.625rem;
    width: 1.125rem;
    height: 1.125rem;
  }
  :global(html[data-form='short']) .zone-tag :global(svg) {
    width: 0.8125rem;
    height: 0.8125rem;
  }
  .zone-tag :global(svg) {
    width: 1rem;
    height: 1rem;
  }
  .zone-tag--word {
    width: auto;
    padding: 0 0.3rem;
    font-size: var(--t-10);
    font-weight: 700;
  }
  /* A land when the drop is spent is quietly dimmed (full explanation in title). */
  .face.spent-land {
    filter: brightness(0.62) saturate(0.75);
  }
  .payment-shortcut {
    position: absolute;
    /* Sit just below the card's title/mana bar so CAST/PLAY never covers the
       card name or mana pips on either overlapped or unoverlapped hands. */
    top: 1.55rem;
    right: 4px;
    z-index: 21;
    min-width: 2.6rem;
    height: 1.375rem;
    padding: 0 0.25rem;
    border: var(--edge-w) solid var(--offered);
    border-radius: var(--radius);
    background: var(--offered);
    color: var(--felt-sunk);
    font-family: var(--font-ui);
    font-size: var(--t-10);
    font-weight: 700;
    cursor: pointer;
    /* a card's other half goes by its own name here */
    max-width: calc(var(--card-w) - 8px);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .payment-shortcut:hover { border-color: var(--ink); color: var(--felt-sunk); }
  .cast-variant { background: var(--felt-sunk); color: var(--offered); }
  .cast-variant:hover { color: var(--offered); }
  /* The menu opens UP, above the fan, so it is never clipped by the board's
     bottom edge (the fan's own row is at the bottom of the felt). */
  .menu {
    position: absolute;
    bottom: calc(100% + 3px);
    right: 0;
    z-index: 30; /* over the buttons of the cards behind it */
    margin: 0;
    padding: 2px;
    list-style: none;
    min-width: 9rem;
    max-width: 14rem;
    max-height: 12rem;
    overflow-y: auto;
    background: var(--instrument);
    border: var(--edge-w) solid var(--edge-inst);
    border-radius: var(--radius);
    box-shadow: var(--shadow-lift);
  }
  .menu__item {
    display: block;
    width: 100%;
    text-align: left;
    background: none;
    border: 0;
    border-left: 2px solid transparent;
    border-radius: 0;
    color: var(--ink-inst);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    line-height: 1.35;
    padding: var(--sp-1) var(--sp-2);
    cursor: pointer;
  }
  .menu__item:hover,
  .menu__item:focus-visible {
    background: color-mix(in srgb, var(--ink) 7%, var(--instrument));
    border-left-color: var(--ink-dim);
    color: var(--ink);
  }
  /* A later row (cardoptions.laterByObj): an ability the hand card would gain
     once mana floats — the plan-less cast included. Dashed/dimmed and never
     clickable; its label says to tap other mana first. Mirrors OptionPicker's
     .menu__item--later so the hand surface reads the same as a board tile. */
  @media (hover: none) {
    .menu__item { min-height: 44px; }
  }
  .menu--choice {
    left: 50%;
    right: auto;
    transform: translateX(-50%);
    bottom: calc(100% + 6px);
    min-width: 11.5rem;
    border-color: var(--primary);
  }
  .menu__item--primary {
    font-weight: 700;
    color: var(--primary);
  }
  .menu__item--unpaid,
  .menu__item--unpaid:hover,
  .menu__item--unpaid:focus-visible {
    background: none;
    border-left-color: transparent;
    color: var(--ink-dim);
    cursor: not-allowed;
  }
  .unpaid__why {
    display: block;
  }
  .menu__item--later {
    color: var(--ink-dim);
    cursor: not-allowed;
    font-style: italic;
  }
</style>
