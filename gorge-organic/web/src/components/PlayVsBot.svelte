<script lang="ts">
  import { goJoin } from '../lib/router';
  import { onMount } from 'svelte';
  import { ApiError, checkDeck, fetchBotPolicies, fetchCapabilities, fetchDecks, type DeckInfo } from '../lib/api';
  import type { BotPolicyInfo, DeckReport, PairedBotChoice } from '../protocol';
  import DeckReportPanel from './DeckReportPanel.svelte';
  import ProtocolSetting from './ProtocolSetting.svelte';
  import { VS_BOT_FORMATS, VS_BOT_MULLIGANS, VS_BOT_SEATS, cardSets, deckCardSet, deckLabel, loadChoice, policyCardSet, deckTextTooLong, saveChoice, setName, startPlayVsBot, type VsBotFormat, type VsBotMulligans, type VsBotSeats } from '../lib/playvsbot';

  // The landing-page entry point that sits the player down against bots: a
  // duel, or (Commander only) a pod of three or four seats, one of them yours.
  // Deck ids come only from the server catalogue; empty values deliberately
  // stay the original random-assignment path. A pasted decklist replaces the
  // player's pool pick; the server alone judges it. The opponent picker lists
  // the server's offered policies for the chosen format; empty keeps its default.
  // A constant: eslint refuses a string literal inside the attribute's mustache.
  const DECK_TEXT_PLACEHOLDER = {
    commander: 'Commander\n1 Your Commander\n\n1 Sol Ring\n...',
    constructed: '2 Llanowar Elves\n1 Annoyed Altisaur\n8 Forest\n...',
  };
  let format: VsBotFormat = $state('constructed');
  let humanDeck = $state('');
  let botDeck = $state('');
  let deckText = $state('');
  let botPolicy = $state('');
  let policies = $state<BotPolicyInfo[]>([]);
  let defaultPolicy = $state('');
  let pairedBot = $state('');
  let pairedBots = $state<PairedBotChoice[]>([]);
  let mulligans: VsBotMulligans = $state(6);
  let seats: VsBotSeats = $state(2);
  let decks = $state<DeckInfo[]>([]);
  let loadingDecks = $state(true);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let report = $state<DeckReport | null>(null);
  let ownDeckOpen = $state(false);
  let substitute = $state(false);
  let checking = $state(false);
  // Each check, and each change that makes the shown report stale, takes a new
  // number. Only an answer still holding the latest one is applied.
  let latestCheck = 0;

  // dropReport forgets the report and the consent given for it, and retires any
  // answer still on its way: the list or the format changed, or a check failed.
  function dropReport() {
    latestCheck++;
    report = null;
    substitute = false;
    checking = false;
  }

  // showReport shows the server's report. The consent box is offered only for
  // unsupported cards, so a report without any also withdraws the consent.
  function showReport(next: DeckReport) {
    report = next;
    ownDeckOpen = true; // a refusal on Start must not stay folded away
    if (next.unsupported.length === 0) substitute = false;
  }

  // runCheck posts the pasted list to the server's deck check and shows its
  // report verbatim. The server judges everything; this only sends the text,
  // the panel's format and the consent. A failed check shows the server's
  // message in the error line and clears the panel.
  async function runCheck() {
    const text = deckText.trim();
    if (text === '') return;
    const mine = ++latestCheck;
    checking = true;
    error = null;
    try {
      const next = await checkDeck(text, format, substitute);
      if (mine !== latestCheck) return;
      showReport(next);
      checking = false;
    } catch (e) {
      if (mine !== latestCheck) return;
      error = e instanceof Error ? e.message : String(e);
      dropReport();
    }
  }

  // Ticking or unticking the consent re-posts the check, so the panel shows
  // the server's new answer — either the swaps or the server's own refusal.
  // This is the checkbox's setter, not an effect: nothing else may re-post.
  function setConsent(consent: boolean) {
    substitute = consent;
    void runCheck();
  }
  // Card set toggle (FDN / MH3): offered when the constructed decks span more than one set. It narrows both deck
  // pickers to that set's decks, and the bot picker to the bots named for it ("mh3-..."); a set no bot is named for
  // keeps the unprefixed bots and the server default. A Random seat is drawn here from the set's decks, since the
  // server's own random pick would mix sets.
  const sets = $derived(cardSets(decks.filter((d) => d.format === 'constructed'), policies));
  let cardSet = $state('');
  const activeSet = $derived(format === 'constructed' && sets.length > 1 ? (sets.includes(cardSet) ? cardSet : sets[0]) : '');
  const setOwnBots = $derived(activeSet !== '' && policies.some((p) => policyCardSet(p.name, sets) === activeSet));
  const formatDecks = $derived(
    decks
      .filter((d) => d.format === format && (activeSet === '' || deckCardSet(d) === activeSet || deckCardSet(d) === ''))
      .sort((a, b) => deckLabel(a).localeCompare(deckLabel(b), 'en', { numeric: true })),
  );
  const formatPolicies = $derived(
    policies.filter(
      (p) => p.formats.includes(format) && (activeSet === '' || policyCardSet(p.name, sets) === (setOwnBots ? activeSet : '')),
    ),
  );
  const defaultLabel = $derived(policies.find((p) => p.name === defaultPolicy)?.label ?? defaultPolicy);
  const chosenPolicy = $derived(policies.find((p) => p.name === (botPolicy || defaultPolicy)));
  const formatPairedBots = $derived(pairedBots.filter((b) => !b.formats?.length || b.formats.includes(format)));

  onMount(() => {
    void Promise.all([loadDecks(), loadPolicies()]).then(restore);
    void fetchCapabilities().then((c) => (pairedBots = c.paired_bots ?? [])).catch(() => {});
  });

  // A failed fetch leaves the picker at the server default: the game still
  // starts with the server's own policy.
  async function loadPolicies() {
    try {
      const list = await fetchBotPolicies();
      policies = list.policies;
      defaultPolicy = list.default;
    } catch {
      policies = [];
    }
  }

  const storage = (): Storage | null => {
    try {
      return window.localStorage;
    } catch {
      return null;
    }
  };
  // Read at once, unlike the choices below: a Start pressed before the lists load must not turn it on again.
  let smooth = $state(loadChoice(storage()).smooth !== false);
  // restore puts back the last game's choices, each only if the server still offers it.
  function restore() {
    const last = loadChoice(storage());
    if (last.set !== undefined && sets.includes(last.set) && last.set !== activeSet) chooseSet(last.set);
    const playable = (id: string | undefined) => (formatDecks.some((d) => d.id === id && !d.refused) ? id! : '');
    humanDeck = playable(last.human);
    botDeck = playable(last.bot);
    if (formatPolicies.some((p) => p.name === last.policy)) botPolicy = last.policy!;
    if (VS_BOT_MULLIGANS.some((n) => n === last.mulligans)) mulligans = last.mulligans as VsBotMulligans;
  }

  function policyLabel(p: BotPolicyInfo): string {
    return p.tier && p.tier !== 'production' ? `${p.label} (${p.tier})` : p.label;
  }

  async function loadDecks() {
    try {
      decks = await fetchDecks();
    } catch (e) {
      error = e instanceof Error ? `Could not load decks: ${e.message}` : String(e);
    } finally {
      loadingDecks = false;
    }
  }

  function chooseFormat(next: VsBotFormat) {
    dropReport();
    format = next;
    seats = next === 'commander' ? 4 : 2;
    humanDeck = '';
    botDeck = '';
    if (botPolicy && !formatPolicies.some((p) => p.name === botPolicy)) botPolicy = '';
    if (pairedBot !== 'off' && !formatPairedBots.some((b) => b.name === pairedBot)) pairedBot = '';
  }

  function chooseSet(next: string) {
    cardSet = next;
    humanDeck = '';
    botDeck = '';
    botPolicy = '';
    if (setOwnBots) botPolicy = formatPolicies[0]?.name ?? '';
  }

  // randomSetDeck draws a playable deck of the chosen card set for a seat left on Random.
  function randomSetDeck(): string {
    const pool = formatDecks.filter((d) => !d.refused && deckCardSet(d) === activeSet);
    return pool.length > 0 ? pool[Math.floor(Math.random() * pool.length)].id : '';
  }

  async function start() {
    if (deckTextTooLong(deckText)) {
      error = 'That list is too long to send.';
      return;
    }
    busy = true;
    error = null;
    const asked = latestCheck;
    try {
      const inSet = activeSet !== '' && seats === 2;
      const human = inSet && !humanDeck && deckText.trim() === '' ? randomSetDeck() : humanDeck;
      const bot = inSet && !botDeck ? randomSetDeck() : botDeck;
      const join = await startPlayVsBot(format, human, bot, mulligans, botPolicy, pairedBot, seats, deckText, substitute, smooth);
      if (format === 'constructed') saveChoice(storage(), { set: activeSet, human: humanDeck, bot: botDeck, policy: botPolicy, mulligans, smooth });
      goJoin(join);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
      // A refused deck carries the server's report: show it in the same
      // panel the check uses, keeping the server's message in the error line —
      // unless the list, format or consent has changed since Start was pressed.
      // It then outranks a check that was already in flight.
      if (e instanceof ApiError && e.deck && asked === latestCheck) {
        latestCheck++;
        checking = false;
        showReport(e.deck);
      }
      busy = false;
    }
  }
</script>

{#snippet deckOptions()}
  <option value="">Random</option>
  {#each formatDecks as d (d.id)}
    <option value={d.id} disabled={!!d.refused}>{deckLabel(d)}</option>
  {/each}
{/snippet}

<div class="playvsbot" data-testid="playvsbot">
  <h2>Play a bot</h2>
  {#if activeSet !== ''}
    <div class="segments" role="radiogroup" aria-label="Card set" data-testid="card-set">
      {#each sets as s (s)}
        <label class="segment" class:on={activeSet === s}>
          <input type="radio" name="vsbot-set" value={s} checked={activeSet === s} onchange={() => chooseSet(s)} />
          <span>{setName(s)}</span>
        </label>
      {/each}
    </div>
  {/if}
  <div class="pickers" aria-busy={loadingDecks}>
    {#if seats === 2}
      <label class="picker">
        <span>Your deck</span>
        <select aria-label="Your deck" bind:value={humanDeck} disabled={deckText.trim() !== ''} data-testid="human-deck">{@render deckOptions()}</select>
        {#if deckText.trim() !== ''}<span class="note">Using the list you pasted.</span>{/if}
      </label>
      <label class="picker">
        <span>Bot deck</span>
        <select aria-label="Bot deck" bind:value={botDeck} data-testid="bot-deck">{@render deckOptions()}</select>
      </label>
    {:else}
      <p class="note wide">{seats} seats: you and {seats - 1} bots. Decks are dealt from the server's Commander pool.</p>
    {/if}
    <label class="picker wide">
      <span>Bot</span>
      <select aria-label="Bot" bind:value={botPolicy} data-testid="bot-policy">
        {#if !setOwnBots}<option value="">{defaultLabel || 'Standard'}</option>{/if}
        {#each formatPolicies.filter((p) => setOwnBots || p.name !== defaultPolicy) as p (p.name)}
          <option value={p.name}>{policyLabel(p)}</option>
        {/each}
      </select>
      {#if chosenPolicy?.description}<span class="note">{chosenPolicy.description}</span>{/if}
    </label>
  </div>
  <button type="button" class="start" onclick={start} disabled={busy}>
    {busy ? 'Starting…' : 'Start Game'}
  </button>
  {#if error}<p class="error" role="alert">{error}</p>{/if}

  <details bind:open={ownDeckOpen}>
    <summary>Use your own deck</summary>
    <div class="fold">
      <label class="picker">
        <span>Paste your deck</span>
        <textarea aria-label="Paste your deck" rows="12" placeholder={DECK_TEXT_PLACEHOLDER[format]} bind:value={deckText} oninput={dropReport} data-testid="deck-text"></textarea>
      </label>
      <button type="button" class="check" onclick={() => void runCheck()} disabled={deckText.trim() === '' || checking} data-testid="deck-check">
        {checking ? 'Checking…' : 'Check deck'}
      </button>
      <DeckReportPanel {report} bind:substitute={() => substitute, setConsent} />
    </div>
  </details>
  <details>
    <summary>More options</summary>
    <div class="fold">
      <div class="segments" role="radiogroup" aria-label="Format">
        {#each VS_BOT_FORMATS as f (f.value)}
          <label class="segment" class:on={format === f.value}>
            <input type="radio" name="vsbot-format" value={f.value} checked={format === f.value} onchange={() => chooseFormat(f.value)} />
            <span>{f.label}</span>
          </label>
        {/each}
      </div>
      {#if format === 'commander'}
        <label class="picker">
          <span>Seats</span>
          <select aria-label="Seats" bind:value={seats} data-testid="seats">
            {#each VS_BOT_SEATS as n (n)}
              <option value={n}>{n}</option>
            {/each}
          </select>
        </label>
      {/if}
      <label class="picker">
        <span>Mulligans allowed</span>
        <select aria-label="Mulligans" bind:value={mulligans} data-testid="mulligans">
          {#each VS_BOT_MULLIGANS as n (n)}
            <option value={n}>{n}</option>
          {/each}
        </select>
        <span class="note">Each redraw adds one card you put on the bottom.</span>
      </label>
      {#if format === 'constructed'}
        <label class="tick">
          <input type="checkbox" bind:checked={smooth} data-testid="hand-smoother" />
          Smooth Opening Hands
        </label>
      {/if}
      {#if formatPairedBots.length > 0}
        <label class="picker">
          <span>Paired bot</span>
          <select aria-label="Paired bot" bind:value={pairedBot} data-testid="paired-bot">
            <option value="">{pairedBots[0].label}</option>
            {#each formatPairedBots.filter((b) => b.name !== pairedBots[0].name) as b (b.name)}
              <option value={b.name}>{b.label}</option>
            {/each}
            <option value="off">None</option>
          </select>
          <span class="note">Shows you what its search makes of your decisions, if you turn it on in the game.</span>
        </label>
      {/if}
      <ProtocolSetting quiet />
    </div>
  </details>
</div>

<style>
  .playvsbot {
    display: grid;
    gap: var(--sp-4);
    box-sizing: border-box;
    width: 100%;
    max-width: 38rem;
    padding: var(--sp-6);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-panel);
    background: var(--instrument);
    color: var(--ink-inst);
    container-type: inline-size;
  }
  h2 {
    margin: 0;
    color: var(--ink);
    font: 600 1.25rem/1.2 var(--font-ui);
  }
  .segments {
    display: flex;
    gap: 3px;
    padding: 3px;
    border-radius: var(--radius-control);
    background: var(--felt-sunk);
  }
  .segment {
    position: relative;
    flex: 1 1 0;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 40px;
    padding: 0 var(--sp-2);
    border-radius: var(--radius-control);
    color: var(--ink-dim);
    font-size: var(--t-14);
    font-weight: 500;
    text-align: center;
    cursor: pointer;
  }
  .segment:hover { color: var(--ink); }
  .segment.on {
    background: var(--instrument-raised);
    color: var(--ink);
  }
  .segment:focus-within { outline: 2px solid var(--accent); outline-offset: 1px; }
  .segment input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }
  .pickers {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-3);
    align-items: start;
  }
  .wide { grid-column: 1 / -1; }
  @container (max-width: 22rem) {
    .pickers > * { grid-column: 1 / -1; }
  }
  .picker {
    display: grid;
    gap: 6px;
    min-width: 0;
    color: var(--ink-inst);
    font-size: var(--t-12);
    font-weight: 600;
  }
  .tick {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 44px;
    color: var(--ink);
    font-size: var(--t-14);
    font-weight: 500;
    cursor: pointer;
  }
  .tick input {
    width: 20px;
    height: 20px;
    margin: 0;
    accent-color: var(--accent);
  }
  .note {
    margin: 0;
    color: var(--ink-dim);
    font-size: var(--t-12);
    font-weight: 400;
  }
  select,
  textarea {
    box-sizing: border-box;
    width: 100%;
    min-width: 0;
    min-height: 44px;
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: var(--instrument-raised);
    color: var(--ink);
    /* 16px: iOS zooms the page into any smaller field */
    font: 400 var(--t-16)/1.3 var(--font-ui);
    text-overflow: ellipsis;
  }
  select {
    appearance: none;
    padding-right: 2.2rem;
    background-image: linear-gradient(45deg, transparent 50%, var(--ink-dim) 50%), linear-gradient(-45deg, transparent 50%, var(--ink-dim) 50%);
    background-position: right 17px center, right 11px center;
    background-size: 6px 6px;
    background-repeat: no-repeat;
  }
  select:hover:not(:disabled),
  textarea:hover { border-color: var(--ink-dim); }
  textarea { resize: vertical; font-family: var(--font-ui); font-size: var(--t-14); }
  select:disabled { opacity: 0.5; }
  .start {
    min-height: 52px;
    border: 1px solid var(--primary);
    border-radius: var(--radius-panel);
    background: var(--primary);
    color: var(--on-primary);
    font: 600 var(--t-16)/1 var(--font-ui);
    cursor: pointer;
  }
  .start:hover:not(:disabled) { filter: brightness(1.06); }
  .start:active:not(:disabled) { transform: translateY(1px); }
  .check {
    justify-self: start;
    min-height: 40px;
    padding: 0 var(--sp-4);
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-control);
    background: transparent;
    color: var(--ink);
    font: 500 var(--t-14) var(--font-ui);
    cursor: pointer;
  }
  button:disabled { opacity: 0.55; cursor: default; }
  details { border-top: 1px solid var(--edge-inst); }
  details + details { margin-top: calc(var(--sp-4) * -1); }
  details:last-child { margin-bottom: calc(var(--sp-4) * -1); }
  summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 44px;
    color: var(--ink-inst);
    font-size: var(--t-14);
    cursor: pointer;
    list-style: none;
  }
  summary::-webkit-details-marker { display: none; }
  summary::after {
    content: '';
    width: 7px;
    height: 7px;
    margin: 0 5px 4px 0;
    border: solid var(--ink-dim);
    border-width: 0 2px 2px 0;
    transform: rotate(45deg);
  }
  details[open] > summary::after { margin-bottom: -4px; transform: rotate(225deg); }
  summary:hover { color: var(--ink); }
  .fold { display: grid; gap: var(--sp-3); padding: var(--sp-1) 0 var(--sp-4); }
  .error {
    margin: 0;
    font-size: var(--t-14);
    color: var(--danger);
    white-space: pre-wrap;
  }
  :global(html[data-form='phone']) .playvsbot { padding: var(--sp-4); }
  :global(html[data-form='short']) .playvsbot { padding: var(--sp-3) var(--sp-4); gap: var(--sp-3); max-width: 46rem; }
  /* On its side: one line of choices, so Start is on the first screen. */
  :global(html[data-form='short']) .pickers { grid-template-columns: 1fr 1fr 1fr; }
  :global(html[data-form='short']) .picker.wide { grid-column: auto; }
  :global(html[data-form='short']) .picker.wide .note { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
</style>
