<script lang="ts">
  /**
   * Digit is a numbered option's key cap: the `1`-`9` the pick hotkeys
   * answer. The number comes from the
   * decision's rendered order (lib/prompts/order.ts), so the cap and the key
   * cannot disagree. Absent past the ninth row.
   */
  let { n, on = false }: { n: number | undefined; on?: boolean } = $props();
</script>

{#if n !== undefined}<kbd class="digit" class:on data-digit={n} aria-hidden="true">{n}</kbd>{/if}

<style>
  /* number keys mean nothing under a thumb */
  :global(html:is([data-form='phone'], [data-form='short'])) .digit { display: none; }
  .digit {
    flex: none;
    display: inline-block;
    min-width: 1.25rem;
    height: 1.25rem;
    padding: 0 0.2rem;
    box-sizing: border-box;
    font: 600 0.6875rem/1.15rem var(--font-ui);
    text-align: center;
    border-radius: var(--radius);
    background: var(--instrument);
    border: 1px solid var(--edge-inst);
    color: var(--ink-dim);
  }
  .digit.on {
    background: var(--primary);
    border-color: var(--primary);
    color: var(--felt-sunk);
  }
</style>
