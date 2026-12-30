<script lang="ts">
  import { onMount } from 'svelte';
  import { ALL, botNames, choices, colours, gameHistory, matches, tally, type Filter, type GameHistory, type KeptLesson, type PlayedGame } from '../lib/gamehistory';
  import { percent } from '../lib/lesson';
  import { navigate } from '../lib/router';
  import { setName } from '../lib/playvsbot';
  import { withBase } from '../lib/basepath';
  import LessonView from '../components/LessonView.svelte';
  import type { LessonLines, SeatInfo } from '../protocol';

  /** The person's finished games: how many were won, each of them, and the turning points found in them. */
  let { games0 = null, lessons0 = [] }: { /** For tests: what the history holds. */ games0?: PlayedGame[] | null; lessons0?: KeptLesson[] } = $props();
  // svelte-ignore state_referenced_locally
  let games = $state.raw<PlayedGame[] | null>(games0);
  // svelte-ignore state_referenced_locally
  let lessons = $state.raw<KeptLesson[]>(lessons0);
  let from = $state.raw<GameHistory | null>(null);
  let failed = $state('');
  let added = $state('');
  let adding = $state(false);
  let none = $state(false); // nobody keeps a history
  let filter = $state<Filter>({ ...ALL });
  let open = $state.raw<LessonLines | null>(null);

  const botOf = $derived(botNames(games ?? []));
  const shown = $derived((games ?? []).filter((g) => matches(g, filter, botOf)));
  const t = $derived(tally(shown));
  const sets = $derived(choices(games ?? [], (g) => g.set));
  const bots = $derived(choices(games ?? [], botOf));
  const decks = $derived(choices(games ?? [], (g) => colours(g.deck)));
  const found = $derived(lessons.filter((l) => l.state === 'found').sort((a, b) => (a.onTurn ?? 0) - (b.onTurn ?? 0)));
  const seats = [{ seat: 0, name: 'You', colour: '#d4ad62', bot: false, human: true }, { seat: 1, name: 'Bot', colour: '#4a8fd4', bot: true }] as unknown as SeatInfo[];
  const RESULT = { won: 'Won', lost: 'Lost', draw: 'Draw' };
  const day = (s: string) => new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
  const why = (e: unknown) => (e instanceof Error ? e.message : String(e));

  onMount(() => {
    if (games0) return;
    gameHistory().then((h) => { from = h; none = h === null; return read(); }).catch((e: unknown) => { failed = why(e); });
  });
  async function read() {
    if (!from) return;
    // A test's games stay out, except from the test that looks for them.
    const mine = (g: PlayedGame) => g.by !== 'test' || navigator.webdriver;
    const [g, l] = await Promise.all([from.games(), from.lessons()]);
    lessons = l;
    games = g.filter(mine).sort((a, b) => b.ended.localeCompare(a.ended));
  }
  async function add(input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = ''; // the same file can be chosen again
    if (!file || !from?.add) return;
    adding = true;
    added = failed = '';
    try {
      const n = await from.add(file);
      const count = (k: number, one: string) => `${k} ${one}${k === 1 ? '' : 's'} added`;
      added = [n.added > 0 ? count(n.added, 'game') : '', n.lessons > 0 ? count(n.lessons, 'turning point') : ''].filter(Boolean).join(', ') || 'No new games';
    } catch (e) { failed = why(e).replace(/^./, (c) => c.toUpperCase()); }
    adding = false;
    await read().catch((e: unknown) => { failed = why(e); }); // a file that broke off has added some
  }
  /** focused takes the focus while the turning point is open, and gives it back to its button. */
  function focused(el: HTMLElement) {
    const back = document.activeElement as HTMLElement | null;
    el.focus();
    return () => requestAnimationFrame(() => back?.focus());
  }
  async function show(l: KeptLesson) {
    try {
      open = (await from?.lines(l.game, l.turn)) ?? null;
      failed = open ? '' : 'This turning point could not be read.';
    } catch (e) { failed = why(e); }
  }
</script>

{#snippet pick(name: string, key: 'set' | 'bot' | 'deck', all: string, values: string[], label: (v: string) => string)}
  {#if values.length > 0}
    <select aria-label={name} bind:value={filter[key]}>
      <option value="">{all}</option>
      {#each values as v (v)}<option value={v}>{label(v)}</option>{/each}
    </select>
  {/if}
{/snippet}

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && open) open = null; }} />

<main class="history" inert={open !== null}>
  <header>
    <h1>History</h1>
    {#if from?.add}
      <label class="add" class:busy={adding}>{adding ? 'Importing…' : 'Import'}<input type="file" accept=".json,application/json" disabled={adding} onchange={(e) => add(e.currentTarget)} /></label>
    {/if}
    <a href={withBase('/')} onclick={(e) => { e.preventDefault(); navigate({ kind: 'overview' }); }}>New Game</a>
  </header>
  {#if failed}<p class="failed" role="alert">{failed}</p>{/if}
  {#if added}<p role="status">{added}</p>{/if}
  {#if none}
    <p class="none">No history is kept here</p>
  {:else if games?.length === 0}
    <p class="none">No finished games yet</p>
  {:else if games}
    <section class="sum" aria-label="Results">
      <p class="rate"><b>{t.won + t.lost > 0 ? percent(t.rate, true) : '–'}</b> won</p>
      <p class="counts">
        <span>{t.won} won, {t.lost} lost{t.conceded ? ` (${t.conceded} conceded)` : ''}{t.drawn ? `, ${t.drawn} drawn` : ''}</span>
        {#if t.won + t.lost > 0}<span class="range">Likely range {percent(t.least, true)} to {percent(t.most, true)}</span>{/if}
      </p>
    </section>
    <div class="filters">
      {@render pick('Card set', 'set', 'All Sets', sets, (v) => setName(v.toUpperCase()))}
      {@render pick('Bot', 'bot', 'All Bots', bots, (v) => v)}
      {@render pick('Your colours', 'deck', 'All Colours', decks, (v) => v)}
      <select aria-label="On the play or draw" bind:value={filter.first}>
        <option value="">Play or Draw</option><option value="play">On the Play</option><option value="draw">On the Draw</option>
      </select>
    </div>
    <ul>
      {#each shown as g (g.id)}
        <li data-result={g.result}>
          <b class="result">{g.result === 'lost' && g.conceded ? 'Conceded' : RESULT[g.result]}</b>
          <span class="decks">{colours(g.deck) || 'Own deck'} v {colours(g.botDeck) || 'own deck'}</span>
          <time datetime={g.ended}>{day(g.ended)}</time>
          <span class="more">{botOf(g)}, {g.onPlay ? 'on the play' : 'on the draw'}, {g.turns} {g.turns === 1 ? 'turn' : 'turns'}{g.mulligans ? `, ${g.mulligans} ${g.mulligans === 1 ? 'mulligan' : 'mulligans'}` : ''}</span>
          {#each found.filter((l) => l.game === g.id) as l (l.turn)}
            <button type="button" onclick={() => show(l)}>Turn {l.onTurn}: {percent(l.ownWin ?? 0)}, Better Line {percent(l.bestWin ?? 0)}</button>
          {/each}
        </li>
      {/each}
    </ul>
  {/if}
</main>
{#if open}<div class="layer" role="dialog" aria-modal="true" aria-label="Turning point" tabindex="-1" {@attach focused}><LessonView lesson={open} {seats} seat={0} onDone={() => { open = null; }} /></div>{/if}

<style>
  .history {
    box-sizing: border-box;
    height: 100dvh;
    overflow-y: auto;
    padding: max(var(--sp-6), env(safe-area-inset-top)) var(--sp-4) calc(var(--sp-8) + env(safe-area-inset-bottom));
    background: var(--felt);
    color: var(--ink-inst);
    font: var(--t-14)/1.4 var(--font-ui);
  }
  .history > * { max-width: 38rem; margin: 0 auto var(--sp-4); }
  header { display: flex; align-items: center; gap: var(--sp-3); }
  h1 { flex: 1; margin: 0; color: var(--ink); font: 600 1.5rem/1.2 var(--font-ui); }
  .add input { position: absolute; width: 1px; height: 1px; opacity: 0; }
  .add:focus-within { outline: 2px solid var(--ink); outline-offset: 2px; }
  .add.busy { color: var(--ink-dim); cursor: default; }
  header a, .add, button {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    padding: 0 var(--sp-4);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: transparent;
    color: var(--ink);
    font: 600 var(--t-14) var(--font-ui);
    text-decoration: none;
    cursor: pointer;
  }
  header a:hover, .add:hover, button:hover { border-color: var(--ink-dim); }
  .sum { display: flex; align-items: center; gap: var(--sp-6); }
  .sum p { margin: 0; }
  .rate { color: var(--ink-dim); white-space: nowrap; }
  .rate b { color: var(--ink); font-size: var(--t-40); font-weight: 600; line-height: 1; }
  .counts { display: grid; color: var(--ink); }
  .range { color: var(--ink-dim); }
  .filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: var(--sp-2); }
  select {
    min-width: 0;
    min-height: 44px;
    padding: 0 var(--sp-3);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: var(--instrument-raised);
    color: var(--ink);
    font: 400 var(--t-16)/1.3 var(--font-ui); /* 16px: iOS zooms the page into any smaller field */
  }
  ul { padding: 0; list-style: none; }
  li {
    display: grid;
    grid-template-columns: 5.5rem minmax(0, 1fr) auto;
    gap: 0 var(--sp-3);
    padding: var(--sp-3) 0;
    border-top: 1px solid var(--edge-felt);
  }
  .result { color: var(--ink-dim); }
  [data-result='won'] .result { color: var(--on); }
  .decks { color: var(--ink); font-weight: 600; }
  time, .more { color: var(--ink-dim); }
  .more, li button { grid-column: 2 / -1; }
  li button { justify-self: start; margin-top: var(--sp-2); }
  .failed { color: var(--ember-hot); }
  .layer:focus { outline: none; }
  .layer { position: fixed; inset: 0; z-index: 30; }
</style>
