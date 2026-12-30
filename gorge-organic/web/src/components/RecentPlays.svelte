<script lang="ts">
  import type { Play, RecentPlays } from '../lib/plays.svelte';
  import CardImage from './CardImage.svelte';
  import OracleText from './OracleText.svelte';
  import Sheet from './Sheet.svelte';

  /**
   * RecentPlays names the opponent's latest play and what it changed, until
   * the player puts it away or makes a play of their own. A tap opens the
   * plays before it. While that play is being shown large (PlayBeat), `quiet`
   * keeps this out of its way.
   */
  let { plays, quiet = false }: { plays: RecentPlays; quiet?: boolean } = $props();
  const ZONE = { exile: 'Exile', graveyard: 'Graveyard' };
  let open = $state(false);
  const news = $derived(plays.news);
  const newestFirst = $derived([...plays.list].reverse());
</script>

{#snippet line(p: Play, full: boolean)}
  {#if p.card}<div class="thumb"><CardImage card={p.card} artOnly={true} fallback="none" /></div>{/if}
  <div class="body">
    <span class="name">{#if p.kind}<i>{p.kind}</i>{/if}{p.name}{#if p.from}<em>From {ZONE[p.from]}</em>{/if}</span>
    {#if full && p.text}<span class="text"><OracleText text={p.text} /></span>{/if}
    {#if full && p.targets.length > 0}<span class="text">Targets {p.targets.join(', ')}</span>{/if}
    {#if full}{#each p.changes as c, i (i)}<span class="change">{c}</span>{/each}
    {:else if p.changes.length > 0}<span class="change">{p.changes.join(', ')}</span>{/if}
  </div>
{/snippet}

{#if news && !quiet}
  <aside class="recent" data-recent-plays aria-label="Opponent's last play">
    <button type="button" class="open" aria-haspopup="dialog" title="Recent Plays" onclick={() => (open = true)}>{@render line(news, false)}</button>
    <button type="button" class="close" aria-label="Dismiss" onclick={() => plays.putAway()}>×</button>
  </aside>
{/if}
{#if open}
  <Sheet title="Recent Plays" onClose={() => (open = false)}>
    <ol class="list">
      {#each newestFirst as p, i (p.key)}
        {#if i === 0 || newestFirst[i - 1].turn !== p.turn}<li class="turn">Turn {p.turn}</li>{/if}
        <li class="play" data-play>{@render line(p, true)}</li>
      {/each}
    </ol>
  </Sheet>
{/if}

<style>
  .recent {
    position: absolute;
    right: 2.25rem;
    top: 0.4rem;
    z-index: 12;
    display: flex;
    align-items: center;
    max-width: 22rem;
    border-radius: var(--radius-control);
    border: 1px solid var(--edge-inst);
    background: var(--instrument);
    box-shadow: 0 4px 12px rgb(0 0 0 / 0.45);
    color: var(--ink-inst);
  }
  :global(html[data-form='phone']) .recent { right: 6px; top: 40px; max-width: 72vw; }
  :global(html[data-form='short']) .recent { right: 100px; top: 44px; max-width: 16rem; }
  .open {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    padding: 5px 0 5px 6px;
    border: 0;
    background: none;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .thumb {
    flex: none;
    width: 44px;
    --card-w: 44px;
    aspect-ratio: 626 / 457;
    border-radius: var(--radius);
    overflow: hidden;
    line-height: 0;
  }
  .body { min-width: 0; display: flex; flex-direction: column; gap: 1px; font: 400 var(--t-12) / 1.3 var(--font-ui); }
  .name { font-weight: 600; color: var(--ink); }
  .name i { margin-right: .35em; font-style: normal; font-weight: 400; color: var(--ink-dim); }
  .name em { margin-left: .35em; font-style: normal; font-weight: 400; }
  .change { color: var(--turn-theirs); }
  .recent :is(.name, .change) { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  .close {
    flex: none;
    align-self: stretch;
    min-width: 36px;
    border: 0;
    background: none;
    color: var(--ink-dim);
    font: 700 0.9rem/1 var(--font-ui);
    cursor: pointer;
  }
  .close:hover { color: var(--ink); }
  .list { margin: 0; padding: var(--sp-2); list-style: none; display: flex; flex-direction: column; gap: var(--sp-2); }
  .turn { font: 500 var(--t-12) var(--font-ui); color: var(--ink-dim); }
  .play { display: flex; gap: var(--sp-2); padding: var(--sp-2); border-radius: var(--radius-control); background: var(--instrument-raised); }
  .play .text { white-space: pre-line; }
  .play .name { font-size: var(--t-14); }
</style>
