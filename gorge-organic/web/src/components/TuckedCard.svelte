<script lang="ts">
  import type { CardView } from '../protocol';
  import type { Tucked } from '../lib/tucked';
  import type { TileOptions } from '../lib/cardoptions';
  import { HoverCard, type AnchorRect } from '../lib/carddetail.svelte';
  import { cardFrame } from '../lib/cardframe';
  import { pointerRelease } from '../lib/pointer';
  import CardImage from './CardImage.svelte';
  import CardDetail from './CardDetail.svelte';
  import OptionPicker from './OptionPicker.svelte';
  import ZoneIcon from './ZoneIcon.svelte';

  /**
   * TuckedCard is one card lying under a permanent (lib/tucked): the card
   * itself, a full tile behind its host. An attachment's name strip shows
   * above the host; a card held in exile shows most of itself beside it. The strip carries the object's anchor (arrows, motion), its
   * inspector and its offers.
   *
   * A card held in exile is dashed and grey, because unlike an Aura it is not
   * on the battlefield.
   */
  let { tucked, host, tileOptions = null, castable = false, hover = new HoverCard() }: {
    tucked: Tucked;
    host: CardView;
    tileOptions?: TileOptions | null;
    /** a card held in exile that can be cast from there now */
    castable?: boolean;
    hover?: HoverCard;
  } = $props();

  const card = $derived(tucked.card);
  const exiled = $derived(tucked.how === 'exiled');
  // An Aura or Equipment of the other player's is marked: it is theirs.
  const foreign = $derived(!exiled && card.controller !== host.controller);
  const name = $derived(card.name || 'Face-down card');
  const label = $derived(
    exiled
      ? `${name}, exiled by ${tucked.by?.name ?? host.name}`
      : `${name}, attached to ${host.name}${foreign ? ', controlled by the other player' : ''}`,
  );
  const frame = $derived(cardFrame(card.mana_cost ?? '', card.types, card.name, (card.keywords ?? []).some((k) => /^devoid\b/i.test(k))).tileBorder);

  let strip = $state<HTMLElement | null>(null);
  let anchor = $state<AnchorRect | null>(null);
  $effect(() => {
    hover.superviseRendering(card.id);
  });
  function capture(): void {
    const r = strip?.getBoundingClientRect();
    anchor = r ? { left: r.left, top: r.top, right: r.right } : null;
  }
  // One offer on it is a click on it, as on a tile.
  function onStripClick(e: MouseEvent): void {
    e.stopPropagation();
    if (tileOptions && tileOptions.tone === 'initiative' && tileOptions.list.length === 1) {
      tileOptions.post(tileOptions.list[0].index, false, e.ctrlKey || e.metaKey);
    }
  }
</script>

<div class="tucked" class:exiled class:foreign class:elsewhere={castable} style:--tile-frame={frame} data-tucked={tucked.how} role="presentation" onpointerenter={() => hover.arm(card.id, capture)} onpointerleave={() => hover.close()}>
  <div class="art" aria-hidden="true"><CardImage {card} size="tile" pt={false} artOnly={true} /></div>
  <div
    class="strip"
    data-obj={card.id}
    data-tone={tileOptions?.tone ?? ''}
    bind:this={strip}
    role="button"
    tabindex="0"
    aria-label={label}
    aria-describedby={hover.show ? `card-detail-${card.id}` : undefined}
    use:pointerRelease
    onclick={onStripClick}
    onfocus={() => hover.open(card.id, capture)}
    onblur={() => hover.close()}
    onkeydown={(e) => hover.keydown(e)}
  >
    {#if castable}<span class="zone-mark" role="img" aria-label="Can be played from exile"><ZoneIcon zone="exile" /></span>{/if}
    <span class="name">{name}</span>
  </div>
  {#if tileOptions}<OptionPicker {tileOptions} subject="for {name}" cardName={name} collapseTapActions />{/if}
</div>

{#if hover.show && anchor}
  <CardDetail {card} {anchor} />
{/if}

<style>
  .tucked {
    position: relative;
    box-sizing: border-box;
    width: 100%;
    height: 100%;
    padding: 1px;
    border-radius: calc(var(--radius-card) + 1px);
    background: var(--tile-frame, #7d828c);
    box-shadow: 0 1px 4px rgb(0 0 0 / 0.5);
  }
  .art {
    position: absolute;
    inset: var(--peek, 18px) 1px 1px;
    overflow: hidden;
    border-radius: 0 0 var(--radius-card) var(--radius-card);
    background: var(--felt-sunk);
    line-height: 0;
    pointer-events: none;
  }
  .strip {
    position: relative;
    display: flex;
    align-items: center;
    gap: 3px;
    box-sizing: border-box;
    height: calc(var(--peek, 18px) - 1px);
    padding: 0 4px;
    border-radius: calc(var(--radius-card) - 1px) calc(var(--radius-card) - 1px) 0 0;
    background: color-mix(in srgb, var(--felt-sunk) 92%, #000);
    color: var(--ink);
    font-size: min(var(--t-11), calc(var(--peek, 18px) - 5px));
    line-height: 1;
    cursor: default;
  }
  .name {
    flex: 1;
    min-width: 0;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    line-height: 1.2;
  }
  .foreign .strip {
    border-left: 3px solid var(--ember);
  }
  .exiled {
    background: repeating-linear-gradient(135deg, var(--ink-dim) 0 5px, var(--felt-sunk) 5px 8px);
  }
  .tucked.elsewhere {
    box-shadow: var(--elsewhere-glow);
  }
  .zone-mark {
    display: inline-flex;
    flex: none;
    color: var(--elsewhere);
  }
  .zone-mark :global(svg) {
    width: 0.9rem;
    height: 0.9rem;
  }
  .exiled .strip {
    color: var(--ink-dim);
    font-style: italic;
  }
  .exiled .art {
    filter: grayscale(0.35) brightness(0.85);
  }
  .strip[data-tone='initiative'] {
    box-shadow: 0 0 0 2px var(--initiative);
    cursor: pointer;
  }
  .strip[data-tone='offered'] {
    box-shadow: 0 0 0 2px var(--offered);
    cursor: pointer;
  }
  .strip:focus-visible {
    outline: 2px solid var(--primary);
    outline-offset: 1px;
  }
  /* The offer badge fits the strip instead of a card's corner. */
  .tucked :global(.tile-actions) {
    top: 0;
  }
  .tucked :global(.badge),
  .tucked :global(.action-icon) {
    height: var(--peek, 18px);
    min-width: 1.2rem;
    width: auto;
    font-size: var(--t-11);
  }
</style>
