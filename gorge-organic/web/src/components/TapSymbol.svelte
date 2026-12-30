<script lang="ts">
  /** TapSymbol is the printed tap arrow, sized by the text around it. */
  let { label = 'Tap' }: { label?: string } = $props();
</script>

<svg class="tap-symbol" viewBox="0 0 24 24" role="img" aria-label={label}>
  <circle cx="12" cy="12" r="12" fill="#cbc5c0" />
  <path d="M7.2 15.6A6 6 0 1 1 17.4 9.6" fill="none" stroke="#17120f" stroke-width="2.6" />
  <path d="M20.4 7.4 18.6 14 13.2 9.9z" fill="#17120f" />
</svg>

<style>
  .tap-symbol { flex: none; width: 1em; height: 1em; }
</style>
