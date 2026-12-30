<script lang="ts">
  import type { OracleFace } from '../lib/oracle';
  import { cardFrame, normaliseManaCost } from '../lib/cardframe';
  import ManaSymbols from './ManaSymbols.svelte';
  import OracleText from './OracleText.svelte';

  /**
   * CardPart is another part of a card, printed under the face that shows: the
   * back, the adventure or omen, the other half. In its own colours; whole
   * when `full`, else one line with its name and cost (a land's kind, for want of a cost).
   */
  let { part, full = false }: { part: OracleFace; full?: boolean } = $props();

  const cost = $derived(normaliseManaCost(part.mana_cost ?? ''));
  const types = $derived(part.type_line ?? '');
  const lines = $derived((part.oracle_text ?? '').split('\n').map((l) => l.trim()).filter((l) => l !== ''));
  // A back without a cost has its colours from the catalog.
  const frame = $derived(cardFrame(cost || (part.colors ?? []).join(' '), types, part.name, lines.some((l) => /^devoid\b/i.test(l))));
  const corner = $derived(
    part.power !== undefined ? `${part.power}/${part.toughness}` : (part.loyalty ?? part.defense ?? null),
  );
</script>

<div class="part" class:part--full={full} data-card-part={part.name} style={frame.vectorStyle}>
  <div class="head">
    <span class="name">{part.name}</span>
    {#if cost}<span class="cost"><ManaSymbols {cost} size="inline" /></span>{:else if !full && types.includes('Land')}<span class="kind">Land</span>{/if}
  </div>
  {#if full}
    <div class="type"><span>{types}</span>{#if corner !== null}<span class="corner data">{corner}</span>{/if}</div>
    {#if lines.length}
      <div class="rules">
        {#each lines as line, i (i)}<p><OracleText text={line} /></p>{/each}
      </div>
    {/if}
  {/if}
</div>

<style>
  .part {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    border-radius: var(--radius);
    background: var(--body-bg);
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    padding: 1px 5px;
    border: 1px solid color-mix(in srgb, var(--frame-gold) 70%, transparent);
    border-radius: var(--radius);
    background: var(--head-bg);
    font-size: clamp(8px, 4.8cqw, 11.5px);
  }
  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 700;
    color: #faf7f0;
    text-shadow: 0 1px 2px rgb(0 0 0 / 0.7);
  }
  .cost { flex: none; display: inline-flex; }
  .kind { flex: none; color: #e4dfd4; font-weight: 600; }
  /* A small card, often under its neighbour in a fan: the name gets the whole line. */
  @container (max-width: 124px) {
    .part:not(.part--full) :is(.cost, .kind) { display: none; }
  }
  .part--full { margin-top: 3px; }
  .part--full .head { padding: 2px 5px; font-size: clamp(8.5px, 5.4cqw, 12.5px); }
  .part--full .name { white-space: normal; }
  .type {
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 1px 5px;
    border-radius: var(--radius);
    background: color-mix(in srgb, var(--frame-a) 34%, #1a1d24);
    font-size: clamp(8px, 5.2cqw, 11.5px);
    font-weight: 600;
    color: #e4dfd4;
  }
  .corner {
    margin-left: auto;
    margin-right: -4px;
    padding: 1px 7px;
    border-radius: var(--radius);
    background: #10171c;
    font-size: clamp(16px, 11cqw, 22px);
    font-weight: 700;
    line-height: 1.15;
    color: #fffdf8;
  }
  .rules {
    padding: 4px 6px;
    border: 1px solid color-mix(in srgb, var(--frame-a) 45%, transparent);
    border-radius: var(--radius);
    background: color-mix(in srgb, #1c1e24 45%, transparent);
    font-size: clamp(10px, 7cqw, 12.5px);
    line-height: 1.25;
    color: #f2eee6;
    --pip-inline-size: 1.3em;
    --pip-inline-svg: 0.94em;
    --pip-inline-font: 0.85em;
  }
  .rules p { margin: 0 0 0.3em; }
  .rules p:last-child { margin-bottom: 0; }
</style>
