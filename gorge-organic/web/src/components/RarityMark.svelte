<script lang="ts">
  import { RARITY_NAMES, type Rarity } from '../lib/rarity';

  /** A gem of our own drawing in the usual rarity colour. It is sized by the text round it. */
  let { rarity }: { rarity: Rarity } = $props();
</script>

<svg class="rarity rarity--{rarity}" viewBox="0 0 12 12" role="img" aria-label={RARITY_NAMES[rarity]}>
  <title>{RARITY_NAMES[rarity]}</title>
  <path d="M6 0.8 11.2 6 6 11.2 0.8 6Z" />
  <path class="rarity__shine" d="M6 2.8 9.2 6H2.8Z" />
</svg>

<style>
  .rarity {
    flex: none;
    width: 0.95em;
    height: 0.95em;
    margin-left: auto;
    fill: var(--rarity);
    stroke: rgb(0 0 0 / 0.75);
    stroke-width: 1;
    stroke-linejoin: round;
  }
  .rarity__shine {
    fill: rgb(255 255 255 / 0.4);
    stroke: none;
  }
  /* A printed common is black with a pale edge. */
  .rarity--C { --rarity: #101012; stroke: #e8e4da; }
  .rarity--U { --rarity: #a9c2cf; }
  .rarity--R { --rarity: #d8ad3f; }
  .rarity--M { --rarity: #e8601c; }
</style>
