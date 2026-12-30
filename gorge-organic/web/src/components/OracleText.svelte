<script lang="ts">
  import { oracleSegments } from '../lib/oracletext';
  import ManaSymbols from './ManaSymbols.svelte';

  /**
   * OracleText renders one Scryfall-style oracle text — the printed card's
   * rules text — as interleaved text runs and inline pips. It renders no
   * element of its own: its output is meant to sit INSIDE a host paragraph
   * (CardDetail's `.card-detail__oracle`) whose `white-space: pre-wrap`,
   * border and padding styling it inherits, so the tokenizer's verbatim
   * whitespace contract is honoured by emitting the text runs as raw
   * interpolated text rather than wrapped spans.
   *
   * Mana tokens draw ManaSymbols' own pips at the `inline` size — the same
   * classifier and classes the transcript and the feed use, smaller because
   * these pips live inside running 12px text. The non-mana icons {T}/{Q}/{E}
   * are drawn as outlined discs: an icon, not mana, and the one distinction
   * the design system's restraint allows. Anything the classifier does not
   * know ({TK}, {A}, {∞}) stays its literal braced text.
   */
  let { text }: { text: string } = $props();

  const segments = $derived(oracleSegments(text));
</script>

{#each segments as seg, i (i)}{#if seg.kind === 'text'}{seg.text}{:else if seg.kind === 'mana'}<ManaSymbols cost={seg.symbol.text} size="inline" />{:else if seg.kind === 'tap'}<span class="ic ic--tap" title="tap" aria-label="tap"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12.2 4.2a7.8 7.8 0 0 1 6.7 3.9l1.8-1.1a.6.6 0 0 1 .9.6l-.9 5.5a.6.6 0 0 1-.8.5l-5.2-1.8a.6.6 0 0 1-.1-1.1l1.7-1a4.8 4.8 0 1 0 .2 5.4.9.9 0 0 1 1.5 1A7.8 7.8 0 1 1 12.2 4.2z" /></svg></span>{:else if seg.kind === 'untap'}<span class="ic ic--untap" title="untap" aria-label="untap"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11.8 4.2a7.8 7.8 0 0 0-6.7 3.9L3.3 7a.6.6 0 0 0-.9.6l.9 5.5a.6.6 0 0 0 .8.5l5.2-1.8a.6.6 0 0 0 .1-1.1l-1.7-1a4.8 4.8 0 1 1-.2 5.4.9.9 0 0 0-1.5 1 7.8 7.8 0 1 0 5.8-11.9z" /></svg></span>{:else}<span class="ic ic--energy" title="energy" aria-label="energy">E</span>{/if}{/each}

<style>
  /* The non-mana icons ({T}, {Q}, {E}): 1:1 circular discs matching the inline
     mana pip rhythm so lines like "{T}: Add {G}." align cleanly. */
  .ic {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    box-sizing: border-box;
    width: var(--pip-inline-size, 14px);
    height: var(--pip-inline-size, 14px);
    aspect-ratio: 1 / 1;
    padding: 0;
    border-radius: 50%;
    font-family: var(--font-ui);
    font-size: var(--pip-inline-font, var(--t-10));
    font-weight: 700;
    line-height: 1;
    letter-spacing: 0;
    vertical-align: middle;
    box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.25), 0 1px 1px rgb(0 0 0 / 0.35);
  }
  .ic svg {
    width: var(--pip-inline-svg, 10px);
    height: var(--pip-inline-svg, 10px);
    display: block;
    flex: none;
  }
  .ic--tap {
    background: #cbc5b8;
    color: #191613;
  }
  .ic--untap {
    background: #1c1915;
    color: #efe9dc;
    box-shadow: inset 0 0 0 1px rgb(255 255 255 / 0.35), 0 1px 1px rgb(0 0 0 / 0.4);
  }
  .ic--energy {
    border: 1px solid var(--ink-dim);
    color: var(--ink-dim);
    background: transparent;
    box-shadow: none;
  }
</style>
