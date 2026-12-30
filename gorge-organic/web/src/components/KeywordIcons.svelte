<script lang="ts">
  /**
   * Shared monochrome, filled inline SVG keyword icons (used on both
   * battlefield CardTiles and vector Hand/Stack CardImages).
   */
  let {
    keywords = [],
    cap = 3,
    size = 15,
  }: {
    keywords?: readonly string[];
    cap?: number;
    size?: number;
  } = $props();

  // Evergreen keywords only: a player knows these by sight. Any other is words, on the opened card.
  const KEYWORD_META: Record<string, { id: string; label: string }> = {
    flying: { id: 'flying', label: 'Flying' },
    deathtouch: { id: 'deathtouch', label: 'Deathtouch' },
    'double strike': { id: 'double-strike', label: 'Double strike' },
    'first strike': { id: 'first-strike', label: 'First strike' },
    lifelink: { id: 'lifelink', label: 'Lifelink' },
    trample: { id: 'trample', label: 'Trample' },
    vigilance: { id: 'vigilance', label: 'Vigilance' },
    menace: { id: 'menace', label: 'Menace' },
    reach: { id: 'reach', label: 'Reach' },
    hexproof: { id: 'hexproof', label: 'Hexproof' },
    indestructible: { id: 'indestructible', label: 'Indestructible' },
    haste: { id: 'haste', label: 'Haste' },
    protection: { id: 'protection', label: 'Protection' },
    ward: { id: 'ward', label: 'Ward' },
    defender: { id: 'defender', label: 'Defender' },
  };

  const marks = $derived.by(() => {
    const out: { id: string; label: string }[] = [];
    for (const k of keywords) {
      const lower = k.toLowerCase();
      const meta = KEYWORD_META[lower] ?? KEYWORD_META[lower.split(' ')[0]];
      if (!meta || out.some((m) => m.id === meta.id)) continue;
      out.push(meta);
    }
    return out;
  });

  const shown = $derived(marks.slice(0, cap));
  const hidden = $derived(marks.length - shown.length);
  const allLabels = $derived(marks.map((m) => m.label).join(', '));
</script>

{#if shown.length}
  <div class="kw-icons" style:--kw-size="{size}px" title={allLabels}>
    {#each shown as m (m.id)}
      <span class="kw-icon" title={m.label} aria-label={m.label}>
        <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" fill-rule="evenodd" aria-hidden="true">
          <!-- One bold filled shape each, on a 24 grid: they are 15px on a phone, where a thin line is lost. -->
          {#if m.id === 'flying'}
            <path d="M13 21.5V11.5C14.3 5.6 18.2 2.7 24 2.2c-.1 3.3-1 5.5-2.7 6.9l1.9.3c-.8 2.7-2.3 4.3-4.3 5.1l1.5.7c-1.5 3.3-4 5.4-7.4 6.3zM11 21.5V11.5C9.7 5.6 5.8 2.7 0 2.2c.1 3.3 1 5.5 2.7 6.9l-1.9.3c.8 2.7 2.3 4.3 4.3 5.1l-1.5.7c1.5 3.3 4 5.4 7.4 6.3z" />
          {:else if m.id === 'deathtouch'}
            <path d="M12 1.5C6 1.5 2 5.4 2 10.6c0 3.1 1.4 5.4 3.8 6.8v3.1c0 1.1.9 2 2 2h1.6v-3h1.4v3h2.4v-3h1.4v3h1.6c1.1 0 2-.9 2-2v-3.1c2.4-1.4 3.8-3.7 3.8-6.8 0-5.2-4-9.1-10-9.1zM7.9 8.2a2.7 2.7 0 1 1 0 5.4 2.7 2.7 0 0 1 0-5.4zm8.2 0a2.7 2.7 0 1 1 0 5.4 2.7 2.7 0 0 1 0-5.4z" />
          {:else if m.id === 'first-strike'}
            <path d="M12 .5 15.8 5v9.4H8.2V5zM4.5 15.6h15v3.2h-15zM10 18.8h4v4.7h-4z" />
          {:else if m.id === 'double-strike'}
            <path d="M6 .5 8.9 4.5v9.9H3.1V4.5zM.6 15.6h10.8v3.2H.6zM4.3 18.8h3.4v4.7H4.3zM18 .5l2.9 4v9.9h-5.8V4.5zM12.6 15.6h10.8v3.2H12.6zM16.3 18.8h3.4v4.7h-3.4z" />
          {:else if m.id === 'lifelink'}
            <path d="M12 22 2.7 12.9C-.3 9.8.5 4.9 4.1 3.1 7 1.7 10.2 2.7 12 5.5c1.8-2.8 5-3.8 7.9-2.4 3.6 1.8 4.4 6.7 1.4 9.8z" />
          {:else if m.id === 'trample'}
            <path d="M4.5 1.5H14v9.2l5.7 2.3c2.2.9 3.3 2.4 3.3 4.5H4.5zM4.5 19H23v2h-9.8l-2 2H4.5z" />
          {:else if m.id === 'vigilance'}
            <path d="M12 4C6.5 4 2.3 7.2 0 12c2.3 4.8 6.5 8 12 8s9.7-3.2 12-8c-2.3-4.8-6.5-8-12-8zm0 3.2a4.8 4.8 0 1 1 0 9.6 4.8 4.8 0 0 1 0-9.6z" /><circle cx="12" cy="12" r="2.500" />
          {:else if m.id === 'menace'}
            <path d="M2.2.8C2.9 4.4 4.5 6 7 6.3A12 12 0 0 1 12 5.2c1.8 0 3.5.4 5 1.1 2.5-.3 4.1-1.9 4.8-5.5 2 4.3 1.7 8-.7 10.6.3 6.3-3.6 11.8-9.1 11.8S2.6 17.7 2.9 11.4C.5 8.8.2 5.1 2.2.8zM5.8 10.6c.2 3 2.3 4.5 5 3.7zM18.2 10.6l-5 3.7c2.7.8 4.8-.7 5-3.7zM8 17.3l1.7 2 2.3-1.3 2.3 1.3 1.7-2z" />
          {:else if m.id === 'reach'}
            <g fill="none" stroke="currentColor"><path d="M8 2.2C19.3 4.5 19.3 19.5 8 21.8" stroke-width="3.600" /><path d="M8 1.5 3.8 12 8 22.5" stroke-width="1.500" stroke-linejoin="round" /><path d="M3 12h16" stroke-width="2.400" /></g><path d="M18 7.5 24 12l-6 4.5z" />
          {:else if m.id === 'hexproof'}
            <path d="M12 .5 22 6.2v11.6L12 23.5 2 17.8V6.2zm0 3.7L5.2 8.1v7.8l6.8 3.9 6.8-3.9V8.1zM12 7.2l4.2 2.4v4.8L12 16.8l-4.2-2.4V9.6z" />
          {:else if m.id === 'indestructible'}
            <path d="M5.8 2.5h12.4L23.5 9H.5zM.8 10.8h6.3l3.6 10.4zM9 10.8h6L12 20.5zM16.9 10.8h6.3l-9.9 10.4z" />
          {:else if m.id === 'haste'}
            <path d="M14.5.5 3.5 13.8h6.7L8 23.5 20.5 9.3h-7.2z" />
          {:else if m.id === 'protection'}
            <path d="M12 .8 21.5 4v7.5c0 5.7-3.7 9.9-9.5 11.7-5.8-1.8-9.5-6-9.5-11.7V4zM10.6 5.5v4.6H6v2.8h4.6v5.6h2.8v-5.6H18v-2.8h-4.6V5.5z" />
          {:else if m.id === 'ward'}
            <path d="M12 .8 21.5 4v7.5c0 5.7-3.7 9.9-9.5 11.7-5.8-1.8-9.5-6-9.5-11.7V4zM12 4.8l-1.8 4.9-4.7 1.8 4.7 1.8L12 18.2l1.8-4.9 4.7-1.8-4.7-1.8z" />
          {:else if m.id === 'defender'}
            <path d="M3.5 1.5h4v3h2.6v-3h3.8v3h2.6v-3h4V9L18 11v6.5H6V11L3.5 9zM3 19h18v3.5H3z" />
          {/if}
        </svg>
      </span>
    {/each}
    {#if hidden > 0}<span class="kw-icon kw-more data">+{hidden}</span>{/if}
  </div>
{/if}

<style>
  .kw-icons {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0;
  }
  .kw-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: calc(var(--kw-size, 15px) + 4px);
    height: calc(var(--kw-size, 15px) + 5px);
    background: color-mix(in srgb, var(--felt-sunk) 90%, transparent);
    color: var(--ink);
    font-size: var(--t-11, 0.6875rem);
    line-height: 1;
    border-radius: var(--radius);
  }
  .kw-more {
    width: auto;
    padding: 0 4px;
    color: var(--ink-dim);
    font-weight: 600;
  }
</style>
