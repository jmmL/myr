<script lang="ts">
  import { untrack } from 'svelte';
  import type { Decision, View } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { findCardAnywhere } from '../../lib/board';
  import { botPick } from '../../lib/botpick.svelte';
  import { pointerRelease } from '../../lib/pointer';
  import { damageStatus, giveLethal, giveRest, isDamageDivision, isLegal, isLethal, left, marks as marksOf, splitAt, step, suggest, tints as tintsOf, type Shares } from '../../lib/prompts/damage';
  import { promptHover } from '../../lib/prompts/hover.svelte';
  import ArtCrop from './ArtCrop.svelte';
  import PromptFooter, { type FooterButton } from './PromptFooter.svelte';

  /**
   * DamagePrompt is the `damage` renderer: one creature's combat damage
   * divided among several. Each creature is a row with its share, a - / +
   * stepper and a button that gives it exactly lethal damage (or, once it has
   * that, whatever is left). It opens on a sensible split (damage.suggest),
   * the shares are drawn on the creatures' board tiles, and only a legal split
   * can be confirmed: it is posted as the one offered option that deals it, or
   * as its shares when the division is open.
   */
  let { decision, view, logic }: { decision: Decision; view: View; logic: SeatPanelState } = $props();

  const ask = $derived(isDamageDivision(decision) ? decision : null);
  const div = $derived(ask?.damage_division ?? null);
  // The opening split belongs to the decision; a later view of the same one
  // must not undo what the player has set.
  let shares = $state.raw<Shares>([]);
  let shownSeq: number | null = null;
  function open(): void {
    if (ask === null || shownSeq === ask.seq) return;
    shownSeq = ask.seq;
    shares = suggest(ask, view);
  }
  untrack(open);
  $effect.pre(() => {
    void decision.seq;
    untrack(open);
  });

  const at = $derived(div ? splitAt(div, shares) : -1);
  const spare = $derived(div ? left(div, shares) : 0);
  const marks = $derived(div ? marksOf(div, view) : []);
  const tints = $derived(div ? tintsOf(div, view) : []);
  const advised = $derived(botPick.of(decision.seq)?.options[0]);

  function confirm(): void {
    if (div?.open && isLegal(div, shares)) logic.submitDivision(shares);
    else if (at >= 0) logic.click(decision.options[at].index);
  }

  const footer = $derived.by((): FooterButton[] => {
    const out: FooterButton[] = [];
    const bot = decision.options.findIndex((o) => o.index === advised);
    if (div && !div.open && bot >= 0 && bot !== at) out.push({ label: "Bot's split", onclick: () => (shares = div.splits[bot]), disabled: logic.busy, data: { 'data-damage-bot': true } });
    out.push(
      { label: 'Clear', onclick: () => (shares = shares.map(() => 0)), disabled: logic.busy || shares.every((n) => n === 0), data: { 'data-damage-clear': true } },
      { label: 'Deal Damage', onclick: confirm, disabled: !div || !isLegal(div, shares) || logic.busy, primary: true, data: { 'data-submit': true } },
    );
    return out;
  });

  // Each share is drawn on its creature's board tile. Style rules by object id,
  // not attributes set on the tiles, so a tile that mounts or regroups while the
  // prompt is open carries its share too. Identical creatures share one tile
  // (CardStack's data-obj-group, ids joined by commas), which then lists each of their shares;
  // the pile's lead may itself take no damage, so a collapsed pile shows them on whichever card leads it.
  const badges = $derived.by((): string => {
    if (div === null) return '';
    const ids = div.recipients.map((r) => Number(r.obj));
    const text = (i: number): string => `${marks[i] ? `${marks[i]} ` : ''}${shares[i]}${isLethal(div, shares, i) ? '✓' : ''}`;
    const pile = (id: number): string => `:is([data-obj-group^="${id},"], [data-obj-group$=",${id}"], [data-obj-group*=",${id},"])`;
    const rules = ids.map((id, i) => `:is([data-obj="${id}"], ${pile(id)}) { --share-${i}: "${text(i)} "; }`);
    ids.forEach((id, i) => { if (tints[i]) rules.push(`:is([data-obj="${id}"], ${pile(id)}) { --share-tint: ${tints[i]}; }`); });
    const all = ids.map((_, i) => `var(--share-${i}, "")`).join(' ');
    rules.push(`${ids.map((id) => `[data-obj="${id}"]::after, ${pile(id)}[aria-expanded="false"] > [data-obj]::after`).join(', ')} {
      content: ${all}; position: absolute; top: 4px; left: 4px; z-index: 3; padding: 0.1em 0.35em; border-radius: var(--radius);
      background: var(--share-tint, var(--accent)); color: #10131a; font: 700 0.9rem/1.3 var(--font-ui); pointer-events: none; }`);
    return rules.join('\n');
  });
</script>

{#if div}
  <svelte:element this={'style'} data-damage-badges>{badges}</svelte:element>
  <div class="damage" data-damage-prompt>
    <ul class="rows">
      {#each div.recipients as r, i (r.obj)}
        {@const card = findCardAnywhere(view, r.obj)}
        {@const name = `${card?.name ?? `Creature ${i + 1}`}${marks[i] ? ` ${marks[i]}` : ''}`}
        {@const lethal = isLethal(div, shares, i)}
        <li
          class="row"
          class:lethal
          style:--row-tint={tints[i]}
          data-damage-row={r.obj}
          onpointerenter={() => promptHover.set({ from: null, to: { obj: r.obj } })}
          onpointerleave={() => promptHover.clear()}
        >
          <ArtCrop {card} shape="thumb" />
          <span class="who">
            <span class="name" title={name}>{name}</span>
            {#if card}<small class="detail">{card.power}/{card.toughness}{card.damage > 0 ? `, ${card.damage} marked` : ''}</small>{/if}
          </span>
          {#if lethal && spare > 0}
            <button type="button" class="fill" data-damage-rest aria-label={`Add the ${spare} left to ${name}`} disabled={logic.busy} use:pointerRelease onclick={() => (shares = giveRest(div, shares, i))}>Add {spare}</button>
          {:else}
            <button type="button" class="fill" data-damage-kill aria-label={lethal ? `${name} has lethal damage` : `Give ${name} lethal damage, ${r.lethal}`} disabled={logic.busy || lethal || r.lethal > div.total} use:pointerRelease onclick={() => (shares = giveLethal(div, shares, i))}>{lethal ? 'Lethal ✓' : `Lethal ${r.lethal}`}</button>
          {/if}
          <span class="stepper">
            <button type="button" class="step" data-damage-minus aria-label={`Less to ${name}`} disabled={logic.busy || shares[i] <= 0} use:pointerRelease onclick={() => (shares = step(div, shares, i, -1))}>−</button>
            <span class="count" data-damage-count aria-live="polite">{shares[i]}</span>
            <button type="button" class="step" data-damage-plus aria-label={`More to ${name}`} disabled={logic.busy || spare <= 0} use:pointerRelease onclick={() => (shares = step(div, shares, i, 1))}>+</button>
          </span>
        </li>
      {/each}
    </ul>
    <PromptFooter status={damageStatus(div, shares, view)} buttons={footer} />
  </div>
{/if}

<style>
  .damage { display: flex; flex-direction: column; gap: var(--sp-2); width: 100%; container-type: inline-size; }
  /* The near-table dock lets clicks through to the board; the rows must take a scrolling finger. */
  .rows { pointer-events: auto; list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto auto;
    align-items: center;
    gap: 0.5rem;
    padding: 4px 6px 4px 8px;
    border-radius: var(--radius-control);
    background: var(--instrument-raised);
    border: 1px solid var(--edge-inst);
    color: var(--ink);
    font: 500 var(--t-12)/1.25 var(--font-ui);
  }
  .row.lethal { border-color: var(--danger); }
  /* The colour this creature's block has on the board. */
  .row { box-shadow: inset 4px 0 0 var(--row-tint, transparent); }
  .who { min-width: 0; display: flex; flex-direction: column; }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .detail { color: var(--ink-dim); font-size: var(--t-11); white-space: nowrap; }
  .fill {
    min-width: 4.6rem;
    min-height: 2rem;
    padding: 0 0.5rem;
    border-radius: var(--radius-control);
    border: 1px solid var(--edge-inst);
    background: transparent;
    color: var(--ink);
    font: 600 var(--t-11)/1 var(--font-ui);
    white-space: nowrap;
    cursor: pointer;
  }
  .fill:disabled { cursor: default; color: var(--ink-dim); }
  .stepper { display: inline-flex; align-items: center; }
  .step {
    width: 2rem;
    height: 2rem;
    border-radius: 50%;
    border: 1px solid var(--edge-inst);
    background: transparent;
    color: var(--ink);
    font-size: 1.1rem;
    line-height: 1;
    cursor: pointer;
    touch-action: manipulation;
  }
  .step:disabled { opacity: 0.35; cursor: default; }
  .count { min-width: 1.9rem; text-align: center; font: 700 1.05rem/1 var(--font-ui); font-variant-numeric: tabular-nums; }
  /* A finger needs 44px. */
  @media (pointer: coarse) {
    .step { width: 2.75rem; height: 2.75rem; }
    .fill { min-height: 2.75rem; }
  }
  /* A phone on its side: room for more rows. */
  @media (max-height: 30rem) {
    .row { padding-block: 2px; }
    .step { width: 2.4rem; height: 2.4rem; }
    .fill { min-height: 2.4rem; }
  }
  /* Narrow dock: the name takes the first line, the controls the second. */
  @container (max-width: 23rem) {
    .row { grid-template-columns: auto minmax(0, 1fr) auto; row-gap: 2px; }
    .who { grid-column: 2 / -1; flex-direction: row; align-items: baseline; gap: 0.4rem; }
    .fill { grid-column: 1 / 3; justify-self: start; }
  }
</style>
