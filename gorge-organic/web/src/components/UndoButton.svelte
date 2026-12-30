<script lang="ts">
  import type { SeatInfo } from '../protocol';
  import type { SeatCtx } from '../lib/seat';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { postUndo } from '../lib/api';
  import { clientBreadcrumbs } from '../lib/breadcrumbs';
  import { manaWindow, windowAction } from '../lib/announcepay';
  import { blurAfterPointer } from '../lib/pointer';
  import { form } from '../lib/formfactor.svelte';

  /**
   * UndoButton stands beside the cog in every layout and at every step: while
   * you choose attackers, blockers or targets, while something resolves, and
   * while the other seat acts. It is faint until it is pointed at, because it
   * is seldom needed. While a cast is paid for by hand it takes back the last
   * land, then the cast itself; otherwise it takes back the last thing you did.
   *
   * The server refuses an undo at a table with two people, so there it is not
   * offered.
   */
  let { seats, state: logic, ctx, table, match }: { seats: SeatInfo[]; state: SeatPanelState; ctx: SeatCtx; table: string; match: number } = $props();

  let posting = $state(false);
  const humanSeats = $derived(seats.flatMap((s, i) => (s.human ? [i] : [])));
  const soleHuman = $derived(humanSeats.length === 1 && humanSeats[0] === ctx.seat);
  const allowed = $derived(!posting && !logic.busy);
  const paying = $derived(logic.tapsByClick ? manaWindow(logic.active) : null);
  // Not the server's undo while paying: that would take back the press before it, and tap the land again.
  const land = $derived(paying ? windowAction(paying, 'undo_tap') : null);
  const back = $derived(land ?? (paying ? windowAction(paying, 'cancel_cast') : null));

  async function undo(e: MouseEvent): Promise<void> {
    if (!allowed) return;
    blurAfterPointer(e);
    if (back) {
      logic.click(back.index);
      return;
    }
    posting = true;
    logic.cancelPass(); // no pass may cross the undo on its way
    logic.error = null;
    clientBreadcrumbs.record('undo', { table, match });
    try {
      await postUndo(table, match, ctx);
    } catch (err) {
      logic.error = err instanceof Error ? err.message : String(err);
      logic.resumePass();
    } finally {
      posting = false;
    }
  }
</script>

{#if soleHuman || back}
  <button type="button" class="undo" class:handheld={form.compact} data-cluster-undo disabled={!allowed} title={land ? 'Untap the last land' : back ? 'Cancel the cast' : 'Undo my last action'} onclick={undo}>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8.5 4.5 4 9l4.5 4.5" /><path d="Mac 9h10a5.5 5.5 0 0 1 0 11h-4" /></svg>
    <span>Undo</span>
  </button>
{/if}

<style>
  .undo {
    position: relative;
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-left: auto;
    min-height: 30px;
    padding: 0 8px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink);
    font: 500 var(--t-12) / 1 var(--font-ui);
    opacity: 0.62;
    cursor: pointer;
    transition: opacity 0.12s ease-out;
  }
  /* the pair stands together at the end of the line */
  .undo + :global(.table-menu) { margin-left: 0; }
  svg { width: 16px; height: 16px; }
  .undo:is(:hover, :focus-visible, :active) { opacity: 1; background: var(--instrument-raised); }
  .undo:disabled { opacity: 0.35; background: none; cursor: default; }
  /* A thumb's width, the word under the arrow, as tall as the cog beside it. */
  .handheld { flex-direction: column; justify-content: center; gap: 2px; width: 40px; height: 34px; min-height: 0; padding: 0; font-size: var(--t-11); }
  .handheld svg { width: 17px; height: 17px; }
  .handheld::after { content: ''; position: absolute; inset: -2px -2px -8px -6px; }
</style>
