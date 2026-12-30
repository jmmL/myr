<script lang="ts">
  import type { AbilityCost } from '../lib/abilityrows';
  import ManaSymbols from './ManaSymbols.svelte';
  import TapSymbol from './TapSymbol.svelte';

  /** AbilityCost draws an ability's cost as a card prints it: mana, the tap arrow, then anything else in words. */
  let { cost }: { cost: AbilityCost } = $props();
</script>

<span class="cost" data-ability-cost>
  {#if cost.loyalty !== null}<b class="loyalty">{cost.loyalty}</b>{/if}
  {#if cost.mana}<ManaSymbols cost={cost.mana} />{/if}
  {#if cost.tap}<span class="tap"><TapSymbol /></span>{/if}
  {#if cost.words.length > 0}<span class="words">{cost.words.join(', ')}</span>{/if}
</span>

<style>
  .cost { display: inline-flex; align-items: center; gap: 2px; white-space: nowrap; }
  .loyalty { font-weight: 700; }
  .tap { display: inline-flex; font-size: 15px; }
  .words { padding-left: 1px; }
</style>
