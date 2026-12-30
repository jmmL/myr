<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { Decision, Option } from '../../protocol';
  import type { SeatPanelState } from '../../lib/seatpanel.svelte';
  import { digitMap, orderedOptions } from '../../lib/prompts/order';
  import { primaryOf } from '../../lib/prompts/decision';
  import { selectionStatus, submitLabel } from '../../lib/prompts/anatomy';
  import OracleText from '../OracleText.svelte';
  import { promptWords } from '../../lib/prompts/words';
  import { hoverLinkOf, promptHover } from '../../lib/prompts/hover.svelte';
  import { pointerRelease } from '../../lib/pointer';
  import Digit from './Digit.svelte';
  import ManaSymbols from '../ManaSymbols.svelte';
  import { manaOptionPips } from '../../lib/announcepay';
  import { startingPlayerLabel } from '../../lib/prompts/startingplayer';
  import PromptFooter, { type FooterButton } from './PromptFooter.svelte';
  import BotPickTag from './BotPickTag.svelte';
  import { botPick } from '../../lib/botpick.svelte';

  /**
   * ListPrompt is the numbered-rows renderer: modes (multi-select with a
   * count), choose and replacement (single-select), trigger_order (picked
   * order shown), trigger_optional, commander_zone, starting_player and any
   * kind without a renderer of its own. Selection is the seat's ordinary
   * path — a min==max==1 click posts, anything else toggles into `picked`
   * and the footer's commit posts — so the wire intent is exactly what the
   * old generic list sent. Rows are numbered by the decision's rendered
   * order (lib/prompts/order.ts), the same list the pick hotkeys resolve.
   *
   * The combat renderers reuse it with their own row words (`rowText`), a
   * summary above the rows (`children`), their quick answers
   * (`extraButtons`) and their live state (`status`).
   */
  let { decision, logic, rowText = null, extraButtons = [], status = undefined, collapseRowsAbove = 0, rowsLabel = 'pairings', children }: {
    decision: Decision;
    logic: SeatPanelState;
    rowText?: ((o: Option) => string) | null;
    extraButtons?: FooterButton[];
    status?: string | null;
    /** above this many rows the numbered rows fold behind a "Show all" toggle (0 never folds); combat folds them because the board is the primary surface */
    collapseRowsAbove?: number;
    rowsLabel?: string;
    children?: Snippet;
  } = $props();
  let showRows = $state(false);

  const rows = $derived(orderedOptions(decision, { filter: logic.searchFilter, autoPayMana: logic.autoPayMana }) ?? []);
  const digits = $derived(digitMap(rows.map((o) => o.index)));
  const primary = $derived(primaryOf(decision));
  const multi = $derived(decision.max > 1 || decision.repeatable === true);
  // Two short answers ("Yes" and "No") stand side by side as buttons.
  const pair = $derived(rowText === null && !multi && rows.length === 2 && rows.every((o) => o.kind !== 'mana' && promptWords(o.label).length <= 14));
  // A full non-repeatable modal pick dims the rest (the mockup's "Choose
  // two"): picking a third is not an answer. Grouped options (blocks) are
  // exempt — a pick there REPLACES its group member.
  const full = $derived(decision.kind === 'modes' && !decision.repeatable && decision.max > 1 && logic.picked.length >= decision.max);

  const footer = $derived.by((): FooterButton[] => {
    const out: FooterButton[] = [...extraButtons];
    if (primary) out.push({ label: primary.label, onclick: (e) => logic.primaryClick(e.ctrlKey), disabled: logic.busy, primary: !logic.showSubmit, data: { 'data-primary': true } });
    if (logic.showSubmit) {
      out.push({
        label: submitLabel(decision, logic.picked),
        onclick: (e) => logic.submit(e.ctrlKey),
        disabled: !logic.canSubmit || logic.busy,
        primary: true,
        data: { 'data-submit': true },
      });
    }
    return out;
  });
  const liveStatus = $derived(status !== undefined ? status : selectionStatus(decision, logic.picked.length));
</script>

<div class="list-prompt" data-list-prompt>
  {@render children?.()}
  {#if decision.kind === 'trigger_optional'}
    <!-- The remember affordance: default
         OFF; when checked, click()'s post-on-click stores the chosen index
         under the full-prompt key and every identical future prompt is
         answered with it (manageable in GAME OPTIONS). It sits above the
         rows because a min==max==1 ask posts on the click itself. -->
    <label class="remember" data-remember-answer>
      <input type="checkbox" bind:checked={logic.rememberChoice} disabled={logic.busy} />
      <span>Always give this answer</span>
    </label>
  {/if}
  {#if decision.repeatable && logic.picked.length > 0}
    <!-- A repeatable modal ask (CanRepeatModes$, CR 601.2b) is an ordered
         multiset: a row click APPENDS an instance, so removal needs its own
         affordance — one chip per picked instance, each removing exactly
         that instance (unpick). -->
    <div class="picked-chips" data-picked-modes>
      {#each logic.picked as pi, i (i)}
        {@const popt = decision.options.find((o) => o.index === pi)}
        <button class="chip" type="button" data-picked-chip={i} use:pointerRelease onclick={() => logic.unpick(pi)} disabled={logic.busy}>{popt?.label} ✕</button>
      {/each}
    </div>
  {/if}
  {#if collapseRowsAbove > 0 && rows.length > collapseRowsAbove}
    <button class="rows-toggle" type="button" data-rows-toggle aria-expanded={showRows} use:pointerRelease onclick={() => (showRows = !showRows)}>
      {showRows ? 'Hide' : 'Show'} all {rows.length} {rowsLabel}
    </button>
  {/if}
  <div class="rows" class:pair data-options hidden={collapseRowsAbove > 0 && rows.length > collapseRowsAbove && !showRows}>
    {#each rows as opt (opt.index)}
      {@const at = logic.picked.indexOf(opt.index)}
      {@const count = decision.repeatable ? logic.picked.filter((i) => i === opt.index).length : 0}
      {@const link = hoverLinkOf(opt)}
      {@const pips = rowText === null && opt.kind === 'mana' ? manaOptionPips(opt.label) : null}
      {@const advised = botPick.option(decision.seq, opt.index)}
      <button
        class="row"
        class:picked={at >= 0}
        class:dim={full && at < 0}
        class:advised={advised !== null}
        type="button"
        data-option={opt.index}
        data-bot-pick={advised !== null || undefined}
        aria-pressed={multi ? at >= 0 : undefined}
        use:pointerRelease
        onclick={(e) => logic.click(opt.index, { holdPriority: e.ctrlKey })}
        onpointerenter={() => link && promptHover.set(link)}
        onpointerleave={() => promptHover.clear()}
        disabled={logic.busy || (full && at < 0)}
      >
        <Digit n={digits.get(opt.index)} on={at >= 0} />
        <span class="label">{#if pips !== null}Add <ManaSymbols cost={pips} />{:else}<OracleText text={rowText ? rowText(opt) : (startingPlayerLabel(decision, opt) ?? promptWords(opt.label))} />{/if}</span>
        {#if advised}<BotPickTag pick={advised} />{/if}
        {#if at >= 0 && multi}<span class="order" data-pick-order>{decision.repeatable ? `×${count}` : at + 1}</span>{/if}
      </button>
    {/each}
  </div>
  {#if decision.payment_fallback}
    <p class="fallback" data-payment-fallback>Suggested mana could not be used ({decision.payment_fallback.reason}). Continue with the manual payment decision.</p>
  {/if}
  <PromptFooter status={liveStatus} buttons={footer} />
</div>

<style>
  .list-prompt {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    width: 100%;
    min-height: 0;
  }
  .rows[hidden] { display: none; }
  .rows-toggle {
    align-self: flex-start;
    background: none;
    border: 0;
    padding: 0;
    color: var(--ink-dim);
    font: var(--t-12) var(--font-ui);
    text-decoration: underline;
    cursor: pointer;
  }
  .rows-toggle:hover { color: var(--ink); }
  .rows {
    display: grid;
    gap: 5px;
    max-height: 18rem;
    overflow-y: auto;
    min-height: 0;
  }
  .rows.pair { grid-template-columns: 1fr 1fr; gap: var(--sp-2); }
  .pair .row { justify-content: center; align-items: center; min-height: 40px; color: var(--ink); font-size: var(--t-14); font-weight: 600; }
  .pair .label { flex: none; }
  .row {
    display: flex;
    gap: 0.6rem;
    align-items: flex-start;
    text-align: left;
    padding: 0.45rem 0.6rem;
    border-radius: var(--radius-control);
    background: var(--instrument-raised);
    border: 1px solid var(--edge-inst);
    color: var(--ink-inst);
    font: 500 var(--t-12)/1.4 var(--font-ui);
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s;
  }
  .row:hover:not(:disabled) {
    border-color: color-mix(in srgb, var(--ink) 30%, var(--edge-inst));
    background: color-mix(in srgb, var(--ink) 5%, var(--instrument-raised));
    color: var(--ink);
  }
  .row.picked {
    border-color: var(--primary);
    background: color-mix(in srgb, var(--primary) 9%, var(--instrument-raised));
    color: var(--ink);
  }
  .row.dim { opacity: 0.4; }
  /* The paired bot's pick: dashed, so it never reads as the player's own (solid) pick. */
  .row.advised { outline: 1px dashed var(--primary); outline-offset: -4px; }
  .row:disabled { cursor: default; }
  .label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .order {
    flex: none;
    font: 600 0.6875rem/1 var(--font-ui);
    color: var(--felt-sunk);
    background: var(--primary);
    border-radius: var(--radius);
    padding: 0.2em 0.35em;
  }
  .remember {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    color: var(--ink-dim);
    font-size: var(--t-11);
    cursor: pointer;
  }
  .remember:hover { color: var(--ink); }
  .remember input { margin: 0; accent-color: var(--accent); }
  .picked-chips { display: flex; flex-wrap: wrap; gap: var(--sp-1); }
  .chip {
    background: var(--instrument-raised);
    color: var(--ink-inst);
    border: 1px solid var(--edge-inst);
    border-radius: 999px;
    padding: 0 var(--sp-2);
    font: var(--t-11)/1.6 var(--font-ui);
    cursor: pointer;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .fallback { margin: 0; font-size: var(--t-11); color: var(--ink-dim); }
</style>
