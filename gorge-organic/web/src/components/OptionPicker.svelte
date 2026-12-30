<script lang="ts">
  import type { Option } from '../protocol';
  import type { TileOptions } from '../lib/cardoptions';
  import { ACTION_GLYPHS, actionAccessibleLabel, laterLabel, wheelFace, postSingleAction, postTileOption, isSelectionOption, singleActionIcon, singleTapOptionOf, tileScenario } from '../lib/cardoptions';
  import { abilityRows, restingAbilities } from '../lib/abilityrows';
  import { oracle } from '../lib/oracle';
  import OracleText from './OracleText.svelte';
  import AbilityCost from './AbilityCost.svelte';
  import { promptWords } from '../lib/prompts/words';
  import {
    placeMenu,
    placeRadial,
    MENU_WIDTH,
    RADIAL_BUTTON,
    type MenuAnchor,
  } from '../lib/menuplacement';

  /**
   * The single card/commander/identity options affordance. One option acts
   * directly, two through six open the compact radial picker, and larger
   * sets retain the existing rectangular list menu. A permanent's abilities
   * are neither: one button, however many there are, opens a list of what each
   * costs and does, also for a single one, so a stray tap never spends the card.
   */
  let {
    tileOptions,
    subject,
    cardName,
    open0 = false,
    collapseTapActions = false,
  }: {
    tileOptions: TileOptions;
    subject: string;
    /** the permanent's name, to list its printed abilities that are not offered now */
    cardName?: string;
    open0?: boolean;
    collapseTapActions?: boolean;
  } = $props();

  // svelte-ignore state_referenced_locally
  let open = $state(open0);
  let anchor = $state<MenuAnchor | null>(null);
  let badgeEl = $state<HTMLButtonElement | null>(null);
  const tapAction = $derived(collapseTapActions ? singleTapOptionOf(tileOptions) : null);
  // later: the card's abilities the engine would offer once mana floats
  // (cardoptions.laterByObj). Shown as disabled rows
  // after the live options; while any exist the card never acts directly, so
  // Mount Doom's lone mana option cannot spend the {T} its damage ability
  // needs on a click meant to find that ability.
  const later = $derived(tileOptions.later ?? []);
  const total = $derived(tileOptions.list.length + later.length);
  const MANA_LABEL = /^(?:Add |Tap .+ \()([WUBRGC])(?:\) for mana)?$/i;
  const manaSymbols = $derived(tileOptions.list.map((option) => option.label.match(MANA_LABEL)?.[1]?.toUpperCase() ?? null));
  const isManaChoice = $derived(later.length === 0 && manaSymbols.length > 0 && manaSymbols.every((symbol) => symbol !== null));
  const abilities = $derived(isManaChoice ? null : abilityRows(tileOptions));
  let printed = $state<string | undefined>(undefined);
  $effect(() => {
    if (!open || !abilities || !cardName) return;
    let live = true;
    void oracle.text(cardName).then((c) => { if (live) printed = c?.oracle_text; });
    return () => { live = false; };
  });
  const listed = $derived(abilities && cardName ? [...abilities, ...restingAbilities(cardName, printed, abilities)] : abilities ?? []);
  const usable = $derived(abilities?.some((r) => r.option !== null) ?? false);
  const direct = $derived(abilities === null && ((tileOptions.list.length === 1 && later.length === 0) || tapAction !== null));
  const radial = $derived(total <= 6);

  function captureAnchor(): void {
    if (!badgeEl) return;
    const r = badgeEl.getBoundingClientRect();
    anchor = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  }

  function toggle(): void {
    open = !open;
    if (open) captureAnchor();
  }

  // A direct card action can produce a second, object-bound decision (for
  // example Underground Sea's source-level activation followed by Add U / Add
  // B). The first picker is destroyed while that intent is in flight, so the
  // parent marks the one immediate continuation that should arrive open.
  // The optional chain is load-bearing: when a decision swap takes a tile's
  // options away, this effect can run once with tileOptions null before the
  // parent's {#if} unmounts the picker, and a throw here aborts the whole
  // Svelte flush -- the board stops re-rendering.
  $effect(() => {
    if (!tileOptions?.autoOpen) return;
    open = true;
    captureAnchor();
  });

  function close(): void {
    open = false;
  }

  /** choose posts one option; Ctrl held (holdPriority) skips pass-after-acting for this one cast/ability.
   *  A selection option (an attacker declaration) is a
   *  pick in a still-pending multi-pick decision, so the picker stays open
   *  for the next pick; an ordinary action posts and closes as before. */
  function choose(option: Option, holdPriority = false): void {
    if (!isSelectionOption(option)) close();
    postTileOption(tileOptions, option, holdPriority);
  }

  function onWindowKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') close();
  }

  /** The picker is portaled to document.body, so a click on one of its own
   *  buttons bubbles to the window handler below. It is an interaction WITH
   *  the picker, never an outside click, so it must not dismiss: an attacker
   *  selection already posts without closing, and closing it here would undo
   *  that (the wheel would flap shut on the same click). Ordinary actions
   *  still close through choose()'s own explicit close. */
  function onWindowClick(event: MouseEvent): void {
    const target = event.target as Element | null;
    if (target !== null && typeof target.closest === 'function' && target.closest('[data-option-picker]') !== null) return;
    close();
  }

  const viewportWidth = () => typeof window === 'undefined' ? 0 : window.innerWidth;
  const viewportHeight = () => typeof window === 'undefined' ? 0 : window.innerHeight;
  const ABILITY_WIDTH = 272;
  const menuWidth = $derived(abilities ? Math.min(ABILITY_WIDTH, (viewportWidth() || 400) - 12) : MENU_WIDTH);
  const menuPlacement = $derived(
    anchor
      ? placeMenu(anchor, viewportWidth(), viewportHeight(), menuWidth, abilities !== null)
      : { x: 8, y: 8, maxHeight: 400, up: false },
  );
  const radialPlacement = $derived(
    anchor
      ? placeRadial(anchor, total, viewportWidth(), viewportHeight())
      : [],
  );

  // The count badge's scenario: the icon+noun every option in the list agrees
  // on, or null for a mixed list (the bare neutral count — the rule never
  // claims a scenario the list does not have).
  const scenario = $derived(later.length > 0 ? null : tileScenario(tileOptions));

  /** Portal follows the existing list menu mechanism: fixed coordinates in
   * the viewport, outside every scroll container that could clip it. */
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }

  /** Immediate help-bubble placement. The bubble sits
   * in the same portaled radial layer as its button — a tooltip child of the
   * button would be clipped by .wheel-button's overflow: hidden — anchored to
   * the button's own radial coordinates: centred above it when there is room,
   * flipped below against the viewport's top edge. The horizontal anchor is
   * clamped half a max bubble width from each edge so a wide label on an
   * edge button never runs off screen (it may sit slightly off-centre then,
   * the cheap price of not measuring text). */
  const TIP_GAP = 8;
  const TIP_ROOM = 80; // room for a wrapped bubble (up to ~4 lines) + gap: point.y below this flips the bubble below the button
  const TIP_HALF = 140; // half of the bubble's 280px max-width
  function tipAnchorX(x: number): number {
    return Math.max(TIP_HALF, Math.min(x + RADIAL_BUTTON / 2, viewportWidth() - TIP_HALF));
  }
</script>

<svelte:window onkeydown={onWindowKeydown} onclick={onWindowClick} />

<div class="tile-actions">
  {#if direct}
    {@const action = tapAction ?? tileOptions.list[0]}
    {@const icon = singleActionIcon(action)}
    <button
      class="action-icon badge--{tileOptions.tone}"
      class:selected={tileOptions.pickedOrder.length > 0}
      type="button"
      data-single-action
      data-action-icon={icon}
      aria-label={actionAccessibleLabel(action)}
      title={actionAccessibleLabel(action)}
      onclick={(event) => {
        event.stopPropagation();
        postSingleAction(tileOptions, true, event.ctrlKey || event.metaKey);
      }}
    >
      <span aria-hidden="true">{ACTION_GLYPHS[icon]}</span>
    </button>
  {:else if abilities}
    <button
      class="ability-mark"
      class:unusable={!usable}
      type="button"
      data-ability-mark
      aria-haspopup="menu"
      aria-expanded={open}
      aria-label={`${abilities.length === 1 ? 'Ability' : `${abilities.length} abilities`} ${subject}${usable ? '' : ', tap for mana first'}`}
      bind:this={badgeEl}
      onclick={(event) => {
        event.stopPropagation();
        toggle();
      }}
    >
      <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 8l4-4 4 4" /></svg>
    </button>
  {:else}
    <button
      class="badge badge--{tileOptions.tone}"
      class:selected={tileOptions.pickedOrder.length > 0}
      type="button"
      aria-haspopup="menu"
      aria-expanded={open}
      aria-label={scenario
        ? `${total} ${scenario.noun} ${subject}`
        : `${total} actions ${subject}`}
      title="Options {subject}"
      data-action-icon={scenario?.icon}
      bind:this={badgeEl}
      onclick={(event) => {
        event.stopPropagation();
        toggle();
      }}
    >
      {#if scenario}
        <span class="badge__icon" aria-hidden="true">{ACTION_GLYPHS[scenario.icon]}</span>
      {/if}
      <!-- Dots, not the number: beside a pile's ×2 a bare 2 reads as two cards. -->
      <span class="badge__n data">⋯</span>
    </button>
  {/if}

  {#if tileOptions.pickedOrder.length > 0}
    <span class="sel data" aria-label="picked {tileOptions.pickedOrder.join(', ')}">{tileOptions.pickedOrder.join(',')}</span>
  {/if}

  {#if open && abilities}
    <div class="ability-pop" data-option-picker use:portal style:left="{menuPlacement.x}px" style:top={menuPlacement.up ? undefined : `${menuPlacement.y}px`} style:bottom={menuPlacement.up && anchor ? `${viewportHeight() - anchor.top + 6}px` : undefined} style:width="{menuWidth}px" style:max-height="{menuPlacement.maxHeight}px" role="menu" tabindex="-1" aria-label="Abilities {subject}">
      {#each listed as r (r.key)}
        <button
          type="button"
          role="menuitem"
          class="ability"
          data-ability-row
          data-wire-index={r.option?.index}
          data-later-ability={r.later?.ability}
          aria-disabled={r.option === null || undefined}
          onclick={(event) => {
            if (r.option) choose(r.option, event.ctrlKey || event.metaKey);
            else event.stopPropagation();
          }}
        >
          <span class="ability__cost"><AbilityCost cost={r.cost} />{#if r.option === null}<span class="ability__why">{r.later ? 'Tap for mana first' : 'Not now'}</span>{/if}</span>
          <span class="ability__text"><OracleText text={r.text} /></span>
        </button>
      {/each}
    </div>
  {:else if open && !direct}
    {#if radial}
      <div class="radial-pop" data-option-picker data-radial-picker role="menu" tabindex="-1" aria-label="Options {subject}" use:portal>
        {#each tileOptions.list as opt, i (opt.index)}
          {@const point = radialPlacement[i] ?? { x: 8, y: 8 }}
          {@const mana = manaSymbols[i]}
          {@const tipAbove = point.y >= TIP_ROOM}
          <div class="wheel-slot">
            <button
              class="wheel-button badge--{tileOptions.tone}"
              class:wheel-button--mana={isManaChoice}
              type="button"
              role="menuitem"
              data-wire-index={opt.index}
              data-mana-option={isManaChoice ? mana : undefined}
              aria-label={promptWords(opt.label)}
              style:left="{point.x}px"
              style:top="{point.y}px"
              style:--pip={isManaChoice && mana ? `var(--mana-${mana.toLowerCase()})` : undefined}
              onclick={(event) => choose(opt, event.ctrlKey || event.metaKey)}
            >
              {#if isManaChoice}<span aria-hidden="true">{mana}</span>{:else}<span>{wheelFace(opt)}</span>{/if}
            </button>
            <!-- Immediate help bubble: the option's own
                 label, revealed the moment the pointer enters or the button
                 takes keyboard focus — no dwell delay, no native title (the
                 ~1s browser tooltip this feedback replaced). Sibling of the
                 button inside the portaled radial layer, so overflow: hidden
                 cannot clip it; pointer-events: none so it never blocks a
                 click on the wheel. -->
            <span
              class="wheel-tip"
              class:wheel-tip--below={!tipAbove}
              role="tooltip"
              style:left="{tipAnchorX(point.x)}px"
              style:top="{tipAbove ? point.y : point.y + RADIAL_BUTTON + TIP_GAP}px"
              style:transform={tipAbove ? 'translate(-50%, calc(-100% - 8px))' : 'translate(-50%, 0)'}
            >{promptWords(opt.label)}</span>
          </div>
        {/each}
        {#each later as a, j (`later-${a.obj}-${a.ability}-${j}`)}
          {@const point = radialPlacement[tileOptions.list.length + j] ?? { x: 8, y: 8 }}
          {@const tipAbove = point.y >= TIP_ROOM}
          <div class="wheel-slot">
            <button
              class="wheel-button wheel-button--later"
              type="button"
              role="menuitem"
              aria-disabled="true"
              data-later-ability={a.ability}
              aria-label={laterLabel(a)}
              style:left="{point.x}px"
              style:top="{point.y}px"
              onclick={(event) => event.stopPropagation()}
            >
              <span>{wheelFace({ kind: a.kind, label: a.label ?? '' })}</span>
            </button>
            <span
              class="wheel-tip"
              class:wheel-tip--below={!tipAbove}
              role="tooltip"
              style:left="{tipAnchorX(point.x)}px"
              style:top="{tipAbove ? point.y : point.y + RADIAL_BUTTON + TIP_GAP}px"
              style:transform={tipAbove ? 'translate(-50%, calc(-100% - 8px))' : 'translate(-50%, 0)'}
            >{laterLabel(a)}</span>
          </div>
        {/each}
      </div>
    {:else}
      <!-- The list and wheel share data-option-picker: both are portaled,
           decision-blocking surfaces, so document hotkeys stay behind either
           shape. data-radial-picker remains the wheel-specific e2e hook. -->
      <div class="menu-pop" data-option-picker use:portal style:left="{menuPlacement.x}px" style:top="{menuPlacement.y}px" style:width="{MENU_WIDTH}px" style:max-height="{menuPlacement.maxHeight}px">
        <ul class="menu" role="menu" aria-label="Options {subject}">
          {#each tileOptions.list as opt (opt.index)}
            <li role="none">
              <button class="menu__item" type="button" role="menuitem" onclick={(event) => choose(opt, event.ctrlKey || event.metaKey)}>
                {promptWords(opt.label)}
              </button>
            </li>
          {/each}
          {#each later as a, j (`later-${a.obj}-${a.ability}-${j}`)}
            <li role="none">
              <button class="menu__item menu__item--later" type="button" role="menuitem" aria-disabled="true" data-later-ability={a.ability} onclick={(event) => event.stopPropagation()}>
                {laterLabel(a)}
              </button>
            </li>
          {/each}
        </ul>
      </div>
    {/if}
  {/if}
</div>

<style>
  .tile-actions {
    position: absolute;
    top: 1px;
    right: 1px;
    z-index: 3;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 2px;
    line-height: 1;
  }
  .badge,
  .action-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 2px;
    /* 1.1rem + 25%: the badge box grew, the font went up
       one token step (t-10 → t-12, the scale's nearest step to +25%). */
    min-width: 1.375rem;
    height: 1.375rem;
    padding: 0 0.25rem;
    border-radius: var(--radius);
    border: var(--edge-w, 1px) solid var(--edge-inst);
    background: var(--instrument);
    color: var(--ink);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    font-weight: 600;
    cursor: pointer;
  }
  /* On a phone the badge covers most of an overlapped blocker, and tapping a
     blocker picks it: let the tap through to the card. */
  :global(html:is([data-form='phone'], [data-form='short'])) .tile-actions:has(> .badge[data-action-icon='block']) { pointer-events: none; }
  /* One plain button however many abilities there are; the list says the rest.
     The accent edge says one can be used now, as it does on a playable hand card. */
  .ability-mark {
    position: relative;
    display: grid;
    place-items: center;
    width: 1.375rem;
    height: 1.375rem;
    padding: 0;
    border: 1.5px solid var(--accent);
    border-radius: var(--radius-card);
    background: var(--felt-sunk);
    color: var(--ink);
    cursor: pointer;
  }
  .ability-mark svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }
  .ability-mark.unusable { border-color: transparent; opacity: 0.75; }
  .ability-mark:hover,
  .ability-mark[aria-expanded='true'] { background: var(--instrument-raised); }
  /* a finger needs more than the mark's own height */
  :global(html:is([data-form='phone'], [data-form='short'])) .ability-mark::after {
    content: '';
    position: absolute;
    inset: -10px -4px -12px -12px;
  }
  .ability-pop {
    position: fixed;
    z-index: 45;
    box-sizing: border-box;
    overflow-y: auto;
    padding: 4px;
    border-radius: var(--radius-panel);
    background: var(--instrument);
    box-shadow: var(--shadow-lift), 0 0 0 1px var(--edge-inst);
  }
  .ability {
    display: grid;
    gap: 3px;
    width: 100%;
    min-height: 44px;
    padding: 8px 10px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink);
    font: 400 var(--t-14) / 1.35 var(--font-ui);
    text-align: left;
    cursor: pointer;
  }
  .ability:hover:not([aria-disabled]),
  .ability:focus-visible { background: var(--instrument-raised); }
  .ability + .ability { margin-top: 2px; }
  .ability__cost { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; font-weight: 600; font-size: var(--t-12); }
  .ability__why { margin-left: auto; white-space: nowrap; color: var(--ink-dim); font-weight: 400; }
  .ability[aria-disabled] { cursor: default; }
  .ability[aria-disabled] .ability__cost,
  .ability[aria-disabled] .ability__text { color: var(--ink-dim); }
  .badge--initiative { background: var(--initiative); border-color: var(--initiative); color: var(--felt-sunk); }
  .badge--offered { background: var(--offered); border-color: var(--offered); color: var(--felt-sunk); }
  .action-icon[data-action-icon='attack'], .badge[data-action-icon='attack'] { background: var(--attacker); border-color: var(--felt-sunk); color: var(--felt-sunk); }
  .badge.selected,
  .action-icon.selected { outline: 2px solid var(--ink); outline-offset: 1px; }
  /* 1.35rem + 25%; the icon font has no single token at +25% of t-14, so the
     token itself is scaled. */
  .action-icon { width: 1.6875rem; padding: 0; font-size: calc(var(--t-14) * 1.25); line-height: 1; }
  .badge__n { font-size: inherit; }
  .badge:hover,
  .badge[aria-expanded='true'],
  .action-icon:hover { border-color: var(--ink-dim); color: var(--ink); }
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

  /* The portal itself has no box: each 42px control is positioned around the
     badge centre by placeRadial, making the empty middle read as a wheel. */
  .radial-pop { position: fixed; inset: 0; z-index: 45; pointer-events: none; }
  /* One slot per option: the button plus its help bubble. The slot is an
     unpositioned, zero-size grouping so the button's own fixed coordinates
     are untouched; :hover and :focus-within on the slot are what reveal the
     bubble (an ancestor of the hovered/focused button is in the hover chain
     even at zero size, so no JS is involved and the reveal is immediate —
     zero dwell). */
  .wheel-slot { pointer-events: none; }
  .wheel-tip {
    position: fixed;
    z-index: 46;
    box-sizing: border-box;
    width: max-content;
    max-width: 280px;
    padding: 4px 8px;
    border: var(--edge-w, 1px) solid var(--edge-inst);
    border-radius: var(--radius);
    background: var(--instrument);
    color: var(--ink-inst);
    box-shadow: var(--shadow-lift);
    font-family: var(--font-ui);
    font-size: var(--t-10);
    font-weight: 600;
    line-height: 1.3;
    text-align: left;
    /* The full ability text, wrapped: this bubble is the only place a
       player reads what a wheel button does, so it is never cut. */
    white-space: normal;
    overflow-wrap: break-word;
    opacity: 0;
    visibility: hidden;
    pointer-events: none;
  }
  .wheel-slot:hover .wheel-tip,
  .wheel-slot:focus-within .wheel-tip {
    opacity: 1;
    visibility: visible;
  }
  .wheel-button {
    position: fixed;
    box-sizing: border-box;
    width: 30px;
    height: 30px;
    padding: 2px;
    border: 2px solid var(--edge-inst);
    border-radius: 999px;
    background: var(--instrument);
    color: var(--ink-inst);
    box-shadow: var(--shadow-lift);
    font-family: var(--font-ui);
    font-size: var(--t-10);
    font-weight: 600;
    line-height: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    cursor: pointer;
    pointer-events: auto;
    transition: transform 80ms ease-out, filter 80ms ease-out, box-shadow 80ms ease-out;
  }
  .wheel-button.badge--initiative { background: var(--instrument); border-color: var(--initiative); color: var(--ink-inst); }
  .wheel-button.badge--offered { background: var(--instrument); border-color: var(--offered); color: var(--ink-inst); }
  .wheel-button:hover,
  .wheel-button:focus-visible {
    transform: scale(1.1);
    filter: brightness(1.12);
    box-shadow: var(--shadow-lift), 0 0 0 2px var(--ink);
    outline: none;
  }
  /* Two classes, matching .wheel-button.badge--*'s specificity and coming
     after it in source order: a colour choice's tint must win over the tone
     tint, or the pip silently falls back to the plain instrument grey (the
     reported "where are my mana symbols" bug — the CSS was there, the more
     specific tone rule was simply painting over it every time). */
  .wheel-button.wheel-button--mana {
    background: var(--pip);
    border-color: color-mix(in srgb, var(--pip) 72%, #000);
    box-shadow: var(--shadow-lift), inset 0 0 0 2px rgb(255 255 255 / 0.16);
    color: #fff;
    font-size: var(--t-12);
    font-weight: 700;
    text-shadow: 0 1px 2px rgb(0 0 0 / 55%);
  }

  .menu-pop {
    position: fixed;
    z-index: 45;
    box-sizing: border-box;
    overflow-y: auto;
    background: var(--instrument);
    border: var(--edge-w, 1px) solid var(--edge-inst);
    border-radius: var(--radius);
    box-shadow: var(--shadow-lift);
    padding: 2px;
  }
  /* A later row (cardoptions.laterByObj): an ability the card has but the
     window cannot pay yet. Dashed and dimmed, never clickable; its bubble
     says to tap other mana first. */
  .wheel-button.wheel-button--later {
    border-style: dashed;
    border-color: var(--ink-dim);
    opacity: 0.6;
    cursor: not-allowed;
  }
  .wheel-button.wheel-button--later:hover,
  .wheel-button.wheel-button--later:focus-visible { transform: none; filter: none; }
  .menu { margin: 0; padding: 0; list-style: none; }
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
  .menu__item--later { color: var(--ink-dim); cursor: not-allowed; font-style: italic; }
  .menu__item:hover,
  .menu__item:focus-visible {
    background: color-mix(in srgb, var(--ink) 7%, var(--instrument));
    border-left-color: var(--ink-dim);
    color: var(--ink);
  }
</style>
