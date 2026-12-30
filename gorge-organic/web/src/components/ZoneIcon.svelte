<script lang="ts">
  /** The mark of a zone a card can be in. Exile is a spiral: the card has gone elsewhere. */
  let { zone }: { zone: 'hand' | 'library' | 'graveyard' | 'exile' } = $props();
</script>

<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" data-icon={zone}>
  {#if zone === 'hand'}
    <path d="M6.3 12.9 4.6 13.4a1 1 0 0 1-1.2-.7L1.6 6.2a1 1 0 0 1 .7-1.2l3-.8" /><rect x="7" y="2.8" width="6.4" height="9.6" rx="1" transform="rotate(12 10.2 7.6)" />
  {:else if zone === 'library'}
    <rect x="5.5" y="2" width="8" height="10" rx="1.2" /><path d="M3.8 4.2v8.3c0 .8.5 1.3 1.3 1.3h6.4" />
  {:else if zone === 'graveyard'}
    <path d="Mac 13.5V6.5a4 4 0 0 1 8 0v7M2.5 13.5h11M8 5.6v4M6.4 7.2h3.2" />
  {:else}
    <path d="M8 8a1 1 0 0 1 2 0 2 2 0 0 1-4 0 3 3 0 0 1 6 0 4 4 0 0 1-8 0 5 5 0 0 1 5-5c2.6 0 4.6 1.6 5.3 4" />
  {/if}
</svg>
