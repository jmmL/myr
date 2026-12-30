<script lang="ts">
  import type { SeatInfo, View } from '../protocol';
  import type { SeatCtx } from '../lib/seat';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { turnSide } from '../lib/autopilot';
  import { bindingLabel } from '../lib/keymap';
  import { keymapStore } from '../lib/keymap.svelte';
  import { passLabel } from '../lib/passlabel';
  import { connection } from '../lib/connection.svelte';
  import type { Snippet } from 'svelte';
  import { blurAfterPointer } from '../lib/pointer';
  import { botPick } from '../lib/botpick.svelte';
  import BotPickTag from './prompts/BotPickTag.svelte';
  import CombatBar from './CombatBar.svelte';
  import PayBar from './PayBar.svelte';
  import { manaWindow } from '../lib/announcepay';
  import { form } from '../lib/formfactor.svelte';

  /**
   * ActionCluster is the ONE action button: primary, in the
   * hand row's right corner, naming what passing does ("Pass — Move to
   * Declare attackers", "Let Rhystic Study resolve"), and "Waiting" while a
   * prompt needs an answer or another seat acts. Beside it stand
   * the few moves worth a button, while they apply:
   * Until my turn (the hard skip, on an opponent's turn) and Resolve all (a
   * live stack). While its run is on, a button stays, lit, and stops it: the
   * passes come and go faster than a button that left with each could show. Undo stands by the cog (UndoButton). Ending the turn is a key, and Concede is in the options.
   *
   * It posts nothing of its own: every button is the seat state's existing
   * path (passClick, the one-shot runs) with the same availability
   * rules the hot strip uses, and the keyboard bindings stay in that strip.
   */
  let { view, seats, state: logic, ctx, tracker = null }: {
    view: View;
    seats: SeatInfo[];
    state: SeatPanelState;
    ctx: SeatCtx;
    /** a phone's turn steps, joined to the button that moves through them */
    tracker?: Snippet | null;
  } = $props();

  const passAvailable = $derived(logic.passOption !== null && !logic.busy);
  const yours = $derived(turnSide(view, ctx.seat) === 'yours');
  const resolveAllAvailable = $derived(logic.active?.kind === 'priority' && view.stack.length > 0 && passAvailable);
  const prompt = $derived(logic.active !== null && logic.passOption === null);
  const waitingOn = $derived(
    view.priority !== ctx.seat && view.priority !== undefined && view.priority !== null
      ? (seats[view.priority]?.name || view.players.find((p) => p.seat === view.priority)?.name || null)
      : null,
  );
  const resolveAllShown = $derived(logic.resolveAll || (resolveAllAvailable && !(form.compact && logic.hardSkip)));
  // Offered for the whole of their turn, waiting included: it can be armed before there is anything to pass.
  // A phone has room for one of the two: the stack first, then the rest of the turn.
  const skipShown = $derived(logic.hardSkip || (!yours && !view.over && !prompt && !(form.compact && resolveAllShown)));
  const label = $derived(passLabel({ view, passAvailable, prompt, waitingOn, lost: connection.lost }));
  const passKey = $derived(keymapStore.current.pass[0] ? bindingLabel(keymapStore.current.pass[0]) : null);
  const skipLabel = $derived(view.players.length > 2 ? 'Skip Their Turn' : 'Until My Turn');
  // The paired bot's pick when it would pass here; marked, never pressed.
  const passPick = $derived(logic.passOption !== null && label.passes ? botPick.option(logic.active?.seq, logic.passOption.index) : null);

  // A running button stops as it is pressed, not on the click: a pass could otherwise go out under the finger, and a
  // run that ended by itself in between would leave the click to start a new one over what had just stopped it. For the
  // same reason a start just after a run ended is not taken.
  const SETTLE_MS = 400;
  let pressStopped = false;
  let endedAt = -Infinity;
  let wasRunning = false;
  $effect.pre(() => {
    const running = logic.resolveAll || logic.hardSkip;
    if (wasRunning && !running) endedAt = performance.now();
    wasRunning = running;
  });
  function pressRun(running: boolean) {
    pressStopped = running;
    // The panel leaves a press on these two to us: a press on the other one, mid-run, must not end the run first, or
    // its click would fall in the moment after a run ended and be lost.
    if (running) logic.cancelRun();
    else if (!logic.resolveAll && !logic.hardSkip) logic.pointerPress();
  }
  function clickRun(e: MouseEvent, running: boolean, start: () => void) {
    // detail is 0 for a click made by a key, which had no press.
    const stoppedAlready = pressStopped && e.detail > 0;
    pressStopped = false;
    if (running) logic.cancelRun();
    else if (!stoppedAlready && performance.now() - endedAt >= SETTLE_MS) {
      start();
      logic.considerAuto(view);
    }
    blurAfterPointer(e);
  }

  // Combat is declared on the board; its commit buttons live here, in place of the pass button.
  const combat = $derived(logic.active !== null && (logic.active.kind === 'attackers' || logic.active.kind === 'blockers') ? logic.active : null);
  // So is a cast paid for by hand: the lands are clicked, and what is owed stands here.
  const paying = $derived(logic.tapsByClick ? manaWindow(logic.active) : null);
  const taken = $derived(combat !== null || paying !== null);
</script>

<div class="cluster" class:handheld={form.compact} data-action-cluster>
  <div class="secondary" class:hidden={taken || !(passPick || resolveAllShown || skipShown)}>
    {#if passPick}<span class="pass-pick"><BotPickTag pick={passPick} /></span>{/if}
    {#if resolveAllShown}
      <button type="button" data-cluster-resolve-all class:on={logic.resolveAll} data-run-button onpointerdown={() => pressRun(logic.resolveAll)} onclick={(e) => clickRun(e, logic.resolveAll, () => logic.startResolveAll(view))}>{logic.resolveAll ? 'Stop Resolving' : 'Resolve All'}</button>
    {/if}
    {#if skipShown}
      <button type="button" data-cluster-skip class:on={logic.hardSkip} data-run-button title={logic.hardSkip ? 'Esc stops too' : 'Pass everything for the rest of this turn'} onpointerdown={() => pressRun(logic.hardSkip)} onclick={(e) => clickRun(e, logic.hardSkip, () => logic.startHardSkip(view))}>{logic.hardSkip ? 'Stop Skipping' : skipLabel}</button>
    {/if}
  </div>
  {#if tracker}<div class="tracker">{@render tracker()}</div>{/if}
  {#if combat}
    <CombatBar decision={combat} {logic} />
  {:else if paying}
    <PayBar decision={paying} {logic} />
  {/if}
  <button
    type="button"
    class:hidden={taken}
    class="go"
    class:waiting={!label.passes}
    class:advised={passPick !== null}
    class:beating={logic.beat !== null}
    data-bot-pick={passPick !== null || undefined}
    data-pass-action
    data-action-button
    disabled={!label.passes}
    aria-label={label.passes ? `${label.title}: ${label.sub}` : `${label.title} ${label.sub}`}
    title={logic.passOption?.label ?? label.sub}
    onclick={(e) => { logic.passClick(); blurAfterPointer(e); }}
  >
    {#if logic.beat}{#key logic.beat}<i class="drain" class:held={logic.beat.held} style:--from={logic.beat.left / logic.beat.ms} style:animation-duration="{logic.beat.left}ms" data-beat></i>{/key}{/if}
    <span class="words">
      <span class="title">{label.title}</span>
      <span class="sub">{label.sub}</span>
    </span>
    {#if passKey && label.passes && !form.compact}<kbd>{passKey}</kbd>{/if}
  </button>
</div>

<style>
  .cluster {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 6px;
    width: min(15rem, 100%);
  }
  .cluster {
    position: relative;
    /* the main button, in every state */
    --go-h: 50px;
  }
  /* On its side the whole block is no taller than the hand and your lands beside it (cardsizing SLIM_ROW_H). */
  :global(html[data-form='short']) .cluster { --go-h: 44px; gap: 3px; }
  :global(html[data-form='short']) .cluster .sub { display: block; font-size: var(--t-11); text-overflow: ellipsis; white-space: nowrap; }
  :global(html[data-form='short']) .cluster .waiting .sub { font-size: var(--t-14); }
  /* The turn steps stand over the buttons, never between them. */
  .tracker { order: -3; display: grid; min-width: 0; }
  .cluster .hidden { display: none; }
  .secondary {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }
  .secondary button {
    min-height: 32px;
    padding: 0.2rem 0.6rem;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: var(--instrument);
    color: var(--ink-inst);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    cursor: pointer;
    white-space: nowrap;
  }
  .secondary button:hover:not(:disabled) {
    border-color: var(--ink-dim);
    color: var(--ink);
  }
  .secondary button:disabled { opacity: 0.5; cursor: default; }
  .secondary button.on,
  .secondary button.on:hover {
    border-color: var(--primary);
    background: var(--primary);
    color: var(--on-primary);
  }
  .go {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    min-height: var(--go-h);
    padding: 0.45rem 0.7rem;
    border: 1px solid var(--primary);
    border-radius: var(--radius-control);
    background: var(--primary);
    color: var(--on-primary);
    cursor: pointer;
  }
  /* It is about to be pressed for you: the line runs out when it is. */
  .go.beating { position: relative; overflow: hidden; }
  .drain {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 4px;
    background: var(--turn-theirs);
    transform: scaleX(var(--from));
    transform-origin: left;
    animation: drain linear forwards;
  }
  .drain.held { animation: none; }
  @keyframes drain { to { transform: scaleX(0); } }
  @media (prefers-reduced-motion: reduce) { .drain { animation: none; } }
  .go:hover:not(:disabled) {
    filter: brightness(1.06);
  }
  /* The paired bot would pass: dashed, outside the primary, never the player's own press. */
  .go.advised {
    outline: 2px dashed var(--primary);
    outline-offset: 3px;
  }
  .pass-pick {
    display: flex;
    align-items: center;
    margin-right: auto;
  }
  /* Nothing to press: a line of text, not a button that cannot be pushed. */
  .go.waiting {
    border-color: transparent;
    background: none;
    color: var(--ink-dim);
    cursor: default;
  }
  .waiting .words { flex-flow: row wrap; justify-content: flex-end; gap: 0 0.3em; }
  .waiting .title,
  .waiting .sub { font-size: var(--t-14); font-weight: 400; line-height: 1.2; }
  .words {
    display: flex;
    flex-direction: column;
    align-items: center;
    flex: 1;
    min-width: 0;
  }
  .title {
    font-family: var(--font-ui);
    font-weight: 700;
    font-size: var(--t-16);
    line-height: 1.2;
  }
  .sub {
    max-width: 100%;
    font-family: var(--font-ui);
    font-size: var(--t-12);
    line-height: 1.2;
    text-align: center;
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    overflow: hidden;
  }
  /* Under a thumb: full-height targets with room between them. */
  .handheld { width: 100%; }
  /* Upright there is one line for all of it. */
  :global(html[data-form='phone']) .handheld { flex-direction: row; justify-content: flex-end; min-height: 50px; gap: 8px; }
  :global(html[data-form='phone']) .handheld .secondary { flex: none; }
  :global(html[data-form='phone']) .handheld .secondary button { min-height: 50px; padding: 0 0.75rem; }
  :global(html[data-form='phone']) .handheld .go { flex: 1 1 0; min-width: 0; }
  /* With one opponent the life total stands at the left of the buttons (BoardStage). */
  :global(html[data-form='phone'] .duel) .cluster { display: contents; }
  :global(html[data-form='phone'] .duel) .tracker { grid-column: 1 / -1; grid-row: 2; z-index: 8; }
  :global(html[data-form='phone'] .duel) .secondary { grid-column: 2; grid-row: 3; z-index: 8; justify-content: flex-start; min-width: 0; gap: 4px; }
  :global(html[data-form='phone'] .duel) .secondary button { flex: 0 1 auto; min-width: 0; padding: 0 0.75rem; line-height: 1.15; white-space: normal; }
  :global(html[data-form='phone'] .duel) .secondary button:not(:only-child) { flex: 1 1 0; padding: 0 0.2rem; }
  :global(html[data-form='phone'] .duel) .go .sub { -webkit-line-clamp: 2; line-clamp: 2; line-height: 1.1; }
  :global(html[data-form='phone'] .duel) .go { padding: 0.1rem 0.4rem; grid-column: 3; grid-row: 3; z-index: 8; }
  .handheld .secondary button {
    flex: 1 1 0;
    min-height: 32px;
    border-radius: var(--radius-control);
  }
  .handheld .go { padding: 0.1rem 0.4rem; }
  /* Beside the board the block keeps its height, so the turn steps on top of it never move. */
  :global(html[data-form='short']) .cluster:has(> .secondary.hidden + .tracker):not(:has(> .hidden.go)) .go { min-height: calc(var(--go-h) + 35px); }
  :global(html[data-form='phone']) .handheld .sub { -webkit-line-clamp: 1; line-clamp: 1; }
  @media (max-width: 340px) {
    :global(html[data-form='phone'] .duel) .secondary { gap: 2px; }
    :global(html[data-form='phone'] .duel) .secondary button { padding: 0 1px !important; font: 500 var(--t-11) / 1.2 var(--font-narrow); }
  }
  kbd {
    flex: none;
    padding: 0.1rem 0.4rem;
    border-radius: var(--radius);
    background: rgb(0 0 0 / 0.12);
    font-family: var(--font-ui);
    font-size: var(--t-11);
    font-weight: 600;
  }
</style>
