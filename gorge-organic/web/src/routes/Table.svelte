<script lang="ts">
  import { goJoin } from '../lib/router';
  import { onMount, tick, untrack } from 'svelte';
  import { session } from '../lib/session.svelte';
  import { tables } from '../lib/tables.svelte';
  import { MatchState } from '../lib/match.svelte';
  import { ManaBrewMatch } from '../lib/manabrew/source.svelte';
  import { Sbv2Match } from '../lib/sbv2/source.svelte';
  import { activeWire, tableProtocol } from '../lib/wire/pref';
  import { SnapshotMatch } from '../lib/wire/snapshot.svelte';
  import WireNotice from '../components/WireNotice.svelte';
  import BoardStage from '../components/BoardStage.svelte';
  import Arrows from '../components/Arrows.svelte';
  import MotionLayer from '../components/MotionLayer.svelte';
  import Rail from '../components/Rail.svelte';
  import PileHost from '../components/PileHost.svelte';
  import Transcript from '../components/Transcript.svelte';
  import ReplayTransport from '../components/ReplayTransport.svelte';
  import DecisionPanel from '../components/DecisionPanel.svelte';
  import PairedBotPanel from '../components/PairedBotPanel.svelte';
  import { pushTaggedNote, type AutoPassLog } from '../lib/autolog';
  import { loadDifferedNotes, saveDifferedNotes } from '../lib/pairedbot';
  import { pairedStatus } from '../lib/pairedstatus.svelte';
  import { NARROW_QUERY, partnerLayout } from '../lib/partnerrail';
  import { namedDecision } from '../lib/prompts/decision';
  import { decisionStops, timelineMarks } from '../lib/review';
  import type { ReviewDecision, TurnChance } from '../protocol';
  import { parseReplayQuery, replaySearch, resolveStart, type StepUnit } from '../lib/replay';
  import MatchList from '../components/MatchList.svelte';
  import TableEventOverlay from '../components/event/TableEventOverlay.svelte';
  import RestartControl from '../components/RestartControl.svelte';
  import LessonView from '../components/LessonView.svelte';
  import TurnBack from '../components/TurnBack.svelte';
  import { turnStops } from '../lib/turnback';
  import SeatPanel from '../components/SeatPanel.svelte';
  import HandFan from '../components/HandFan.svelte';
  import type { HandFit } from '../lib/handfan';
  import PlaySettingsPanel from '../components/PlaySettingsPanel.svelte';
  import LayoutDrawer from '../components/LayoutDrawer.svelte';
  import ViewHotkeys from '../components/ViewHotkeys.svelte';
  import HotkeyHint from '../components/HotkeyHint.svelte';
  import { layoutStore } from '../lib/layouts.svelte';
  import { PARTNER_MAX, PARTNER_MIN } from '../lib/layoutprofile';
  import PromptDock from '../components/prompts/PromptDock.svelte';
  import PromptRailSlot from '../components/prompts/PromptRailSlot.svelte';
  import { effectivePlacement, profilePlacement } from '../lib/prompts/dock';
  import RailResizer from '../components/RailResizer.svelte';
  import {
    SeatPanelState,
    mulliganPhase,
    toneOf,
  } from '../lib/seatpanel.svelte';
  import { overTargets, showAsking } from '../lib/asking';
  import { laterByObj, offHandPlays, optionsByObj, optionsByPlayer, resolveCardFollowUp, type CardOptions } from '../lib/cardoptions';
  import { isPlainManualTap, manualManaHidden, paymentRouteHidden } from '../lib/manualmana';
  import { castableActions } from '../lib/announcepay';
  import { createGame, fetchCapabilities, fetchChances, fetchLesson, fetchLessonTime, leaveLesson } from '../lib/api';
  import { LessonSearch } from '../lib/lessonsearch.svelte';
  import { withBase } from '../lib/basepath';
  import { loadChoice, rematchDecks, smoothing, startRematch } from '../lib/playvsbot';
  import { stuckDecision } from '../lib/prompt';
  import { loadLogShown, saveLogShown, type LogScope } from '../lib/logshown';
  import { safeStorage } from '../lib/storage';
  import { everyVisibleCard } from '../lib/board';
  import { seatColour } from '../lib/colours';
  import { lossCauses, mulligansTaken, seatRows } from '../lib/seattable';
  import { railEvents } from '../lib/dvr';
  import FloatingStack from '../components/FloatingStack.svelte';
  import PlayBeat from '../components/PlayBeat.svelte';
  import RecentPlaysChip from '../components/RecentPlays.svelte';
  import { RecentPlays } from '../lib/plays.svelte';
  import { buildCardOwnerColour } from '../lib/logrender';
  import { href, navigate } from '../lib/router';
  import { getSeat } from '../lib/seat';
  import { clickedOutside } from '../lib/modals';
  import { closesOptionsPanel } from '../lib/hotkeys';
  import { keymapStore } from '../lib/keymap.svelte';
  import { combatBoard } from '../lib/combatboard.svelte';
  import { landTaps } from '../lib/landtaps.svelte';
  import { autoPayPreview } from '../lib/autopaypreview.svelte';
  import { form } from '../lib/formfactor.svelte';
  import { attackClick, blockClick, combatTags, declaredCombatTags, forgetAttackers } from '../lib/prompts/combat';

  // match (from the /t/:table/m/:match route) names a specific, already-played
  // match. Finished mode replays it end to end via loadFinished:
  // no stream, no session.focus — everything from the JSON GETs.
  //
  // App.svelte keys <Table> by `${table}/${match}`, so a route change
  // always remounts a fresh instance — these one-shot reads of table/match
  // are intentional, not a stale-binding bug.
  let { table, match = null }: { table: string; match?: number | null } = $props();
  // svelte-ignore state_referenced_locally
  const finished = match !== null;

  // The seat identity is read once from the join URL (?seat=N&token=…).
  // With no seat, every line below is the spectator path.
  const seatCtx = getSeat();
  const seated = seatCtx !== null;
  // The replay transport's playback settings (ReplayTransport binds them),
  // seeded from the URL on a finished replay (?unit=, ?speed=, ?play=).
  let replayUnit = $state<StepUnit>('decision');
  let replaySpeed = $state(1);
  let replayPlaying = $state(false);
  // Skip passes: on a review table the Decision step passes over decisions
  // whose only options are Pass priority and Concede. A viewer preference,
  // so it is remembered per browser (storage may be unavailable; default on).
  const SKIP_PASSES_KEY = 'gorge.replay.skipPasses';
  let replaySkipPasses = $state(
    (() => {
      try {
        return localStorage.getItem(SKIP_PASSES_KEY) !== '0';
      } catch {
        return true;
      }
    })(),
  );
  $effect(() => {
    const v = replaySkipPasses ? '1' : '0';
    try {
      localStorage.setItem(SKIP_PASSES_KEY, v);
    } catch {
      // private mode / blocked storage: the setting lasts this page only
    }
  });
  // urlSynced turns on once the URL's own position has been applied, so the
  // cursor-to-URL sync below never overwrites a ?seq= before it is read.
  let urlSynced = $state(false);
  // The log starts hidden for a SEATED player (they are playing, not reading)
  // and stays shown for a spectator (they follow the game through it, and its
  // scrubbing). The choice is persisted per table and per scope — the stops
  // contract, not a component localStorage reach. `liveSeated` is a mount
  // constant, so the scope and the default are fixed for the life of this
  // mounted route. (A finished /m/:match route is a spectator replay and keeps
  // the spectator default.)
  const liveSeated = seated && !finished;
  const logScope: LogScope = liveSeated ? 'seat' : 'spectator';
  // The layout profile can pin the log shown or hidden; its default,
  // 'remember', is exactly the per-table memory above.
  let logChoice = $state(!liveSeated);
  const logMode = $derived(layoutStore.profile.panels.log);
  const showLog = $derived(logMode === 'show' ? true : logMode === 'hide' ? false : logChoice);
  function toggleLog() {
    if (logMode !== 'remember') {
      layoutStore.edit((p) => (p.panels.log = showLog ? 'hide' : 'show'));
      return;
    }
    logChoice = !logChoice;
    saveLogShown(safeStorage(), table, logScope, logChoice);
  }
  // A phone has no room for a side rail, whatever the profile says.
  const railSide = $derived(form.compact ? 'hidden' : layoutStore.profile.panels.rail);
  const railWidth = $derived(layoutStore.profile.panels.railWidth);
  let railPreview = $state<number | null>(null);
  const displayedRailWidth = $derived(railPreview ?? railWidth);
  const partnerWidth = $derived(layoutStore.profile.panels.partnerWidth);
  let partnerPreview = $state<number | null>(null);
  const displayedPartnerWidth = $derived(partnerPreview ?? partnerWidth);
  const tableStyle = $derived(`--rail-width:${displayedRailWidth * 100}%;--partner-width:${displayedPartnerWidth * 100}%`);
  // Narrow screens never give the paired bot a column of its own (lib/partnerrail).
  const narrowQuery = typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(NARROW_QUERY) : null;
  let narrow = $state(narrowQuery?.matches ?? false);
  $effect(() => {
    if (narrowQuery === null) return;
    const change = (e: MediaQueryListEvent) => (narrow = e.matches);
    narrowQuery.addEventListener('change', change);
    return () => narrowQuery.removeEventListener('change', change);
  });
  // The game wire: a live seat whose protocol setting is ManaBrew or SpellBench
  // v2 plays through that wire's SnapshotMatch; everything else — and a probe
  // that fails — is the native MatchState. Both expose the surface this route
  // reads, so nothing below knows which wire is live.
  const chosenWire = tableProtocol();
  // svelte-ignore state_referenced_locally
  const wire = liveSeated && seatCtx !== null && chosenWire !== 'native' ? (chosenWire === 'manabrew' ? new ManaBrewMatch(table, seatCtx) : new Sbv2Match(table, seatCtx)) : null;
  // svelte-ignore state_referenced_locally
  let m = $state<MatchState | SnapshotMatch>(wire ?? new MatchState(table, seatCtx ?? undefined));
  // The seat panel answers through the wire's source when one is live.
  const panelCtx = $derived(m instanceof SnapshotMatch ? m.ctx : seatCtx);
  let wireFallback = $state<string | null>(null);
  const wireNotice = $derived(wireFallback ?? (m instanceof SnapshotMatch ? m.notice : null));
  function dismissWireNotice() {
    wireFallback = null;
    if (m instanceof SnapshotMatch) m.notice = null;
  }

  // idle: the table has no live match and none imminent, so the match list
  // is the whole page rather than a strip under a "waiting" placeholder. A
  // series table between two of its games is not idle: the table store reads
  // it as cooldown from TableInfo.series and the server's table_state frame,
  // so the finished board stays up until the next game starts.
  const idle = $derived.by(() => {
    if (finished) return false;
    const state = tables.list.find((t) => t.info.id === table)?.info.state;
    // A seat keeps the board of the game it played, with the result on it.
    if (seated && m.match !== null) return false;
    return state === 'idle' || state === 'halted';
  });
  // The engine gave this game up: it has no result, and nothing more will be asked.
  const stopped = $derived(m.halted !== null || (seated && !finished && tables.list.find((t) => t.info.id === table)?.info.state === 'halted'));

  $effect(() => {
    if (idle && seated && m instanceof MatchState) void m.showLastGame();
  });

  // One SeatPanelState per match, created here rather than inside SeatPanel
  // so the phase track above the board and the panel share ONE stop set and
  // ONE autopilot. Built in a $derived (not a $effect) because the SSR pass
  // renders the seat surface and effects never run there; the cache keeps a
  // recompute from throwing away the seat's live decision, and only a new
  // match number replaces the instance.
  let panelCache: { match: number; state: SeatPanelState } | null = null;
  const panel = $derived.by(() => {
    const mm = m.match;
    if (!seated || panelCtx === null || mm === null || finished || stopped) return null;
    if (panelCache === null || panelCache.match !== mm) {
      const state = new SeatPanelState(table, mm, panelCtx);
      state.onFollowUpArm = (arm) => {
        expectedCardFollowUp = arm;
      };
      // Seed the first SSR/client paint. SeatPanel's effect keeps later views
      // adopted; doing the first one here lets the route place mulligan
      // correctly before that child mounts.
      state.adoptView(m.view?.decision ?? null, m.view);
      panelCache = { match: mm, state };
    }
    return panelCache.state;
  });

  // The paired bot sits beside a live seat of its own. Its offer decides where
  // its panel goes, so the route fetches it rather than the panel.
  const pairedEligible = $derived(liveSeated && seatCtx !== null && !seatCtx.transport && m.match !== null);
  $effect(() => {
    if (pairedEligible && seatCtx !== null) void pairedStatus.load(table, seatCtx);
  });
  const pairedOffer = $derived(pairedEligible ? pairedStatus.of(table) : null);
  const partner = $derived(partnerLayout(layoutStore.profile.panels.partner, railSide, pairedOffer?.offered === true, narrow));

  // The slot and shell use the same effective placement: a payment with an
  // older persisted near-table layout occupies the rail instead of the board.
  const promptPlacement = $derived(profilePlacement(effectivePlacement(layoutStore.prompt, panel?.active ?? null)));

  // The seated player's own player view — the one whose hand is never
  // redacted (view.go fills Hand for the viewer's seat under every
  // visibility). HandFan renders it as real card faces along the bottom edge;
  // a spectator has no `ownPlayer` and mounts no hand at all.
  const ownPlayer = $derived(
    m.view && seatCtx ? (m.view.players.find((p) => p.seat === seatCtx.seat) ?? null) : null,
  );

  // The ACTIONS surface is the single in-game response anchor. Mulligan is
  // intentionally separate because its opening hand needs the whole board.
  // Read the wire view first: the opening hand must suppress the ACTIONS
  // instrument in the very frame it arrives, before the shared panel state has
  // adopted it. Falling back keeps the recovery-poll path equally correct.
  const mulligan = $derived(mulliganPhase(m.view?.decision ?? panel?.active ?? null));

  // The table's own public config (format, bot_policy, mulligans), for the
  // restart control's POST. TableInfo always carries all three.
  const tableInfo = $derived(tables.list.find((t) => t.info.id === table)?.info ?? null);
  // A review table (`gorged review`, TableInfo.review) adds the decision
  // panel to the rail and override/fallback marks to the transport. Only the
  // finished-match route of an unseated viewer ever shows it.
  const reviewMatch = $derived(finished && !seated && tableInfo?.review === true ? match : null);
  let reviewEntries = $state<ReviewDecision[]>([]);
  const reviewMarks = $derived(
    reviewMatch === null ? [] : timelineMarks(reviewEntries, (p) => m.seats[p]?.name ?? `Seat ${p + 1}`),
  );
  const reviewStops = $derived(reviewMatch === null || reviewEntries.length === 0 ? null : decisionStops(reviewEntries));
  function reviewScrub(seq: number) {
    replayPlaying = false;
    m.dispatch({ type: 'scrub', seq });
  }
  // The table capability is authoritative: with it off this state remains the
  // manual baseline even if a stale response carried a payment extension.
  $effect(() => {
    panel?.setAutoManaAvailable(tableInfo?.auto_mana === true);
  });
  let noManualMana = $state(false);
  let lessonPolicies = $state<string[]>([]);
  forgetAttackers(); // another table's combat must not number this one's attackers
  onMount(() => {
    fetchCapabilities().then((c) => { noManualMana = c.manual_mana === false; lessonPolicies = c.lessons ?? []; }).catch(() => {});
  });
  $effect(() => {
    panel?.setNoManualMana(noManualMana);
  });

  // Restart is offered only on the play-vs-bot shape createGame builds:
  // a live seated 2-seat table, exactly one of those seats a real person,
  // and that person is the viewer. A spectator, a finished /m/:match
  // replay, a two-human table and the pre-game mulligan round get none
  // (the mulligan round is not yet a game to restart). Offering it does
  // NOT depend on a concede being pending — the useful moment is any time
  // mid-game. The seat that is the human is seat 0 in createGame's
  // rotation, but the predicate reads the wire flags, not a hard-coded
  // index, so an inverted assignment still finds it.
  const eventURL = typeof location !== 'undefined' && new URLSearchParams(location.search).has('event');
  const restartable = $derived.by(() => {
    if (!liveSeated || seatCtx === null || m.match === null || mulligan !== null) return false;
    // A draft-event table (or any series table) belongs to its event: a
    // restart there would walk the player out of the event into an unrelated
    // vs-bot game. The server's flags say so once the table list is loaded;
    // the event's join URL (?event=…) says so from the first render.
    if (tableInfo?.event === true || tableInfo?.series === true || eventURL) return false;
    if (m.seats.length !== 2) return false;
    // Exactly ONE human seat, and it is the viewer (a two-human table and a
    // viewer sitting in the bot seat both fail here).
    if (m.seats.filter((s) => s.human).length !== 1) return false;
    return m.seats.findIndex((s) => s.human) === seatCtx.seat;
  });

  // New game, offered under the result once a game is over (won, lost or
  // conceded). An Opus table's seat link carries ?opus=<port>, the port of
  // play/opus_seat.py's service, which creates the next two-person table and
  // sits Opus at it. A vs-bot table creates a game against the same bot with
  // the same mulligans and no deck ids, so the server deals two new random
  // decks; every create mints a new seed, so the toss for who starts is new.
  const opusParam = typeof location !== 'undefined' ? new URLSearchParams(location.search).get('opus') : null;
  const opusPort = opusParam !== null && /^\d{2,5}$/.test(opusParam) ? opusParam : null;
  let newGameBusy = $state(false);
  let newGameError = $state<string | null>(null);
  const newGameable = $derived.by(() => {
    if (!liveSeated || seatCtx === null || (m.view?.over !== true && !stopped)) return false;
    if (tableInfo?.event === true || tableInfo?.series === true || eventURL) return false;
    if (opusPort !== null) return true;
    if (tableInfo === null || m.seats.length !== 2) return false;
    if (m.seats.filter((s) => s.human).length !== 1) return false;
    return m.seats.findIndex((s) => s.human) === seatCtx.seat;
  });
  // Smooth Opening Hands, as last chosen in the lobby
  const smoothChosen = () => loadChoice(safeStorage()).smooth !== false;
  async function newGame() {
    newGameBusy = true;
    newGameError = null;
    try {
      let join: string;
      if (opusPort !== null) {
        let res: Response;
        try {
          res = await fetch(`${location.protocol}//${location.hostname}:${opusPort}/new`, { method: 'POST' });
        } catch {
          throw new Error(`Opus isn't running (nothing on port ${opusPort}): start play/opus_seat.py`);
        }
        const body = (await res.json().catch(() => ({}))) as { join?: string; error?: string };
        if (!res.ok || !body.join) throw new Error(body.error ?? `the Opus service answered ${res.status}`);
        join = body.join;
      } else {
        const info = tableInfo!;
        const g = await createGame({
          format: info.format as 'constructed' | 'commander',
          ...(info.bot_policy ? { bot_policy: info.bot_policy } : {}),
          mulligans: info.mulligans,
          ...smoothing(info.format, smoothChosen()),
          ...(m.seats[seatCtx!.seat]?.deck_id ? { same_set_as: m.seats[seatCtx!.seat].deck_id } : {}),
          ...(info.paired_bot ? { paired_bot: info.paired_bot } : {}),
        });
        join = withBase(g.join);
      }
      goJoin(join);
    } catch (e) {
      newGameError = e instanceof Error ? e.message : String(e);
      newGameBusy = false;
    }
  }
  const newGameOffer = $derived(
    newGameable
      ? { label: opusPort !== null ? 'New Game vs Opus' : 'New Game', lobby: opusPort !== null ? null : href({ kind: 'overview' }), busy: newGameBusy, error: newGameError, start: () => void newGame() }
      : null,
  );

  // A lost game's turning point, where the server looks for one.
  const lessonable = $derived(newGameable && opusPort === null && m.view?.winner !== null && m.view?.winner !== seatCtx?.seat && !m.view?.draw && lessonPolicies.includes(tableInfo?.bot_policy ?? ''));
  let lesson = $state<LessonSearch | null>(null);
  $effect(() => {
    const [t, k, ctx] = [table, m.match, seatCtx];
    if (!lessonable || k === null || ctx === null) return;
    const search = new LessonSearch((have, harder) => fetchLesson(t, k, ctx, have, harder), () => leaveLesson(t, k, ctx));
    lesson = search;
    void search.ready(() => fetchLessonTime(t, k, ctx));
    return () => { search.stop(); lesson = null; for (const s of tries.values()) s.stop(); tries = new Map(); turnsOpen = false; chances = []; counted = false; };
  });

  // Back through a lost game by turns: each turn can be searched on its own, and what was found stays while the game is on show.
  let turnsOpen = $state(false);
  let turnAt = $state(0);
  let tries = $state.raw<ReadonlyMap<number, LessonSearch>>(new Map());
  const turnList = $derived(lesson && seatCtx && m instanceof MatchState ? turnStops(m.dvr.events, seatCtx.seat) : []);
  const tried = $derived(tries.get(turnAt) ?? null);
  function tryTurn(turn: number) {
    const [t, k, ctx] = [table, m.match, seatCtx];
    if (k === null || ctx === null) return;
    let s = tries.get(turn);
    if (!s) {
      s = new LessonSearch((have, harder) => fetchLesson(t, k, ctx, have, harder, turn), () => leaveLesson(t, k, ctx, turn), { find: TRY, show: 'Show Better Line' });
      tries = new Map([...tries, [turn, s]]);
    }
    begin(s);
  }
  /** begin presses s's button; where that begins a search, the others end: there is one at a time. */
  function begin(s: LessonSearch) {
    if (s.state !== 'looking' && s.state !== 'found') {
      for (const o of [lesson, ...tries.values()]) if (o && o !== s && (o.state === 'looking' || o.state === 'paused' || o.more)) o.stop();
    }
    s.press();
  }
  /** A lesson found while another turn was on show waits for its button. */
  function showTurn(turn: number) {
    const s = tries.get(turn);
    if (s) s.open = false;
    turnAt = turn;
  }
  // The turns' win chances are counted one after another while the turns are on show; a search makes them wait.
  let chances = $state.raw<readonly TurnChance[]>([]);
  let counted = $state(false);
  $effect(() => {
    const [t, k, ctx] = [table, m.match, seatCtx];
    if (!turnsOpen || k === null || ctx === null) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let gone = false;
    const ask = async () => {
      const l = await fetchChances(t, k, ctx).catch(() => null);
      if (gone) return;
      if (l) [chances, counted] = [l.chances ?? [], !l.more && l.state !== 'failed'];
      if (!l || l.more) timer = setTimeout(() => void ask(), 1000);
    };
    void ask();
    return () => { gone = true; if (timer !== null) clearTimeout(timer); };
  });
  const TRY = 'Try to Win from Here';
  const turnOffer = $derived({ label: tried?.label ?? TRY, note: tried?.note ?? '', done: tried?.state === 'looking' ? tried.done : null, busy: tried?.busy ?? false, press: () => tryTurn(turnAt) });
  const lessonOffer = $derived(lesson ? { label: lesson.label, note: lesson.note, done: lesson.state === 'looking' ? lesson.done : null, busy: lesson.busy, press: () => { if (lesson) begin(lesson); }, back: turnList.length > 0 ? () => { showTurn(turnAt); turnsOpen = true; } : null } : null);
  /** The lesson on show: the game's turning point, or the turn's that was tried. */
  const shown = $derived(lesson?.open ? lesson : turnsOpen && tried?.open ? tried : null);

  let restartConfirming = $state(false);
  let restartBusy = $state(false);
  let restartError = $state<string | null>(null);

  // Options stays with its control in the rail. The panel is deliberately a
  // popover: its long editor scrolls inside a bounded surface instead of
  // expanding the rail or the whole table.
  // The log over the board, opened by the Log button (or a phone's menu). With a
  // visible rail the same button shows the log in the rail instead.
  let logSheet = $state(false);
  let logScroll = $state<HTMLElement | null>(null);
  function openLog(): void {
    if (railSide !== 'hidden') return toggleLog();
    logSheet = !logSheet;
    // It was not drawn while closed, so it has not followed the game: open on the latest line.
    if (logSheet) void tick().then(() => logScroll?.scrollTo({ top: logScroll.scrollHeight }));
  }
  // The hidden rail as a drawer, opened from the menu.
  let detailsOpen = $state(false);
  let railEl = $state<HTMLElement | null>(null);
  function openDetails(): void {
    // the click that opened it is still on its way to the window
    setTimeout(() => (detailsOpen = true));
  }
  function closeDetails(): void {
    detailsOpen = false;
    // focus left inside would hold the drawer open
    if (railEl?.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
  }
  let optionsOpen = $state(false);
  let optionsFromBoard = false;
  let optionsPopover = $state<HTMLDivElement | null>(null);
  // The outside-click test needs the WHOLE control (button + popover). It
  // used to share optionsPopover's binding, which the popover's own
  // bind:this took over the moment it mounted, so the opening click itself
  // bubbled to the window as "outside" and closed it again.
  let optionsRoot = $state<HTMLDivElement | null>(null);
  let optionsButton = $state<HTMLButtonElement | null>(null);
  // A keyboard close hands focus back to the Options button. A pointer close
  // takes focus off it instead: a focused button owns Space and Enter
  // (lib/hotkeys focusOwnsKey), so the next Space would reopen the panel
  // rather than pass.
  function dismissOptions(byPointer = false): void {
    if (!optionsOpen) return;
    optionsOpen = false;
    // Opened from the board, focus must not land in a hidden rail: it would hold that drawer open over the table.
    const leave = byPointer || optionsFromBoard;
    optionsFromBoard = false;
    void tick().then(() => (leave ? optionsButton?.blur() : optionsButton?.focus()));
  }
  function toggleOptions(event?: MouseEvent): void {
    // detail is 0 when Enter or Space activated the button; the hotkey
    // strip calls this with no event.
    if (optionsOpen) dismissOptions((event?.detail ?? 0) > 0);
    else optionsOpen = true;
  }
  // From the centre bar or a phone's menu: that click is outside the panel and
  // would close it again on its way to the window, so the panel waits for it.
  function openOptionsFromBoard(): void {
    const was = optionsOpen;
    setTimeout(() => {
      optionsOpen = !was;
      optionsFromBoard = optionsOpen;
    });
  }
  // Escape, or the toggle-options chord: the panel is a role=dialog, so the
  // strip's hotkey is held by the modal guard while it is open and the same
  // key closes it here instead (lib/hotkeys closesOptionsPanel).
  function closeOptions(event: KeyboardEvent): void {
    if (event.key === 'Escape' && logSheet) {
      event.preventDefault();
      logSheet = false;
      return;
    }
    if (event.key === 'Escape' && detailsOpen && !optionsOpen) {
      event.preventDefault();
      closeDetails();
      return;
    }
    if (event.key === 'Escape' || (optionsOpen && closesOptionsPanel(event, keymapStore.current, keymapStore.capturing))) {
      event.preventDefault();
      dismissOptions();
    }
  }
  function closeOptionsOutside(event: MouseEvent): void {
    if (detailsOpen && railEl && clickedOutside(event, railEl)) closeDetails();
    if (optionsOpen && optionsRoot && clickedOutside(event, optionsRoot)) dismissOptions(true);
  }
  $effect(() => {
    if (optionsOpen) void tick().then(() => optionsPopover?.focus());
  });

  async function restart() {
    if (tableInfo === null) return;
    restartBusy = true;
    restartError = null;
    try {
      // The human may occupy either seat on a hosted table; preserve deck
      // roles rather than assuming createGame's usual seat-0 assignment.
      const { humanDeck, botDeck } = rematchDecks(m.seats, seatCtx!.seat);
      const join = await startRematch(
        tableInfo.format as 'constructed' | 'commander',
        humanDeck,
        botDeck,
        tableInfo.bot_policy,
        tableInfo.mulligans,
        tableInfo.paired_bot,
        smoothChosen(),
      );
      goJoin(join);
    } catch (e) {
      restartError = e instanceof Error ? e.message : String(e);
      restartConfirming = false;
      restartBusy = false;
    }
  }
  // The log show/hide control lives in the OPTIONS drop
  // (PlaySettingsPanel's Layout section) for ordinary seated play. The drop is
  // mounted only while BoardStage's controls are live, so the rail's
  // LOGS toggle must survive in exactly the states where the drop does not exist
  // (spectator, mulligan round, game over, the finished /m/:match replay) — a
  // spectator whose saved preference is "hidden" could otherwise never get the
  // log back. Reachability is DEFINED AS `controlsLive`, so the rail's
  // toggle and the drop's switch can never both be absent. Keep the controls
  // object stable during teardown: child prop getters may re-read it mid-flush.
  const controls = $derived(
    panel && seatCtx && m.match !== null && m.view !== null
      ? { state: panel, ctx: panelCtx ?? seatCtx, table, match: m.match, onToggleOptions: toggleOptions }
      : null,
  );
  const controlsLive = $derived(controls !== null && !finished && mulligan === null && !m.view?.over);
  const optionsReachable = $derived(controlsLive);

  // A route can become non-interactive while the popover is open (game over,
  // mulligan, or a seat change). Do not leave an orphaned floating panel.
  $effect(() => {
    if (!optionsReachable) optionsOpen = false;
  });
  // The empty-answer safety net (the Squadron Hawk fail-to-find soft-lock):
  // a decision for THIS seat that carries no options is one no picker can
  // render, so the Pending tray names it — and, when the empty answer is
  // legal (Min 0), carries a Continue that submits it through the seat
  // panel's ordinary posting path (SeatPanelState.continueEmpty). The engine
  // resolves every such shape silently since the empty-choose fix, so a live
  // server should never hold one; the tray entry is belt-and-braces (an older
  // server, a new engine shape) so a pending decision for this seat is never
  // invisible. A spectator has no seat and no answerable decision: the rail's
  // own decision line already names who is being asked.
  const stuck = $derived(seated ? stuckDecision(m.view?.decision ?? null) : null);
  const onContinue = $derived(
    panel !== null && stuck !== null && stuck.answerable ? () => panel.continueEmpty() : null,
  );
  // A direct card action can hand the server a first-stage choice and receive
  // a second decision for the same object (Underground Sea's activate -> Add
  // U / Add B flow; a multi-ability mana source's stage-1 ability pick -> its
  // stage-2 colour wheel; a Treasure's activate -> its colour
  // ask). The expectation is ARMED by SeatPanelState
  // itself, on the accepted hand post -- this route no longer owns that
  // write, because the tile path (boardOptions.post) and the seat panel's own
  // option buttons (SeatPanel.svelte's onclick -> panel.click) both post
  // through panel.click, and only one of them used to arm. Remember only that
  // one network continuation: the picker itself is unmounted while the posted
  // decision is hidden, so it cannot carry open state across the round trip.
  // The effect is the one decoder of the expectation -- resolveCardFollowUp
  // opens the picker only when the next decision really carries 2-6 options
  // on the expected object, and disarms otherwise.
  //
  // The panel hands each arm to expectedCardFollowUp through its
  // onFollowUpArm callback (wired where the panel is built). The effect reads
  // only this route's own state -- never the panel -- so its dependencies are
  // the decision and the mirror: an arm that lands AFTER SSE already
  // delivered the follow-up still retriggers it (a fresh object each arm),
  // and no reactive edge reaches the panel's derived UI graph (the null-ctx
  // hang).
  let expectedCardFollowUp = $state<{ seq: number; obj: number } | null>(null);
  let autoOpenCardDecision = $state<{ seq: number; obj: number } | null>(null);
  $effect(() => {
    const d = m.view?.decision ?? null;
    const expected = expectedCardFollowUp;
    if (d === null || expected === null || d.seq === expected.seq) return;
    autoOpenCardDecision = resolveCardFollowUp(expected, d);
    expectedCardFollowUp = null;
  });

  // The board's card-options index: the pending decision grouped by
  // the object each option concerns. For a seated view this is exactly the
  // decision the seat must answer now — the same decision the seat panel
  // surfaces (SeatPanelState.active), so the board and the panel can never
  // disagree about what this seat is being asked, and both drop it once
  // answered. A spectator has no seat panel and no pending decision, and a
  // seat that has nothing pending gets null — in both cases no tile is
  // marked and no tile carries a menu. Building it once here, from the
  // active decision, is what makes one index serve both 'cards with valid
  // options' and 'valid targets' (the client only regroups options
  // the server already sent, and posts each one by its own index).
  // Board blocking: click an attacker, then your blocker (either order). The
  // armed state lives in combatBoard so every tile can read its own badge;
  // picks go through panel.click exactly like the dock's rows.
  $effect(() => {
    const d = seated && panel !== null ? panel.active : null;
    if (d !== null && d.kind === 'attackers' && panel !== null) {
      const p = panel;
      combatBoard.handler = (obj: number) => {
        const index = attackClick(d, p.picked, obj);
        if (index === null) return false;
        p.click(index);
        return true;
      };
      if (combatBoard.tags.size > 0) combatBoard.tags = new Map();
      return;
    }
    if (d === null || d.kind !== 'blockers' || m.view === null) {
      combatBoard.handler = null;
      // Declared blocks keep their letters until combat (or the game) ends.
      const declared = m.view === null || m.view.over ? new Map() : declaredCombatTags(m.view);
      untrack(() => {
        if (combatBoard.seq !== null) combatBoard.reset();
        if (declared.size > 0 || combatBoard.tags.size > 0) combatBoard.tags = declared;
      });
      return;
    }
    if (combatBoard.seq !== d.seq) combatBoard.reset(d.seq);
    const p = panel!;
    combatBoard.handler = (obj: number) => {
      const act = blockClick(d, p.picked, { attacker: combatBoard.attacker, blocker: combatBoard.blocker }, obj);
      if (act === null) return false;
      if (act.kind === 'arm-attacker') { combatBoard.attacker = act.id; combatBoard.blocker = null; }
      else if (act.kind === 'arm-blocker') { combatBoard.blocker = act.id; combatBoard.attacker = null; }
      else if (act.kind === 'disarm') { combatBoard.attacker = null; combatBoard.blocker = null; }
      else {
        p.click(act.index);
        combatBoard.blocker = null;
        if (act.keep === 'none') combatBoard.attacker = null;
      }
      return true;
    };
    combatBoard.tags = combatTags(d, m.view, p.picked, { attacker: combatBoard.attacker, blocker: combatBoard.blocker });
  });

  // Lands tapped by a click (lib/landtaps), and the ring round what auto-pay
  // would still tap while a cast is paid for by hand.
  $effect(() => {
    const p = panel;
    const d = seated && p?.tapsByClick ? p.active : null;
    if (d === null || p === null) return;
    untrack(() => landTaps.install(d, (index) => p.click(index)));
    autoPayPreview.rest = new Set(d.mana_payment?.autofill ?? []);
    return () => {
      untrack(() => landTaps.clear());
      autoPayPreview.rest = new Set();
    };
  });

  const handPayments = $derived(castableActions(panel?.active ?? null, panel?.autoManaAvailable ?? false, panel?.autoPayMana ?? false));
  const offHand = $derived(seated && ownPlayer ? offHandPlays(m.view, ownPlayer.seat, panel?.active ?? null, handPayments) : []);
  $effect(() => {
    showAsking(seated ? (panel?.active ?? null) : null);
    return () => showAsking(null);
  });
  const boardOptions = $derived.by((): CardOptions | null => {
    if (!seated || panel === null) return null;
    const d = panel.active;
    if (d === null) return null;
    const byObj = optionsByObj(d);
    // Auto Mana owns mana activations while it is enabled.  Do not leave a
    // manual tap badge on a source: that made the setting look ineffective
    // and let a player spend the source outside the offered payment plan.
    // This is presentation-only filtering; the server remains authoritative.
    // The taps stay whenever a play the window can reach needs them -- a
    // non-cast action or a cast no plan pays, including one offered only
    // once the mana floats -- and a costly activation (Lion's Eye Diamond, a
    // Treasure) is a play of its own, never hidden. WHEN and WHICH are the
    // one shared rule the option list and the hot strip read too
    // (lib/manualmana.ts).
    if (!panel.tapsByClick && manualManaHidden(d, m.view, seatCtx?.seat, panel.hidesManualMana)) {
      for (const [obj, offered] of byObj) {
        const visible = offered.filter((option) => !isPlainManualTap(option));
        if (visible.length === 0) byObj.delete(obj);
        else if (visible.length !== offered.length) byObj.set(obj, visible);
      }
    }
    // On a server whose lands are tapped by a click, their taps are off the
    // tiles until one is clicked that makes several kinds of mana: that one
    // opens its picker.
    if (panel.tapsByClick) {
      for (const [obj, offered] of byObj) {
        if (obj === landTaps.choosing) continue;
        const visible = offered.filter((option) => option.kind !== 'mana' && !isPlainManualTap(option));
        if (visible.length === 0) byObj.delete(obj);
        else if (visible.length !== offered.length) byObj.set(obj, visible);
      }
    }
    // A pay-first election's source tile carries one pay route, the same
    // one the option list draws (manualmana.paymentRouteHidden).
    for (const [obj, offered] of byObj) {
      const visible = offered.filter((option) => !paymentRouteHidden(d, option, panel.autoPayMana));
      if (visible.length !== offered.length) byObj.set(obj, visible);
    }
    return {
      source: d.source,
      byObj,
      byPlayer: optionsByPlayer(d),
      picked: [...panel.picked],
      tone: toneOf(d),
      targeting: overTargets(d),
      elsewhere: new Map(offHand.map((play) => [play.card.id, play.zone])),
      autoOpenObj: landTaps.choosing ?? (autoOpenCardDecision?.seq === d.seq ? autoOpenCardDecision.obj : undefined),
      // Float-gated actions from the seat's own potential_actions, regrouped
      // onto their tiles (including eligible casts not live or plan-backed,
      // from the hand and from the cards the fan shows beside it).
      later: laterByObj(d, ownPlayer?.potential_actions, [...(ownPlayer?.hand ?? []), ...offHand.map((play) => play.card)].map((card) => card.id)),
      post: (index: number, _expectFollowUp = false, holdPriority = false) => {
        // The tile path shares the arm site with the panel: panel.click arms
        // the card-follow-up expectation itself, so this route no longer
        // writes it. The expectFollowUp flag stays on the signature because
        // every tile affordance speaks it (cardoptions.CardOptions.post) --
        // the CONTRACT that a card-anchored post may hand back a follow-up --
        // even though the arm now rides the click, not the flag.
        autoOpenCardDecision = null;
        panel.click(index, { holdPriority });
      },
    };
  });

  // The paired bot's "you differed" notes are this seat's alone and outlast the
  // seat panel, so the log keeps them through the end of the game and a reload.
  let differedNotes = $state<AutoPassLog[]>([]);
  $effect(() => {
    const k = m.match;
    let notes: AutoPassLog[] = [];
    if (seatCtx !== null && k !== null && !seatCtx.transport) {
      for (const n of loadDifferedNotes(table, k, seatCtx.seat)) notes = pushTaggedNote(notes, n.text, n.turn, 'bot');
    }
    differedNotes = notes;
  });
  function noteDiffered(text: string) {
    if (seatCtx === null || m.match === null) return;
    differedNotes = pushTaggedNote(differedNotes, text, m.view?.turn ?? 0, 'bot');
    saveDifferedNotes(table, m.match, seatCtx.seat, differedNotes);
  }
  const logNotes = $derived([...(panel?.autoLog ?? []), ...differedNotes].sort((a, b) => a.id - b.id));

  // The colour-coded log: the same name/colour resolution SeatTable's
  // rows use (seats[seat].name falling back to the wire's own player name),
  // off whichever view is currently on screen. Guarded for the pre-snapshot
  // instant when m.view is still null — the template only mounts Transcript
  // once m.view is truthy, but this $derived is read at module scope, not
  // inside that block, so it has to handle null itself.
  // The result takes the table's middle, where a phone draws whatever was left on the stack.
  // The opponent's latest play stands on the board while a pass waits for it to be read; the stack's own panel makes room.
  const beating = $derived(controlsLive && (panel?.beat?.plays.length ?? 0) + (panel?.beat?.lands.length ?? 0) > 0);
  const plays = liveSeated && seatCtx !== null ? new RecentPlays(seatCtx.seat) : null;
  $effect(() => (plays ? m.onModel((e) => plays.see(e)) : undefined));
  $effect.pre(() => { if (panel && plays) panel.recent = () => plays.list; });

  const resultUp = $derived(seated && (m.view?.over === true || stopped));

  // At a table of two, you and the opponent wear the board's own two colours.
  const logColour = (s: number): string =>
    liveSeated && m.view?.players.length === 2 ? `var(--turn-${s === seatCtx?.seat ? 'yours' : 'theirs'})` : m.seats[s]?.colour || seatColour(s, m.seats);
  const logIdentities = $derived(
    m.view ? seatRows(m.view, m.seats).map((r) => ({ name: r.name, colour: logColour(r.seat) })) : [],
  );

  // Colour each card name in the log by the colour of the seat
  // that OWNS it — the same colour that seat's name renders in — resolved by
  // the card's object id. The described line carries the id (and the name)
  // but not the owner's colour, so it is looked up from the current view's
  // cards (every visible zone, via everyVisibleCard — which defends the
  // public-spectator null hand) by id -> owner -> that seat's colour. An id
  // absent from the view (a card that has left every visible zone) resolves
  // null and renders uncoloured. Rebuilt each render.
  //
  // The SAME flattened list is handed to the transcript as `cards` so a
  // card-name hover can resolve its id to a CardView for the detail panel —
  // one flatten, two consumers.
  const logCards = $derived(m.view ? everyVisibleCard(m.view.players) : []);
  const logCardColour = $derived(
    m.view
      ? buildCardOwnerColour(
          logCards,
          logColour,
        )
      : null,
  );

  /**
   * applyReplayQuery positions a finished replay from its URL: ?seq= (or
   * ?event=), ?intent= (the board with that intent pending, as `repro -at N`
   * prints it), or ?turn= (the "Turn N" the board shows); plus
   * ?unit=, ?speed= and ?play=1.
   */
  function applyReplayQuery(fm: MatchState) {
    if (fm.match === null || fm.loadError) return;
    const q = parseReplayQuery(location.search);
    if (q.unit) replayUnit = q.unit;
    if (q.speed) replaySpeed = q.speed;
    const seq = resolveStart(q, fm.dvr, fm.seats.length);
    if (seq !== null) fm.dispatch({ type: 'scrub', seq });
    if (q.play) replayPlaying = true;
    urlSynced = true;
  }

  // A finished replay keeps its position in the URL (replaceState, no history
  // entry per step), so a copied link reopens at the same event.
  $effect(() => {
    if (!finished || !urlSynced) return;
    const cursor = m.dvr.cursor;
    const unit = replayUnit;
    const speed = replaySpeed;
    const t = setTimeout(() => {
      const next = location.pathname + replaySearch(location.search, cursor, unit, speed) + location.hash;
      if (next !== location.pathname + location.search + location.hash) history.replaceState(history.state, '', next);
    }, 250);
    return () => clearTimeout(t);
  });

  onMount(() => {
    if (match !== null) {
      if (m instanceof MatchState) {
        const fm = m;
        void fm.loadFinished(match).then(() => applyReplayQuery(fm));
      }
      // A finished match opened directly has no table listing yet (no
      // overview visited, no stream); read it once so the review bit is
      // known.
      if (tableInfo === null) tables.load().catch(() => {});
      return;
    }
    let closed = false;
    let offNative: (() => void) | null = null;
    const native = (nm: MatchState) => {
      activeWire.current = 'native';
      const off = session.stream.onFrame((f) => {
        // MatchState owns the board/DVR half of rewind; the panel owns pending
        // posts and timers. A reconnect represents a rewind as a shorter
        // snapshot, so use MatchState's classification rather than only the
        // wire frame name. This all runs in one synchronous stream callback,
        // before Svelte can expose the restored lower sequence to the panel.
        if (nm.apply(f)) panelCache?.state.rewind();
      });
      void session.focus(table);
      const t = tables.list.find((x) => x.info.id === table);
      if (t) nm.seats = t.seats;
      offNative = () => {
        off();
        void session.unfocus(table);
      };
    };
    if (wire) {
      activeWire.current = wire.protocol;
      wire.onRewind = () => panelCache?.state.rewind();
      void wire.start().then((r) => {
        if (r.ok || closed) return;
        wire.close();
        activeWire.outOfScope = r.quiet === true;
        if (!r.quiet) wireFallback = `${r.reason} — playing over Native.`;
        const nm = new MatchState(table, seatCtx ?? undefined);
        m = nm;
        native(nm);
      });
    } else if (m instanceof MatchState) native(m);
    return () => {
      closed = true;
      wire?.close();
      offNative?.();
    };
  });
  // The log visibility loads where storage exists (onMount, never SSR), the
  // same discipline as stops. An absent/corrupt value (null) leaves the
  // view-specific default in place.
  onMount(() => {
    const saved = loadLogShown(safeStorage(), table, logScope);
    if (saved !== null) logChoice = saved;
  });
</script>

<!-- A new game is a new page load, which runs no effect's cleanup: the search has to be stopped here,
     and New Game made ready for a page the browser brings back. -->
<svelte:window onkeydown={closeOptions} onclick={closeOptionsOutside} onpagehide={() => { lesson?.stop(); for (const s of tries.values()) s.stop(); newGameBusy = false; }} />

<!-- A draft-event series game (join link carries &event=) overlays the
     between-games panel; it renders nothing for any other table. -->
{#if liveSeated}<TableEventOverlay {table} />{/if}

{#if idle}
  <main class="matches-page">
    <MatchList {table} />
  </main>
{:else}
  <main class="table rail-{railSide}{partner.where === 'main' ? '' : ` partner-${partner.where} partner-${partner.side}`}" style={tableStyle} class:log-hidden={!showLog} class:handheld={form.compact} class:with-transport={!seated && !!m.view}>
    <!-- Motion overlay: renders nothing here; it plays
         the client model's transitions in a fixed layer on <body>. Mounted
         outside the view guard so a match change does not remount it. -->
    {#key m}<MotionLayer source={m} viewerSeat={seated ? (seatCtx?.seat ?? null) : null} />{/key}
    {#if stopped && (!seated || !m.view || m.view.over)}<div class="halted">The engine can't finish this game. No result.</div>{/if}
    {#if wireNotice}<WireNotice text={wireNotice} onDismiss={dismissWireNotice} />{/if}
    {#if shown?.lines && seatCtx}
      <div class="lesson-layer"><LessonView lesson={shown.lines} more={shown.more} seats={m.seats} seat={seatCtx.seat} onDone={() => { if (shown) shown.open = false; }} /></div>
    {:else if turnsOpen && turnList.length > 0 && seatCtx && m instanceof MatchState}
      <div class="lesson-layer"><TurnBack stops={turnList} {chances} {counted} from={turnAt} load={(seq) => (m as MatchState).viewAt(seq)} seats={m.seats} seat={seatCtx.seat} offer={turnOffer} onTurn={showTurn} onDone={() => { turnsOpen = false; }} /></div>
    {:else if m.view}
      <section class="board">
        <!-- The table clock is the board's full-width centre lane, ringed by
             the ACTIVE seat's one established identity colour. BoardStage
             reserves that lane in the seat geometry, so no card row continues
             beneath the band. It remains display-only for spectators and owns
             the same stop set/callback for a live seat. -->
        <BoardStage
          view={m.view}
          seats={m.seats}
          options={boardOptions}
          seat={panel ? seatCtx?.seat ?? null : null}
          stops={panel ? panel.stops : null}
          onToggle={panel ? (step, side) => panel.toggleStop(step, side) : null}
          mulligan={mulligan !== null}
          {controls}
          {controlsLive}
          onOpenFlow={optionsReachable ? openOptionsFromBoard : null}
          onOpenLog={openLog}
          onOpenDetails={railSide === 'hidden' && !form.compact ? openDetails : null}
          stack={inlineStack}
          hand={seated && seatCtx && ownPlayer ? handFan : null}
        />
        <!-- The last resolved card's artwork lives in the rail's stack
             section: Rail renders ResolvedCard
             from the same m.dvr.events it already receives, and the old
             RecentStrip board overlay — absolutely positioned over the
             board's bottom centre, a patchwork of two earlier complaints
             about the same element — is deleted. -->
        <!-- `finished` is the /t/:table/m/:match route: loadFinished paints a
             FROZEN replay of an already-played match, with no stream and no
             session.focus, so view.decision is whatever was pending at that
             point in history and never advances. A seat panel there offers
             buttons that post a long-stale seq, the server rejects every one,
             and the page looks hung while the live game waits elsewhere --
             which is exactly what happened the first time this was played.
             A seat acts only on the live table route. -->
        {#if railSide === 'hidden'}
          {#if form.value !== 'short' && !resultUp && !beating}<FloatingStack inline={form.compact} view={m.view} options={boardOptions} yields={panel?.yields ?? null} onYield={panel ? (key) => panel.addYield(key) : null} viewerSeat={seated ? (seatCtx?.seat ?? null) : null} />{/if}
          {#if seated && seatCtx && !finished && mulligan === null && !m.view.over && !stopped}
            {#if plays}<RecentPlaysChip {plays} quiet={beating} />{/if}
          {/if}
        {/if}
        {#if beating && panel && seatCtx}<PlayBeat view={m.view} logic={panel} recent={plays?.list ?? []} viewerSeat={seatCtx.seat} inline={form.compact} />{/if}
        {#if seated && seatCtx && m.match !== null && !finished && (mulligan !== null || m.view.over || stopped)}
          {#key m.match}
            <SeatPanel view={m.view} seats={m.seats} ctx={panelCtx ?? seatCtx} table={table} match={m.match} state={panel} newGame={newGameOffer} lesson={lessonOffer} {stopped} causes={m.view.over ? lossCauses(m.dvr.events) : {}} taken={mulligan !== null ? mulligansTaken(m.dvr.events, seatCtx.seat) : 0} />
          {/key}
        {/if}
      </section>
      {#if !seated}
        <!-- The DVR transport sits under the board, across its full width,
             for every unseated view (finished replay and live spectator). It
             used to live inside the rail's log section, which put it in the
             right pane once the v3 layout moved the log into the rail. -->
        <div class="transport-row">
          <ReplayTransport dvr={m.dvr} onAction={(a) => m.dispatch(a)} {finished} seats={m.seats} marks={reviewMarks}
            decisionStops={reviewStops} bind:skipPasses={replaySkipPasses}
            bind:unit={replayUnit} bind:speed={replaySpeed} bind:playing={replayPlaying} />
        </div>
      {/if}
      {#snippet handFan(fit: HandFit)}
        <!-- The seated player's own hand, in the hand row the
             layout sizes from its row unit. The hand gets the same
             card-options index the board does (one mechanism, one index, one
             post path). -->
        {#if ownPlayer}
          <HandFan player={ownPlayer} {...fit} options={boardOptions} {offHand} paymentActions={handPayments} autoPay={panel?.autoPayMana ?? false} onCastPayment={(action, holdPriority) => panel?.castAction(action, holdPriority)} />
        {/if}
      {/snippet}
      {#snippet inlineStack()}
        {#if m.view && !resultUp && !beating}<FloatingStack inline view={m.view} options={boardOptions} yields={panel?.yields ?? null} onYield={panel ? (key) => panel.addYield(key) : null} viewerSeat={seated ? (seatCtx?.seat ?? null) : null} />{/if}
      {/snippet}
      {#snippet pairedPanel()}
        {#if pairedEligible && seatCtx && m.match !== null}
          <PairedBotPanel {table} match={m.match} ctx={seatCtx} status={pairedOffer} decision={m.view?.decision ? namedDecision(m.view.decision, m.view) : null} answered={panel?.answered ?? null} onDiffered={noteDiffered} />
        {/if}
      {/snippet}
      <!-- The paired bot's own rail, when the table offers one and the layout
           profile does not keep it in the main rail (lib/partnerrail). It comes
           before the main rail in the DOM, so tabbing reaches the panel after
           the board and before the main rail, near where it sat at the rail's
           top. Crossing the narrow width moves it, which remounts it. -->
      {#if partner.where !== 'main'}
        <aside class="partner" aria-label="Paired bot rail" data-partner-rail={partner.side} data-partner-mode={partner.where}>
          {@render pairedPanel()}
          {#if partner.where === 'column'}
            <RailResizer side={partner.side} name="Paired bot" min={PARTNER_MIN} max={PARTNER_MAX} width={partnerWidth} onDrag={(width) => (partnerPreview = width)} onWidth={(width) => layoutStore.setPartnerWidth(width)} onReset={() => layoutStore.resetPartnerWidth()} />
          {/if}
        </aside>
      {/if}
      <aside class="rail" class:open={detailsOpen && railSide === 'hidden'} data-rail-side={railSide} bind:this={railEl}>
        {#if detailsOpen && railSide === 'hidden'}
          <header class="sheet-head"><h2>Details</h2><button type="button" aria-label="Close the details" data-details-close onclick={closeDetails}>✕</button></header>
        {/if}
        <!-- The prompt dock's mount point: the
             decision prompt docks at the top of the rail, next to the stack
             it concerns, unless the layout profile floats it
             (layoutStore.prompt, which PromptDock reads). ONE dock: priority
             stays with the ACTIONS / primary action button. -->
        {#if promptPlacement !== 'dock-bottom'}
          <PromptRailSlot placement="dock" clearFeedback={railSide !== 'left'}>
            {#if panel && seatCtx && controlsLive && m.view}<PromptDock view={m.view} logic={panel} seat={seatCtx.seat} />{/if}
          </PromptRailSlot>
        {/if}
        {#if reviewMatch !== null}
          <DecisionPanel {table} match={reviewMatch} seats={m.seats} cursor={m.dvr.cursor} onScrub={reviewScrub} bind:entries={reviewEntries} />
        {/if}
        {#if partner.where === 'main'}
          {@render pairedPanel()}
        {/if}
        <div class="rail-main">
        <!-- While the OPTIONS drop is reachable the log
             switch lives there, so the rail renders no second control (its
             own {#if onToggleLog} hides the row's button when the prop is
             null). The drop is NOT mounted for a spectator, the mulligan
             round, a game-over board or the finished replay — exactly the
             states where the rail keeps its toggle. -->
        <Rail
          view={m.view}
          seats={m.seats}
          decision={seated ? null : m.decision}
          {stuck}
          {onContinue}
          emphasizeTop={seated}
          events={railEvents(m.dvr)}
          showLog={showLog}
          onToggleLog={optionsReachable ? null : toggleLog}
          yields={panel?.yields ?? null}
          onYield={panel ? (key) => panel.addYield(key) : null}
          viewerSeat={seated ? (seatCtx?.seat ?? null) : null}
          options={boardOptions}
        >
          {#snippet logbar()}
            {#if restartable}
              <RestartControl
                confirming={restartConfirming}
                busy={restartBusy}
                onArm={() => { restartConfirming = true; restartError = null; }}
                onConfirm={() => void restart()}
              />
              {#if restartError}
                <span class="restart-error" role="alert">{restartError}</span>
              {/if}
            {/if}
            {#if panel && optionsReachable}
              <div class="rail-options" bind:this={optionsRoot} data-rail-options>
                <button
                  type="button"
                  class="rail-options__button"
                  aria-haspopup="dialog"
                  aria-expanded={optionsOpen}
                  aria-controls="play-options-popover"
                  bind:this={optionsButton}
                  onclick={toggleOptions}
                >
                  Options
                </button>
                {#if optionsOpen}
                  <div id="play-options-popover" class="rail-options__popover" role="dialog" aria-label="Play options" aria-modal="false" tabindex="-1" bind:this={optionsPopover}>
                    {#if railSide === 'hidden'}
                      <header class="sheet-head"><h2>Options</h2><button type="button" aria-label="Close options" onclick={() => dismissOptions(true)}>✕</button></header>
                    {/if}
                    <div class="rail-options__body">
                      <PlaySettingsPanel state={panel} {showLog} onToggleLog={toggleLog} />
                    </div>
                  </div>
                {/if}
              </div>
            {/if}
          {/snippet}
        </Rail>
        </div>
        <!-- The log lives in the rail beneath the stack (the v3 layout),
             shown or hidden by the per-table choice or the layout profile. -->
        <section class="transcript" class:hidden={!showLog && !logSheet} class:sheet={logSheet} aria-label="Game log">
          {#if logSheet}
            <header class="sheet-head"><h2>Game log</h2><button type="button" aria-label="Close the log" data-log-close onclick={() => (logSheet = false)}>✕</button></header>
          {/if}
          <div class="log" bind:this={logScroll}><Transcript dvr={m.dvr} identities={logIdentities} cardColour={logCardColour} cards={logCards} notes={logNotes} foldPasses={liveSeated} onSeek={seated ? () => {} : (seq) => m.dispatch({ type: 'scrub', seq })} /></div>
        </section>
        {#if promptPlacement === 'dock-bottom'}
          <PromptRailSlot placement="dock-bottom" clearFeedback={railSide !== 'left'}>
            {#if panel && seatCtx && controlsLive && m.view}<PromptDock view={m.view} logic={panel} seat={seatCtx.seat} />{/if}
          </PromptRailSlot>
        {/if}
        {#if railSide !== 'hidden'}
          <RailResizer side={railSide} width={railWidth} onDrag={(width) => (railPreview = width)} onWidth={(width) => layoutStore.setRailWidth(width)} onReset={() => layoutStore.resetRailWidth(m.seats.length)} />
        {/if}
      </aside>
      <ViewHotkeys view={m.view} onToggleLog={toggleLog} />
      <!-- The hotkey-suppression cue for a view with no seat strip: a
           spectator (and a seated player during the mulligan round or after
           the game), who still presses Space on a focused control. The strip
           owns its own cue while controlsLive, so the two never both mount. -->
      {#if !controlsLive}
        <HotkeyHint />
      {/if}
      {#if layoutStore.drawerOpen}
        <LayoutDrawer />
      {/if}
      <!-- The one arrows overlay lives HERE, at the
           table root, not inside the felt subtree. section.board clips its
           own content (overflow: hidden bounds the felt/cards), so an overlay
           mounted under it cannot draw a line that reaches the stack rail —
           which is why every stack-to-stack target arrow (a counterspell's
           arrow to the spell beneath it) was computed but invisible. Hosted
           by the table root the overlay's box contains both endpoints, and
           .table below is its positioned containing block. Still
           pointer-events: none; arrowsFor/previewArrowsFor are unchanged. -->
      <!-- The table's ONE pile modal. The rail's pile
           buttons and the identity bar's graveyard/exile icons open it
           through the shared pileOpener store; PileHost renders the single
           instance and hands it boardOptions, so pile cards are actionable
           exactly where the cards are (tone ring, badge, menu — each item
           posting the option's own wire index). -->
      <PileHost view={m.view} seats={m.seats} options={boardOptions} />
      {#if !m.view.over}<Arrows view={m.view} options={boardOptions} />{/if}
    {:else if finished && m.loadError}
      <div class="load-error">
        <p>Match {match} isn't available on {table} ({m.loadError}).</p>
        <a href={href({ kind: 'table', table })} onclick={(e) => { e.preventDefault(); navigate({ kind: 'table', table }); }}>Back to {table}</a>
      </div>
    {:else if finished}
      <p class="waiting">Loading match {match}…</p>
    {:else}
      <div class="idle-inline">
        <p class="waiting">Waiting for {table}…</p>
        <MatchList {table} />
      </div>
    {/if}
  </main>
{/if}

<style>
  .lesson-layer { position: fixed; inset: 0; }
  /*
   * Two registers on one grid. The board is felt — warm, dark, card art
   * dominant, chrome absent. The rail is instrument — cooler, denser, hairline
   * structure. The temperature difference between them is the seam, and the
   * seam is the identity (design plan).
   *
   * The transcript spans the full width beneath both, because the log is the
   * one thing that describes the whole table rather than either half of it.
   */
  .matches-page {
    min-height: 100vh;
  }
  .table {
    display: grid;
    /* The overlay's containing block: Arrows mounts here
       and positions itself absolute/inset 0 against this box, so its
       coordinates are measured over the whole table — felt and rail both. */
    position: relative;
    /* The rail's floor is what its content measures:
       the seat summary is one text-line tall and its register — the life
       pill, the four one-line zone counts and the row's own chrome — measures
       ~141px (SeatTable.svelte.test.ts's geometry harness). That now sits
       just under the old binding constraint, the stack tile's 144px art
       column, instead of well under it; both clear 176px. The rail's saved
       viewport fraction drives the width, with a compact lower bound on
       narrow screens so the splitter remains usable. */
    grid-template-columns: minmax(0, 1fr) minmax(min(15rem, var(--rail-width)), var(--rail-width));
    grid-template-rows: minmax(0, 1fr);
    height: 100vh;
    height: 100dvh;
    background: var(--felt);
  }
  /* The rail's side is the layout profile's (panels.rail). Left swaps the
     columns; hidden turns the rail into a drawer that slides in from the
     menu or on focus (and while the Options popover it hosts is open), so the
     stack and the options are never out of reach. */
  .table.rail-left {
    grid-template-columns: minmax(min(15rem, var(--rail-width)), var(--rail-width)) minmax(0, 1fr);
  }
  .table.rail-left .rail {
    grid-column: 1;
    grid-row: 1;
    border-left: 0;
    border-right: 1px solid var(--edge-inst);
  }
  .table.rail-left .board {
    grid-column: 2;
    grid-row: 1;
  }
  .table.rail-hidden {
    grid-template-columns: minmax(0, 1fr);
    /* The parked drawer sits past the right edge; without this clip the page
       is that much wider, and the browser scrolled it sideways (half the
       board off screen) when a control in the drawer changed. The partner drawer clips the same way. */
    overflow-x: clip;
  }
  .table.rail-hidden .rail {
    position: absolute;
    top: 0;
    bottom: 0;
    z-index: 30;
    width: min(22rem, 85vw);
    /* Slid off with a negative offset, not a transform: a transform would
       make the drawer the containing block of the prompt dock's fixed
       near-table and floating placements, which live inside it. */
    right: calc(-1 * min(22rem, 85vw));
    transition: right 0.15s ease-out;
  }
  /* The menu has it (TableMenu); it is only ever pressed from there. */
  :global(body:has(main.table) .feedback-badge) { visibility: hidden; }
  /* The drawer opens from the menu, on keyboard focus -- but not for a
     near-table or floating prompt or the options, which are its DOM children
     but sit on the board -- and whenever a prompt docks in it. */
  .table.rail-hidden .rail.open,
  .table.rail-hidden .rail:focus-within:not(:has(:global(.prompt-dock.table:focus-within), :global(.prompt-dock.floating:focus-within), .rail-options__popover:focus-within)),
  .table.rail-hidden .rail:has(:global(.prompt-dock.rail), :global(.prompt-dock.rail-bottom)) {
    box-shadow: -10px 0 28px rgb(0 0 0 / 0.4);
    right: 0;
  }
  /* A phone: no drawer. The rail stays parked and its
     parts (a docked prompt, the options, the log) come up as sheets. */
  .table.handheld .rail,
  .table.handheld .rail:focus-within {
    right: calc(-1 * min(22rem, 85vw)) !important;
    transition: none;
  }
  .table.handheld :global(.centre-strip) { padding-right: 6px; }
  /* With the rail hidden the options stand on the board by themselves. */
  .table.rail-hidden .rail-options__popover {
    position: fixed;
    inset: 1rem 1rem auto auto;
    z-index: 60;
    max-height: calc(100vh - 2rem);
    border-radius: var(--radius-panel);
  }
  .table.handheld .rail-options__popover {
    position: fixed;
    inset: 12% 0 0 0;
    z-index: 60;
    width: auto;
    max-height: none;
    border-radius: 14px 14px 0 0;
  }
  :global(html[data-form='short']) .table.handheld .rail-options__popover {
    inset: 0 0 0 auto;
    width: min(25rem, 62vw);
    border-radius: var(--radius-panel) 0 0 var(--radius-panel);
  }
  /* The paired bot's own rail (lib/partnerrail), on the side away from the
     main rail. As a column it gets its own width variable and the board keeps
     minmax(0, 1fr) between the two rails; both rails are fractions of the
     table's width with ceilings that leave the board at least 30% of it, so
     the page never scrolls sideways. Only a live seat has a paired bot, and a
     live seat has no transport row, so these columns span the one row. */
  .table.partner-column.partner-left {
    grid-template-columns: minmax(min(15rem, var(--partner-width)), var(--partner-width)) minmax(0, 1fr) minmax(min(15rem, var(--rail-width)), var(--rail-width));
  }
  .table.partner-column.partner-left.rail-hidden {
    grid-template-columns: minmax(min(15rem, var(--partner-width)), var(--partner-width)) minmax(0, 1fr);
  }
  .table.partner-column.partner-left .partner {
    grid-column: 1;
    grid-row: 1 / -1;
  }
  .table.partner-column.partner-left .board {
    grid-column: 2;
    grid-row: 1;
  }
  .table.partner-column.partner-left:not(.rail-hidden) .rail {
    grid-column: 3;
    grid-row: 1 / -1;
  }
  .table.partner-column.partner-right {
    grid-template-columns: minmax(min(15rem, var(--rail-width)), var(--rail-width)) minmax(0, 1fr) minmax(min(15rem, var(--partner-width)), var(--partner-width));
  }
  .table.partner-column.partner-right .partner {
    grid-column: 3;
    grid-row: 1 / -1;
  }
  .partner {
    position: relative;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--instrument);
    color: var(--ink-inst);
  }
  .table.partner-left .partner {
    border-right: 1px solid var(--edge-inst);
  }
  .table.partner-right .partner {
    border-left: 1px solid var(--edge-inst);
  }
  /* In its own rail the panel has the whole height, not the 45% share it
     takes inside the main rail. */
  .partner :global(.paired) {
    flex: 1 1 auto;
    min-height: 0;
    max-height: none;
    border-bottom: 0;
  }
  /* Hidden: an edge drawer, like the hidden main rail, that slides in on
     hover or focus and takes no column from the board. */
  .table.partner-drawer {
    overflow-x: clip;
  }
  .table.partner-drawer .partner {
    position: absolute;
    top: 0;
    bottom: 0;
    z-index: 30;
    width: min(22rem, 85vw);
    transition: transform 0.15s ease-out;
  }
  .table.partner-drawer.partner-left .partner {
    left: 0;
    transform: translateX(calc(-100% + 8px));
    box-shadow: 10px 0 28px rgb(0 0 0 / 0.4);
  }
  .table.partner-drawer.partner-right .partner {
    right: 0;
    transform: translateX(calc(100% - 8px));
    box-shadow: -10px 0 28px rgb(0 0 0 / 0.4);
  }
  .table.partner-drawer .partner:hover,
  .table.partner-drawer .partner:focus-within {
    transform: none;
  }
  .board {
    position: relative;
    overflow: hidden;
    min-width: 0;
    min-height: 0;
  }
  /* An unseated view adds the DVR transport as a second row under the board,
     in the board's column; the rail spans both rows. */
  .table.with-transport {
    grid-template-rows: minmax(0, 1fr) auto;
  }
  .table.with-transport .board { grid-row: 1; }
  .table.with-transport .rail { grid-row: 1 / -1; }
  .transport-row {
    grid-column: 1;
    grid-row: 2;
    min-width: 0;
  }
  .table.rail-left .transport-row { grid-column: 2; }

  .rail {
    position: relative;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--instrument);
    border-left: 1px solid var(--edge-inst);
    overflow: visible;
    color: var(--ink-inst);
  }
  .rail-main {
    flex: 1 1 0;
    min-height: 0;
  }
  .transcript {
    flex: 0 0 38%;
    min-height: 0;
    background: var(--instrument);
    border-top: 1px solid var(--edge-inst);
    display: flex;
    flex-direction: column;
    font-family: var(--font-ui);
    font-size: var(--t-12);
    overflow: hidden;
  }
  /* Opened from the Log button: over the board's right side until it is closed. */
  .transcript.sheet {
    position: fixed;
    z-index: 60;
    top: 0;
    right: 0;
    bottom: 0;
    width: min(26rem, 92vw);
    border-top: 0;
    border-left: 1px solid var(--edge-inst);
    box-shadow: -12px 0 36px rgb(0 0 0 / 0.5);
    padding-right: env(safe-area-inset-right);
  }
  .transcript.sheet :global(.seq) { display: none; }
  :global(html[data-form='short']) .transcript.sheet { width: min(22rem, 50vw); }
  .sheet-head {
    flex: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-left: var(--sp-4);
    border-bottom: 1px solid var(--edge-inst);
  }
  .sheet-head h2 {
    margin: 0;
    color: var(--ink);
    font: 600 var(--t-16) / 1.2 var(--font-ui);
  }
  .sheet-head button {
    width: 44px;
    height: 44px;
    border: 0;
    background: none;
    color: var(--ink-dim);
    font-size: var(--t-16);
    cursor: pointer;
  }
  .transcript.hidden {
    display: none;
  }
  .log {
    flex: 1;
    overflow-y: auto;
    min-height: 0;
  }
  /* A halted table is the one thing that must interrupt: it is the only
     element in the client allowed to sit over the board. */
  .halted {
    position: absolute;
    inset: 0 auto auto 0;
    background: var(--danger);
    color: var(--felt-sunk);
    font-weight: 600;
    padding: var(--sp-2) var(--sp-4);
    z-index: 10;
  }
  .idle-inline {
    grid-column: 1 / -1;
    grid-row: 1 / -1;
    overflow-y: auto;
  }
  .waiting {
    padding: var(--sp-8);
    color: var(--ink-dim);
  }
  .load-error {
    padding: var(--sp-8);
  }
  .load-error a {
    color: var(--mana-u);
  }
  /* The restart POST's error, shown inline in the rail's logbar row beside
     the control that raised it (a 404 when CreateGame is not armed). */
  .restart-error {
    margin-left: var(--sp-2);
    color: var(--danger);
    font-size: var(--t-12);
  }

  /* The Options control owns its panel. Keeping its containing block here
     means the editor stays attached to the button if the rail changes size;
     bottom: 100% makes it grow upward into the board instead of covering the
     rail controls below it. */
  .rail-options {
    position: relative;
    z-index: 31;
  }
  .rail-options__button {
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius);
    background: var(--instrument);
    color: var(--ink-inst);
    font-family: var(--font-ui);
    font-size: var(--t-12);
    font-weight: 600;
    cursor: pointer;
  }
  .rail-options__button {
    padding: var(--sp-1) var(--sp-3);
  }
  .rail-options__button:hover,
  .rail-options__button[aria-expanded='true'] {
    border-color: var(--ink-dim);
    color: var(--ink);
  }
  /* The Options control sits at the TOP of the rail, so the popover drops
     down from it; anchored with bottom it opened above the viewport. */
  .rail-options__popover {
    position: absolute;
    right: 0;
    top: calc(100% + var(--sp-2));
    width: min(25rem, calc(100vw - var(--sp-4)));
    max-height: min(38rem, calc(100vh - 5rem));
    display: flex;
    flex-direction: column;
    margin: 0;
    padding: 0;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius);
    background: var(--instrument);
    box-shadow: 0 0.75rem 2rem rgb(0 0 0 / 45%);
    overflow: hidden;
  }
  .rail-options__body {
    overflow: auto;
    overscroll-behavior: contain;
  }
</style>
