<script lang="ts">
  import { untrack } from 'svelte';
  import type { CardView } from '../protocol';
  import { images, type ImageFacts } from '../lib/images';
  import { imageFacts } from '../lib/imagefacts';
  import { otherFaces, type OracleCard } from '../lib/oracle';
  import { printedCard } from '../lib/printed';
  import ManaSymbols from './ManaSymbols.svelte';
  import CardPart from './CardPart.svelte';
  import OracleText from './OracleText.svelte';
  import KeywordIcons from './KeywordIcons.svelte';
  import { cardFrame, normaliseManaCost } from '../lib/cardframe';
  import { rarityOf } from '../lib/rarity';
  import RarityMark from './RarityMark.svelte';

  /**
   * Renders a card in our own frame round its artwork when the lookup resolves
   * (never a picture of the printed card), else the card
   * typeset as a blank: name and cost on the title line, the type line under
   * it, power/toughness in the corner a printed card puts it. This component
   * has no rules knowledge: it only displays fields already on `card` and asks
   * `images` to resolve `card.printing.name`.
   *
   * The blank is the NORMAL state, not a failure state. cmd/gorged ships no
   * catalog and a machine with no route to Scryfall resolves nothing, so the
   * blank is what most players will actually look at most of the time. It is
   * therefore drawn as a card — warm felt ground, a title rule, the corner
   * where the numbers live — and not as an error placeholder. The one thing
   * that does say something went wrong is the backed-off marker, and it is
   * the quietest mark on the face: twenty copies of the word "offline" across
   * a board is noise, and the fact is the same fact twenty times.
   *
   * `fallback="none"` suppresses the blank entirely, for a caller that is
   * already typesetting the card itself and would only duplicate it (the
   * hover inspector). `pt={false}` suppresses just the blank's corner
   * numbers, for a caller that overlays the CURRENT ones in the same corner
   * (the board tile) — printing both put two different 5/5s on one card.
   *
   * `full` is for a card you read to choose it (scry, search, discard, a
   * pile): the whole printed text, reminders included, at a size that can be
   * read. The card grows taller for a long text, and keeps its frame without art.
   * Its numbers stand large in the picture's corner, as on the board, above
   * the words, so that they show however far a box of tall cards is scrolled.
   *
   * A card with more printed on it than the face it shows (its back, its
   * adventure or omen, its other half or room) carries the rest too: whole
   * under its own words when `full`, else a line under its name, where a
   * tucked hand still shows it.
   *
   * Width comes from --card-w / --card-w-large so a caller can scale a row of
   * tiles without this component needing to know about board layout.
   */
  let { card, size = 'tile', fallback = 'text', pt = true, artOnly = false, full = false, words = '', onresolved }: {
    card: CardView;
    size?: 'tile' | 'large';
    fallback?: 'text' | 'none';
    pt?: boolean;
    /** The artwork without the card round it (battlefield tiles). */
    artOnly?: boolean;
    /** Every word of the printed text, legible; the card grows to hold it. */
    full?: boolean;
    /** The engine's own words, for a card the catalog has none for (yet). */
    words?: string;
    /** Lets a detail surface choose its layout only after real art resolves. */
    onresolved?: (resolved: boolean) => void;
  } = $props();

  // Every new view brings new card objects for the same cards. What picture a
  // card wants is therefore compared by value: a fresh object with the same
  // name and token facts must not start the lookup again, which would blank
  // the art and replay a tapped card's turn at every step of the game.
  const artName = $derived(card.printing.name);
  const factsKey = $derived(JSON.stringify(imageFacts(card) ?? null));

  // Art already known is worn from the first paint.
  let art = $state<string | null>(untrack(() => images.artUrl(card.printing.name, imageFacts(card))));
  let orc = $state<OracleCard | null>(null);
  let offline = $state(false);

  // Only a lookup that came back empty is asked again with the next view, so
  // art missed during an outage still arrives.
  let missed = false;
  let again = $state(0);
  $effect(() => {
    void card;
    if (missed) {
      missed = false;
      untrack(() => again++);
    }
  });

  $effect(() => {
    void again;
    const name = artName;
    const tokenFacts: ImageFacts | undefined = JSON.parse(factsKey) ?? undefined;
    let cancelled = false;
    const known = images.artUrl(name, tokenFacts);
    art = known;
    onresolved?.(known !== null);
    images
      .url(
        name,
        // A token's display name is not a card name (its art resolves by
        // search over the stripped base name, lib/images.ts): send the wire
        // facts the server's deterministic pick reads.
        tokenFacts,
      )
      .then((u) => {
      if (!cancelled) {
        art = u;
        missed = u === null;
        onresolved?.(u !== null);
      }
    });
    offline = images.offline();
    const poll = setInterval(() => (offline = images.offline()), 1000);
    return () => {
      cancelled = true;
      clearInterval(poll);
    };
  });

  // Fetch crisp printed rules text (sans flavor text) for non-battlefield
  // vector cards so Hand, Stack, Mulligan, and CardDetail stay sharp at any DPI.
  // Compared by value, as the picture is above; a token's words come with it.
  const rulesKey = $derived(JSON.stringify([card.name, card.is_token ?? false, card.rules_text ?? '', card.printed_pt ?? '']));
  $effect(() => {
    void rulesKey;
    let cancelled = false;
    orc = null;
    if (!artOnly) {
      Promise.resolve(untrack(() => printedCard(card))).then((res) => { if (!cancelled) orc = res; });
    }
    return () => { cancelled = true; };
  });

  // A card named only by a question (cardFromPick) has no types of its own: the catalog's are its.
  const isCreature = $derived((card.types || orc?.type_line || '').includes('Creature'));
  const isPlaneswalker = $derived((card.types || orc?.type_line || '').includes('Planeswalker'));
  const isBattle = $derived((card.types || orc?.type_line || '').includes('Battle'));
  const rarity = $derived(rarityOf(card));
  const parts = $derived(otherFaces(orc, card.name));
  const costText = $derived(card.mana_cost || orc?.mana_cost || '');
  // ManaSymbols parses space-separated Forge notation ("1 U B"); Scryfall
  // oracle JSON uses braces ("{1}{U}{B}"). Normalise so pips always render.
  const pipCost = $derived(normaliseManaCost(costText));
  const typeText = $derived(orc?.type_line || card.types);
  const rulesText = $derived(orc ? (orc.oracle_text ?? '') : words);
  // A small face leaves out the reminder text in brackets, for larger words; `full` keeps it.
  const rulesLines = $derived(
    rulesText
      .split('\n')
      .map((l) => (full ? l : l.replace(/\s*\([^)]*\)/g, '')).replace(/\s{2,}/g, ' ').trim())
      .filter((l) => l.length > 0),
  );
  const displayLen = $derived(rulesLines.join('\n').length);
  const rulesSizeClass = $derived(
    rulesLines.length <= 1 && displayLen <= 45
      ? 'text-xl'
      : displayLen <= 125 && rulesLines.length <= 3
        ? 'text-lg'
        : displayLen <= 175 && rulesLines.length <= 3
          ? 'text-sm'
          : 'text-xs',
  );
  const showVector = $derived(!artOnly && (art !== null || (full && fallback === 'text')));
  const ptText = $derived(
    card.power !== undefined && card.power !== null
      ? `${card.power}/${card.toughness}`
      : orc?.power !== undefined
        ? `${orc.power}/${orc.toughness}`
        : null,
  );
  // What stands in the corner: the live number, else the printed one. The wire
  // says 0/0 for anything that is no creature, so a Vehicle's comes from the catalog
  // (not that of a creature that has stopped being one, as a bestowed Aura).
  const cornerText = $derived.by(() => {
    if (isCreature) return pt ? ptText : null;
    if (isPlaneswalker || isBattle) {
      const live = card.counters?.[isBattle ? 'DEFENSE' : 'LOYALTY'];
      return live !== undefined ? String(live) : (isBattle ? orc?.defense : orc?.loyalty) || null;
    }
    return pt && orc?.power !== undefined && !orc.type_line?.includes('Creature') ? `${orc.power}/${orc.toughness}` : null;
  });
  const LAND_COLOR: Record<string, string> = {
    Plains: 'W',
    Island: 'U',
    Swamp: 'B',
    Mountain: 'R',
    Forest: 'G',
  };
  const isDevoid = $derived(
    rulesLines.some((l) => /^devoid\b/i.test(l)) ||
      (card.keywords ?? []).some((k) => /^devoid\b/i.test(k)),
  );
  // Full-card colour identity (border, header, type bar, AND body background)
  // so every card colour — including multicolour splits & Devoid — reads at a glance.
  const frame = $derived(cardFrame(costText || (orc?.colors ?? []).join(' '), typeText, card.name, isDevoid));
  const frameStyle = $derived(frame.vectorStyle);
  const isMulti = $derived(frame.isMulti);
  const basicPip = $derived.by(() => {
    if (!typeText.includes('Basic') || !typeText.includes('Land')) return null;
    for (const [land, col] of Object.entries(LAND_COLOR)) {
      if (typeText.includes(land) || card.name.includes(land)) return col;
    }
    return null;
  });
  const kwList = $derived(card.keywords ?? []);
  const hasFoot = $derived(
    kwList.length > 0 || (!full && cornerText !== null),
  );

  // Dynamically size vector rules text to the largest font that fits the
  // actual rendered .vec__rules box without clipping (binary search over
  // scrollHeight <= clientHeight), re-fitting whenever the card resizes or
  // oracle text arrives.
  let rulesEl = $state<HTMLElement | null>(null);
  function fitRulesText(el: HTMLElement): void {
    const h = el.clientHeight;
    const w = el.clientWidth;
    if (h <= 0 || w <= 0) return;
    const maxPx =
      rulesLines.length === 1 && displayLen <= 30
        ? Math.min(16, w * 0.095)
        : displayLen <= 80
          ? Math.min(13.5, w * 0.076)
          : Math.min(12.2, w * 0.07);
    const minPx = Math.max(5.4, w * 0.032);
    // Measure with flex-start so overflow always increases scrollHeight.
    el.style.justifyContent = 'flex-start';
    let lo = minPx;
    let hi = Math.max(minPx, maxPx);
    let best = minPx;
    for (let step = 0; step < 8; step++) {
      const mid = (lo + hi) / 2;
      el.style.fontSize = `${mid.toFixed(2)}px`;
      if (el.scrollHeight <= h + 0.5 && el.scrollWidth <= w + 0.5) {
        best = mid;
        lo = mid;
      } else {
        hi = mid;
      }
    }
    // Slight safety floor so descenders never clip on subpixel rounding.
    const finalPx = Math.max(minPx, Math.floor(best * 10) / 10);
    el.style.fontSize = `${finalPx}px`;
    el.style.justifyContent = el.scrollHeight <= h * 0.88 ? 'center' : 'flex-start';
  }

  $effect(() => {
    const el = rulesEl;
    // Track reactive inputs so text arrival or card changes trigger a re-fit.
    const lines = rulesLines;
    const isBasic = basicPip !== null;
    if (!el || !showVector || full || isBasic || lines.length === 0) {
      if (el) {
        el.style.fontSize = '';
        el.style.justifyContent = '';
      }
      return;
    }
    let raf = requestAnimationFrame(() => fitRulesText(el));
    const ro = typeof ResizeObserver !== 'undefined'
      ? new ResizeObserver(() => {
          cancelAnimationFrame(raf);
          raf = requestAnimationFrame(() => fitRulesText(el));
        })
      : null;
    ro?.observe(el);
    return () => {
      cancelAnimationFrame(raf);
      ro?.disconnect();
    };
  });
</script>

{#snippet corner()}
  {#if cornerText !== null}
    {#if isCreature || !(isPlaneswalker || isBattle)}
      <span class="vec__pt data">{cornerText}</span>
    {:else}
      <span class="vec__loyalty data" title={isBattle ? 'Defense' : 'Loyalty'}>{cornerText}</span>
    {/if}
  {/if}
{/snippet}

{#if showVector}
  <div class="card-image card-image--{size} card-image--vector" class:card-image--full={full} class:card-image--parts={parts.length > 0} class:multi={isMulti} style={frameStyle}>
    <div class="vec">
      <div class="vec__head">
        <span class="vec__name">{card.name}</span>
        {#if pipCost}<span class="vec__cost"><ManaSymbols cost={pipCost} size="inline" /></span>{/if}
      </div>
      {#if !full}{#each parts as part (part.name)}<CardPart {part} />{/each}{/if}
      <div class="vec__art">
        {#if art !== null}<img src={art} alt={card.name} loading="lazy" draggable="false" />{/if}
        {#if full}{@render corner()}{/if}
      </div>
      <div class="vec__type">
        <span class="vec__types">{typeText}</span>
        {#if rarity}<RarityMark {rarity} />{/if}
      </div>
      <div class="vec__body" class:vec__body--basic={basicPip !== null}>
        <div class="vec__rules {full ? '' : rulesSizeClass}" class:vec__rules--basic={basicPip !== null} bind:this={rulesEl}>
          {#if basicPip !== null}
            <span class="vec__basic-pip"><ManaSymbols cost={basicPip} /></span>
          {:else}
            {#each rulesLines as line, i (i)}
              <p class="vec__line"><OracleText text={line} /></p>
            {/each}
          {/if}
        </div>
        {#if hasFoot}
          <div class="vec__foot">
            <div class="vec__kws">
              {#if kwList.length}
                <KeywordIcons keywords={kwList} cap={3} size={13} />
              {/if}
            </div>
            {@render corner()}
          </div>
        {/if}
      </div>
      {#if full}{#each parts as part (part.name)}<CardPart {part} full />{/each}{/if}
    </div>
  </div>
{:else if artOnly && art !== null}
  <div class="card-image card-image--{size} card-image--crop">
    <img src={art} alt={card.name} loading="lazy" draggable="false" />
  </div>
{:else if fallback === 'text'}
  <div class="card-image card-image--{size}" class:card-image--crop={artOnly}>
    <div class="blank">
      <div class="blank__title">
        <span class="blank__name">{card.name}</span>
        {#if pipCost}<ManaSymbols cost={pipCost} size="inline" />{/if}
      </div>
      <div class="blank__well" aria-hidden="true">
        {#if offline}<span class="blank__offline" title="Card art unavailable: the image source is backed off."></span>{/if}
      </div>
      {#if !artOnly}
        <div class="blank__types">
          <span class="blank__typetext">{card.types}</span>
          {#if rarity}<RarityMark {rarity} />{/if}
        </div>
        <div class="blank__foot">
          {#if isCreature && pt && ptText}<span class="blank__pt data">{ptText}</span>{/if}
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .card-image {
    display: inline-flex;
    flex: none;
    aspect-ratio: 63 / 88;
    border-radius: var(--card-radius, var(--radius-card));
    overflow: hidden;
  }
  .card-image--tile {
    width: var(--card-w, 90px);
    --face-t: var(--t-10);
  }
  /* Battlefield native art_crop keeps Scryfall's natural landscape ratio
     instead of clipping the sides into a tall portrait rectangle. */
  .card-image--crop {
    aspect-ratio: 626 / 457;
  }
  .card-image--large {
    width: var(--card-w-large, 220px);
    --face-t: var(--t-12);
  }
  .card-image img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
    user-select: none;
    -webkit-user-drag: none;
  }

  /* Crisp vector card frame (MTG Arena style): rich colour / multicolour
     split border, name top-left, mana pips top-right, native art_crop,
     rules text (no flavor text), keyword icons bottom-left, P/T or Loyalty
     bottom-right. */
  .card-image--vector {
    container-type: inline-size;
    padding: 2.5px;
    box-sizing: border-box;
    background: var(--frame-bg, #6e727c);
  }
  .card-image--vector.multi {
    box-shadow: inset 0 0 0 1px var(--frame-gold, #cfa756);
  }

  .vec {
    position: relative;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    padding: 2px;
    gap: 2px;
    box-sizing: border-box;
    border-radius: calc(var(--card-radius, var(--radius-card)) - 2px);
    background: var(--body-bg, #1c1e24);
    color: #f4f1ea;
    font-family: var(--font-ui);
    text-align: left;
    line-height: 1.25;
  }
  .vec__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    padding: 2px 5px;
    border-radius: var(--radius);
    background: var(--head-bg, #282c36);
    border: 1px solid color-mix(in srgb, var(--frame-gold, #888) 70%, transparent);
    flex: none;
  }
  /* A small card, often under its neighbour in a fan: the name gets the whole
     line and the cost moves to the picture's left corner, which stays in view. */
  @container (max-width: 124px) {
    .vec__cost {
      position: absolute;
      z-index: 1;
      top: 22px;
      left: 5px;
      padding: 1px 3px;
      border-radius: 999px;
      background: rgb(0 0 0 / 0.62);
    }
    .card-image--parts .vec__cost { top: 40px; }
    /* Whole cards may have a name on two lines: the cost takes its own line. */
    .card-image--full .vec__head { flex-wrap: wrap; }
    .card-image--full .vec__name { width: 100%; }
    .card-image--full .vec__cost { position: static; padding: 0; background: none; }
  }
  .vec__name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 700;
    font-size: clamp(8.5px, 5.4cqw, 12.5px);
    color: #faf7f0;
    text-shadow: 0 1px 2px rgb(0 0 0 / 0.7);
  }
  .vec__cost {
    flex: none;
    display: inline-flex;
    align-items: center;
    margin-left: auto;
    font-size: clamp(8.5px, 5.8cqw, 12.5px);
  }
  .vec__art {
    flex: none;
    width: 100%;
    height: auto;
    aspect-ratio: 626 / 457;
    min-height: 0;
    overflow: hidden;
    border-radius: var(--radius);
    border: 1px solid color-mix(in srgb, var(--frame-a, #555963) 70%, transparent);
    background: #0f1014;
  }
  .vec__art img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .vec__type {
    flex: none;
    padding: 1px 5px;
    font-size: clamp(8px, 5.2cqw, 11.5px);
    font-weight: 600;
    color: #e4dfd4;
    display: flex;
    align-items: center;
    gap: 3px;
    background: linear-gradient(
      90deg,
      color-mix(in srgb, var(--frame-a, #555963) 34%, #1a1d24) 0%,
      color-mix(in srgb, var(--frame-b, #555963) 34%, #1a1d24) 100%
    );
    border-radius: var(--radius);
  }
  .vec__types,
  .blank__typetext {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* Too small to spare the type line any room. */
  @container (max-width: 79px) {
    .vec__type :global(.rarity) { display: none; }
  }
  .vec__body {
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    background: color-mix(in srgb, var(--body-bg, #1c1e24) 75%, #0c0d11);
    border: 1px solid color-mix(in srgb, var(--frame-a, #555963) 45%, transparent);
    border-radius: var(--radius);
  }
  .vec__body--basic {
    justify-content: center;
  }
  /* Rules region stops strictly above the in-flow footer so long rules text
     can never paint behind keyword icons or P/T / Loyalty badges. */
  .vec__rules {
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 2px 5px;
    font-size: clamp(7.2px, 4.2cqw, 9.6px);
    line-height: 1.18;
    color: #f2eee6;
    --pip-inline-size: 1.3em;
    --pip-inline-svg: 0.94em;
    --pip-inline-font: 0.85em;
  }
  /* Read to be chosen: words at a legible size, and a card as tall as they need. */
  .card-image--full {
    aspect-ratio: auto;
    min-height: calc(var(--card-w, 90px) * 88 / 63);
  }
  .card-image--full .vec { height: auto; }
  .card-image--full .vec__art { aspect-ratio: 626 / 265; }
  /* A phone on its side has the least height: the words come before the picture. */
  :global(html[data-form='short']) .card-image--full .vec__art { aspect-ratio: 626 / 190; }
  .card-image--full .vec__art img { object-fit: cover; object-position: 50% 30%; }
  /* As on the board: large, in the picture's corner. */
  .card-image--full .vec__art { position: relative; }
  .card-image--full .vec__art :is(.vec__pt, .vec__loyalty) {
    position: absolute;
    right: 0;
    bottom: 0;
    padding: 2px 7px;
    border: 0;
    border-radius: var(--radius) 0 0 0;
    background: #10171c;
    font-size: clamp(16px, 11cqw, 22px);
    line-height: 1.15;
  }
  .card-image--full .vec__rules:not(.vec__rules--basic) {
    justify-content: flex-start;
    padding: 4px 6px;
    font-size: clamp(10px, 7cqw, 12.5px);
    line-height: 1.25;
  }
  .card-image--full .vec__name,
  .card-image--full .vec__types { white-space: normal; }
  .vec__rules--basic {
    width: 100%;
    align-items: center;
    justify-content: center;
    padding: 0;
    overflow: visible;
  }
  .vec__basic-pip {
    display: inline-flex;
    transform: scale(2.6);
  }
  .vec__rules.text-lg {
    font-size: clamp(8.2px, 4.85cqw, 10.8px);
    line-height: 1.2;
  }
  .vec__rules.text-xl {
    font-size: clamp(10.5px, 7.6cqw, 15px);
    line-height: 1.32;
    --pip-inline-size: 1.15em;
    --pip-inline-svg: 0.84em;
  }
  .vec__rules.text-sm {
    justify-content: flex-start;
    font-size: clamp(6.6px, 3.7cqw, 8.6px);
    line-height: 1.15;
    padding: 2px 4px 1px;
  }
  .vec__rules.text-xs {
    justify-content: flex-start;
    font-size: clamp(5.7px, 3.3cqw, 7.8px);
    line-height: 1.12;
    padding: 2px 4px 1px;
  }
  .vec__rules :global(.vec__line) {
    margin: 0 0 0.3em;
  }
  .vec__rules.text-sm :global(.vec__line) {
    margin: 0 0 0.2em;
  }
  .vec__rules.text-xs :global(.vec__line) {
    margin: 0 0 0.14em;
  }
  .vec__rules :global(.vec__line:last-child) {
    margin-bottom: 0;
  }
  .vec__foot {
    flex: none;
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 4px;
    padding: 1px 3px 2px;
    pointer-events: none;
  }
  .vec__kws {
    display: inline-flex;
    align-items: center;
  }
  .vec__pt,
  .vec__loyalty {
    margin-left: auto;
    padding: 1px 5px;
    border-radius: var(--radius);
    background: color-mix(in srgb, var(--frame-a, #555963) 45%, #16181f);
    border: 1.5px solid color-mix(in srgb, var(--frame-gold, #ccc) 85%, #fff);
    font-size: clamp(9px, 6.2cqw, 13.5px);
    font-weight: 700;
    line-height: 1.1;
    color: #fffdf8;
    box-shadow: 0 1px 4px rgb(0 0 0 / 0.6);
  }
  .vec__loyalty {
    border-radius: 4px 4px 9px 9px;
  }

  /* A card blank, not a grey box: warm felt ground in the board's own
     register, an inset rule standing in for the printed border, and the three
     things a player needs off a face they cannot see the art of. */
  .blank {
    position: relative;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 0.3em;
    padding: 0.5em;
    box-sizing: border-box;
    /* A card is an object lying ON the felt, so the blank's ground is one step
       above the board it sits on — at --felt-raised it read as a hole cut in
       the quadrant rather than a card placed on it — with a lit edge for the
       card's own rim. */
    background: var(--edge-felt);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ink-faint) 40%, transparent);
    color: var(--ink);
    font-size: var(--face-t, var(--t-10));
    line-height: 1.25;
  }
  .blank__title {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.4em;
    padding-bottom: 0.35em;
    border-bottom: 1px solid color-mix(in srgb, var(--ink-faint) 30%, transparent);
  }
  .blank__name {
    font-weight: 600;
    /* Two lines of name, then clip: a long name must not push the type line
       off a 90px face. */
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow: hidden;
  }
  /* The art window, empty. A card blank has a place where the art goes, and
     drawing that place is what stops the middle of the face reading as a
     rendering failure: the well is recessed, so the eye takes it as part of
     the blank rather than as something that did not load. */
  .blank__well {
    position: relative;
    flex: 1;
    min-height: 0;
    background: var(--felt-sunk);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--felt) 70%, transparent);
    border-radius: 1px;
  }
  /* A printed card puts the type line under the art and the numbers in the
     bottom corner, with the text box between them. The blank keeps that
     skeleton, and the empty strip at the foot is the text box: it is also
     exactly where a board tile lays its own current-state band, so the two
     do not fight over the same pixels. */
  .blank__types {
    min-width: 0;
    padding-top: 0.35em;
    border-top: 1px solid color-mix(in srgb, var(--ink-faint) 30%, transparent);
    color: var(--ink-dim);
    display: flex;
    align-items: center;
    gap: 0.3em;
  }
  .blank__foot {
    display: flex;
    align-items: flex-end;
    justify-content: flex-end;
    min-height: 1.5em;
  }
  .blank__pt {
    flex: none;
    font-size: 1.15em;
    font-weight: 500;
    color: var(--ink);
  }
  /* The whole marker is one dim dot in the corner of the empty well. */
  .blank__offline {
    position: absolute;
    right: 0.35em;
    bottom: 0.35em;
    width: 0.35em;
    height: 0.35em;
    border-radius: 999px;
    background: var(--ink-faint);
  }
</style>
