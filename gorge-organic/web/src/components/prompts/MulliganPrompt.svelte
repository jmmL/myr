<script lang="ts">
  import { onMount } from 'svelte';
  import type { CardView, Decision, Option, View } from '../../protocol';
  import { hotkeyAction } from '../../lib/hotkeys';
  import { keymapStore } from '../../lib/keymap.svelte';
  import { modalPickerOpen } from '../../lib/modals';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { mulliganPhase } from '../../lib/prompts/decision';
  import { pointerRelease } from '../../lib/pointer';
  import { digitMap, renderedOrder } from '../../lib/prompts/order';
  import CardImage from '../CardImage.svelte';
  import CardDetail from '../CardDetail.svelte';
  import { HoverCard, type AnchorRect } from '../../lib/carddetail.svelte';
  import Digit from './Digit.svelte';
  import BotPickTag from './BotPickTag.svelte';
  import { botPick } from '../../lib/botpick.svelte';

  /**
   * MulliganPrompt is the London round's renderer: the keep/mulligan half
   * shows the opening hand and two numbered choices; the bottom half shows
   * the hand as toggles (bottoming is irreversible, so even a one-card
   * bottom toggles and commits with its button). Choices are resolved by
   * option KIND, never by count or label.
   */
  let { decision, view, logic, seat, taken = 0 }: { decision: Decision; view: View; logic: SeatPanelState; seat: number; /** mulligans this seat has taken */ taken?: number } = $props();

  const mull = $derived(mulliganPhase(decision));
  const mine = $derived(view.players.find((p) => p.seat === seat) ?? null);
  const handById = $derived(new Map((mine?.hand ?? []).map((c) => [c.id, c])));
  const digits = $derived(digitMap(renderedOrder(decision, { filter: '' })));
  const bottomCount = $derived(decision.min);
  const playDrawLabel = $derived(view.active >= 0 ? (view.active === seat ? 'On the play' : 'On the draw') : null);
  const hover = new HoverCard();
  let hovered = $state<CardView | null>(null);
  let anchor = $state<AnchorRect | null>(null);
  function rectOf(el: HTMLElement): AnchorRect {
    const r = el.getBoundingClientRect();
    return { left: r.left, top: r.top, right: r.right };
  }
  function armCard(c: CardView, el: HTMLElement): void {
    hovered = c;
    hover.arm(c.id, () => { anchor = rectOf(el); });
  }
  function openCard(c: CardView, el: HTMLElement): void {
    hovered = c;
    hover.open(c.id, () => { anchor = rectOf(el); });
  }
  $effect(() => {
    const cards = mine?.hand ?? [];
    if (hovered !== null) hover.supervise(hovered.id, cards);
  });

  // The opening hand is the whole screen's business for this one moment, so
  // the cards are sized to be read, not to match the board: one row when each
  // card can be at least MIN_ONE_ROW wide, otherwise two rows (4 + 3), and
  // never taller than the window leaves room for.
  const GAP = 8;
  const PAD = 12;
  const MIN_ONE_ROW = 200;
  const MAX_W = 240;
  const RATIO = 1.4;
  let handW = $state(0);
  // The layout viewport's height (clientHeight, not innerHeight, which device
  // emulation and mobile zoom can report differently).
  const viewportH = (): number => (typeof document === 'undefined' ? 800 : document.documentElement.clientHeight);
  let winH = $state(viewportH());
  function layout(n: number): { cols: number; w: number } {
    const count = Math.max(1, n);
    if (handW <= 0) return { cols: count, w: 104 };
    const width = (cols: number): number => (handW - 2 * PAD - (cols - 1) * GAP) / cols;
    // Room left for the card rows: the window less the top bar, panel title,
    // hint, buttons, and paddings (~240px total on desktop/laptop).
    const byH = (rows: number): number => ((winH - 240) / rows - GAP) / RATIO;
    const fit = (cols: number): number => Math.min(MAX_W, width(cols), byH(Math.ceil(count / cols)));
    // One row when the cards are readable that way; otherwise the column
    // count that makes the cards biggest (4 + 3 on a laptop, 2 a row on a phone).
    let cols = count;
    if (fit(count) < MIN_ONE_ROW) {
      for (let c = count - 1; c >= 1; c--) if (fit(c) > fit(cols)) cols = c;
    }
    return { cols, w: Math.floor(Math.max(60, fit(cols))) };
  }
  const keepN = $derived((mine?.hand ?? []).length);
  const keepLayout = $derived(layout(keepN));
  const bottomLayout = $derived(layout(mull?.phase === 'bottom' ? mull.cards.length : 0));

  // The engine labels these "keep" and "mulligan"; a button says what
  // pressing it does, with the server's label as the fallback.
  const CHOICE_LABEL: Record<string, string> = { keep: 'Keep This Hand', mulligan: 'Mulligan' };
  // What keeping costs after a mulligan: the engine's words say it where they
  // can, else at a table of two it is a card for each mulligan taken.
  const keepCost = $derived(Number(/put (\d+) cards? on the bottom/.exec(decision.prompt)?.[1] ?? (view.players.length === 2 ? taken : 0)));
  function choiceLabel(o: Option): string {
    if (o.kind === 'keep' && keepCost > 0) return `Keep and Bottom ${keepCost} ${keepCost === 1 ? 'Card' : 'Cards'}`;
    return CHOICE_LABEL[o.kind] ?? o.label;
  }
  function cardFor(o: Option): CardView | undefined {
    return o.obj === undefined ? undefined : handById.get(o.obj);
  }

  // The digit badges are the pick-N hotkeys. Their usual listener lives in
  // HotButtonStrip, which the mulligan round does not mount (controlsLive is
  // false until turn 1), so the round wires pick-N and confirm itself --
  // standing down whenever a strip IS mounted, so a key never acts twice.
  onMount(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (keymapStore.capturing || document.querySelector('[data-hot-strip]') !== null) return;
      const action = hotkeyAction(e, modalPickerOpen, keymapStore.current);
      if (action === null) return;
      if (e.repeat) return;
      if (action.startsWith('pick-')) {
        if (!logic.pickHotkey(Number(action.slice(5)))) return;
      } else if (action === 'confirm' && mull?.phase === 'bottom') {
        if (!logic.canSubmit || logic.busy) return;
        logic.submit();
      } else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  });
</script>

<svelte:window onresize={() => (winH = viewportH())} />

{#if mull !== null && mull.phase === 'keep'}
  <p class="hint mull-ctx" data-mulligan-context>
    Opening Hand{#if playDrawLabel}<span class="count">{playDrawLabel}</span>{/if}
  </p>
  <div class="hand" bind:clientWidth={handW} data-opening-hand data-card-count={keepN} style={`--cols:${keepLayout.cols};--card-w:${keepLayout.w}px`} aria-label="Your opening hand">
    <div class="cards" style:width={`${keepLayout.cols * keepLayout.w + (keepLayout.cols - 1) * GAP}px`}>
      {#each mine?.hand ?? [] as c (c.id)}
        <div
          class="keep-card"
          role="button"
          tabindex="0"
          aria-label={c.name}
          onpointerenter={(e) => armCard(c, e.currentTarget)}
          onpointerleave={() => hover.close()}
          onfocus={(e) => openCard(c, e.currentTarget)}
          onblur={() => hover.close()}
          onkeydown={(e) => hover.keydown(e)}
        >
          <CardImage card={c} />
          {#if hover.show && hovered?.id === c.id && anchor}
            <CardDetail card={c} {anchor} />
          {/if}
        </div>
      {/each}
    </div>
  </div>
  <div class="choices" data-options>
    {#each mull.choices as opt (opt.index)}
      {@const advised = botPick.option(decision.seq, opt.index)}
      <button class="choice" class:keep={opt.kind === 'keep'} class:advised={advised !== null} type="button" data-option={opt.index} data-bot-pick={advised !== null || undefined} use:pointerRelease onclick={() => logic.click(opt.index)} disabled={logic.busy}>
        <Digit n={digits.get(opt.index)} />{choiceLabel(opt)}
      </button>
      {#if advised}<BotPickTag pick={advised} />{/if}
    {/each}
  </div>
{:else if mull !== null && mull.phase === 'bottom'}
  <p class="hint" data-bottom-hint>
    Put {bottomCount} {bottomCount === 1 ? 'card' : 'cards'} on the bottom of your library<span class="count">{logic.picked.length} of {bottomCount} chosen{#if playDrawLabel}{` · ${playDrawLabel}`}{/if}</span>
  </p>
  <div class="hand picking" bind:clientWidth={handW} data-opening-hand data-card-count={mull.cards.length} style={`--cols:${bottomLayout.cols};--card-w:${bottomLayout.w}px`} data-options aria-label="Choose cards to put on the bottom">
    <div class="cards" style:width={`${bottomLayout.cols * bottomLayout.w + (bottomLayout.cols - 1) * GAP}px`}>
    {#each mull.cards as opt (opt.index)}
      {@const card = cardFor(opt)}
      {@const at = logic.picked.indexOf(opt.index)}
      <button
        class="pick"
        class:picked={at >= 0}
        type="button"
        data-option={opt.index}
        aria-pressed={at >= 0}
        aria-label={card ? card.name : opt.label}
        use:pointerRelease
        onpointerenter={(e) => card && armCard(card, e.currentTarget)}
        onpointerleave={() => hover.close()}
        onfocus={(e) => card && openCard(card, e.currentTarget)}
        onblur={() => hover.close()}
        onkeydown={(e) => hover.keydown(e)}
        onclick={() => logic.toggle(opt.index)}
        disabled={logic.busy}
      >
        {#if card}<CardImage {card} full />{:else}<span class="fallback">{opt.label}</span>{/if}
        <span class="key"><Digit n={digits.get(opt.index)} on={at >= 0} /></span>
        {#if at >= 0}<span class="order">Bottom{bottomCount > 1 ? ` ${at + 1}` : ''}</span>{/if}
        {#if card && hover.show && hovered?.id === card.id && anchor}
          <CardDetail {card} {anchor} />
        {/if}
      </button>
    {/each}
    </div>
  </div>
  <div class="choices">
    <button class="choice keep" type="button" data-submit use:pointerRelease onclick={() => logic.submit()} disabled={!logic.canSubmit || logic.busy}>
      Bottom {bottomCount} {bottomCount === 1 ? 'Card' : 'Cards'}
    </button>
  </div>
{/if}

<style>
  /* The opening hand is sized in the script (one row, or 4 + 3 when one row
     would make the cards too small to read). The row box is exactly --cols
     cards wide, so wrapping centres the short second row under the first. */
  .hand {
    display: flex;
    justify-content: center;
    padding: 12px;
    width: 100%;
    overflow: hidden;
    min-height: 0;
    container-type: inline-size;
  }
  /* Cards you choose between are whole, so some are taller than others. */
  .hand.picking { overflow-y: auto; }
  .cards {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    align-items: flex-start;
    gap: 8px;
    flex: none;
  }
  .cards > :global(.tile-wrap),
  .cards > .keep-card,
  .cards > .pick {
    flex: none;
    overflow: visible;
  }
  .keep-card {
    position: relative;
    line-height: 0;
    border-radius: var(--radius-card);
  }
  /* Vector cards always show crisp mana symbols even on narrow viewports. */
  .pick {
    position: relative;
    display: block;
    padding: 0;
    background: transparent;
    border: 0;
    border-radius: var(--radius-card);
    cursor: pointer;
    line-height: 0;
    flex: none;
  }
  .pick.picked {
    opacity: 0.55;
    box-shadow: 0 0 0 2px var(--primary);
  }
  .pick :global(.card-image:not(.card-image--parts) .vec__rules:not(.vec__rules--basic)),
  .pick :global(.part:last-child) { padding-bottom: 24px; }
  /* A phone shows no number, so no line is kept for it. */
  :global(html:is([data-form='phone'], [data-form='short'])) .pick :global(.card-image:not(.card-image--parts) .vec__rules:not(.vec__rules--basic)) { padding-bottom: 4px; }
  :global(html:is([data-form='phone'], [data-form='short'])) .pick :global(.part:last-child) { padding-bottom: 0; }
  .pick .key { position: absolute; bottom: 0.3em; left: 0.3em; line-height: 1; }
  .order {
    position: absolute;
    top: -0.65rem;
    left: 50%;
    transform: translateX(-50%);
    white-space: nowrap;
    font: 700 0.6875rem/1.3 var(--font-ui);
    color: var(--felt-sunk);
    background: var(--primary);
    border-radius: 999px;
    padding: 0.1em 0.55em;
    box-shadow: 0 1px 4px rgb(0 0 0 / 0.5);
  }
  .fallback {
    display: inline-block;
    padding: var(--sp-2);
    font-size: var(--t-12);
    line-height: 1.35;
    color: var(--ink-inst);
  }
  .hint {
    margin: 0;
    padding: var(--sp-3) var(--sp-3) 0;
    width: 100%;
    text-align: center;
    font: 600 var(--t-20)/1.25 var(--font-ui);
    color: var(--ink);
  }
  .hint .count { display: block; margin-top: 2px; color: var(--ink-dim); font-size: var(--t-14); font-weight: 400; }
  .choices {
    display: flex;
    justify-content: center;
    gap: var(--sp-2);
    padding: var(--sp-3);
    width: 100%;
  }
  .choice {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    background: transparent;
    color: var(--ink-inst);
    border: 1px solid var(--ink-faint);
    border-radius: var(--radius-control);
    min-height: 44px;
    padding: var(--sp-2) var(--sp-6);
    font: 600 var(--t-14) var(--font-ui);
    cursor: pointer;
  }
  .choice.keep {
    background: var(--primary);
    border-color: var(--primary);
    color: var(--felt-sunk);
  }
  .choice:hover:not(:disabled) { border-color: var(--ink-dim); }
  .choice.keep:hover:not(:disabled) { border-color: var(--primary); }
  .choice:disabled { opacity: 0.5; cursor: default; }
  /* The paired bot's pick: dashed, so it never reads as the player's own pick. */
  .choice.advised { outline: 1px dashed var(--primary); outline-offset: 2px; }
</style>
