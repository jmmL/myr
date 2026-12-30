<script lang="ts">
  import { manaSymbols, type ManaSymbol } from '../lib/mana';

  /**
   * Renders a Forge-notation mana cost as pips; unrecognised notation renders
   * nothing rather than guessing.
   *
   * Colour is not decoration here. The design system's rule is that a
   * saturated colour means mana, card colour or seat identity, and mana is the
   * sport's native language: a player reads a red pip faster than the letter
   * R. So each pip wears its own mana identity, hybrids wear both halves
   * split on the diagonal the printed symbol uses, and generic costs stay
   * stone-coloured because generic mana has no colour to claim.
   *
   * The class is picked from the SYMBOL's own letters — a lexical mapping of
   * wire notation to the palette. Nothing here decides what a cost does.
   *
   * `size` is a sizing variant, not a semantic one: 'cost' is the 15px pip a
   * mana cost wears, 'inline' is the 12px pip that sits inside running 12px
   * oracle text (the hover panel's printed card). The colour and hybrid
   * classes are the same in both — a {B} in oracle text and a B in a cost
   * wear the same mana identity at different sizes.
   */
  let { cost, size = 'cost' }: { cost: string; size?: 'cost' | 'inline' } = $props();

  const symbols = $derived(manaSymbols(cost));

  const COLOUR: Record<string, string> = { W: 'w', U: 'u', B: 'b', R: 'r', G: 'g', C: 'c' };

  /** kind maps a parsed symbol to its pip class: a single colour, a two-colour hybrid, or generic. */
  function kind(s: ManaSymbol): string {
    switch (s.kind) {
      case 'colour': return `p-${COLOUR[s.colour]}`;
      case 'colourless': return 'p-c';
      case 'snow':
      case 'variable':
      case 'generic':
      case 'unknown': return 'p-x';
      case 'twobrid': return `p-split p-x-${COLOUR[s.colour]}`;
      case 'phyrexian': return `p-split p-${COLOUR[s.colour]}-x`;
      case 'phyrexianHybrid': return `p-split p-${COLOUR[s.a]}-${COLOUR[s.b]}`;
      case 'hybrid': {
        // colourless halves have no gradient class; fall back to a defined stone disc rather than a half-empty pip.
        if (s.a === 'C' || s.b === 'C') return 'p-x';
        return `p-split p-${COLOUR[s.a]}-${COLOUR[s.b]}`;
      }
    }
  }
</script>

{#if symbols.length}
  <span class="mana-symbols" class:mana-symbols--inline={size === 'inline'}>
    {#each symbols as s, i (i)}
      <span class="pip {kind(s)}" class:wide={s.text.length > 1} title={s.text} aria-label={s.text}>
        {#if s.kind === 'colour' && s.colour === 'W'}
          <!-- White: crisp 8-ray radiant sun centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <circle cx="12" cy="12" r="4.6" />
            <polygon points="12,1.6 13.5,5.8 10.5,5.8" />
            <polygon points="12,22.4 10.5,18.2 13.5,18.2" />
            <polygon points="1.6,12 5.8,10.5 5.8,13.5" />
            <polygon points="22.4,12 18.2,13.5 18.2,10.5" />
            <polygon points="4.6,4.6 8.4,6.6 6.6,8.4" />
            <polygon points="19.4,4.6 17.4,8.4 15.6,6.6" />
            <polygon points="19.4,19.4 15.6,17.4 17.4,15.6" />
            <polygon points="4.6,19.4 6.6,15.6 8.4,17.4" />
          </svg>
        {:else if s.kind === 'colour' && s.colour === 'U'}
          <!-- Blue: sculpted teardrop optically centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path transform="translate(0,-0.35)" d="M12 2.4c0 0-6.6 7.5-6.6 12.1a6.6 6.6 0 0 0 13.2 0C18.6 9.9 12 2.4 12 2.4zm-1.8 14.3a3.6 3.6 0 0 1-2.4-3.1c0-.5.4-.8.8-.7.4.1.6.4.6.8.1 1 .7 1.7 1.5 2 .4.1.5.5.3.8-.1.3-.5.4-.8.2z" />
          </svg>
        {:else if s.kind === 'colour' && s.colour === 'B'}
          <!-- Black: bold sculpted skull centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path transform="translate(0,1.1)" d="M12 2.4c-4.7 0-8.1 3.2-8.1 7.3 0 2.5 1.2 4.6 3.1 5.8l.3 2.7c.1.7.6 1.2 1.3 1.2h.9v-1.9h1.1v1.9h2.8v-1.9h1.1v1.9h.9c.7 0 1.2-.5 1.3-1.2l.3-2.7c1.9-1.2 3.1-3.3 3.1-5.8 0-4.1-3.4-7.3-8.1-7.3zM8.6 12.2a2.1 2.1 0 1 1 0-4.2 2.1 2.1 0 0 1 0 4.2zm3.4 2.7-1.2-1.8h2.4L12 14.9zm3.4-2.7a2.1 2.1 0 1 1 0-4.2 2.1 2.1 0 0 1 0 4.2z" />
          </svg>
        {:else if s.kind === 'colour' && s.colour === 'R'}
          <!-- Red: dynamic sculpted flame optically centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path transform="translate(0.15,-0.45)" d="M13.5 2.1c.6 2.9-.9 4.7-1.3 6.6-.2 1 .2 2 1.1 2.3-.3-1.4.8-2.8 2.2-3.5-.1 1.6 1.3 2.5 2.1 4.1.6 1.2.9 2.5.8 3.9-.3 3.6-3.1 6.3-6.7 6.3-3.8 0-6.7-2.9-6.7-6.7 0-2.8 1.5-4.9 3.1-6.9 1.6-2 3.7-3.9 5.4-6.1zm-1.9 11.4c-.7 1.1-1.9 2-1.9 3.4 0 1.3 1 2.3 2.2 2.3 1.4 0 2.4-1.1 2.4-2.5 0-1.4-.9-2.4-1.6-3.2-.3-.4-.8-.4-1.1 0z" />
          </svg>
        {:else if s.kind === 'colour' && s.colour === 'G'}
          <!-- Green: iconic broad-canopy tree centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path transform="translate(0,-0.1)" d="M12 2.4a5.1 5.1 0 0 0-4.8 3.5A4.6 4.6 0 0 0 4.6 14a4.2 4.2 0 0 0 5.3 1.2l.4 2.9c-.2 1.3-1 2.2-2.4 2.8v1h8.2v-1c-1.4-.6-2.2-1.5-2.4-2.8l.4-2.9a4.2 4.2 0 0 0 5.3-1.2 4.6 4.6 0 0 0-2.6-8.1A5.1 5.1 0 0 0 12 2.4z" />
          </svg>
        {:else if s.kind === 'colourless'}
          <!-- Colourless: Wastes concave four-point star diamond centered at (12,12) -->
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M12 2c1.2 4.8 5.2 8.8 10 10-4.8 1.2-8.8 5.2-10 10-1.2-4.8-5.2-8.8-10-10 4.8-1.2 8.8-5.2 10-10zm0 5.3a7.9 7.9 0 0 1-4.7 4.7 7.9 7.9 0 0 1 4.7 4.7 7.9 7.9 0 0 1 4.7-4.7 7.9 7.9 0 0 1-4.7-4.7z" />
          </svg>
        {:else}
          <span class="pip__glyph" class:pip__glyph--one={s.text === '1'}>{s.text}</span>
        {/if}
      </span>
    {/each}
  </span>
{/if}

<style>
  .mana-symbols {
    display: inline-flex;
    gap: 2px;
    vertical-align: middle;
    flex: none;
  }
  /* A pip is a disc, the way the printed symbol is, and it holds its size
     against the surrounding type rather than scaling with it into
     illegibility: 11px is the floor at which a letter inside a 15px disc
     stays a letter. */
  .pip {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: none;
    box-sizing: border-box;
    width: 16px;
    height: 16px;
    padding: 0;
    aspect-ratio: 1 / 1;
    border-radius: 50%;
    font-family: var(--font-ui);
    font-size: var(--t-10);
    font-weight: 700;
    font-variant-numeric: normal;
    line-height: 1;
    letter-spacing: 0;
    box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.25), 0 1px 1px rgb(0 0 0 / 0.35);
  }
  .pip svg {
    width: 12px;
    height: 12px;
    margin: 0;
    display: block;
    flex: none;
  }
  .pip__glyph {
    display: block;
    line-height: 1;
    transform: translateY(-0.03em);
  }
  .pip__glyph--one {
    /* SF Pro's '1' ink sits ~0.32px left of its advance center at 10px. */
    transform: translate(0.04em, -0.03em);
  }
  .pip.wide {
    width: auto;
    min-width: 16px;
    aspect-ratio: auto;
    padding: 0 3px;
    border-radius: 999px;
    letter-spacing: -0.04em;
  }

  /* Inline variant: perfect 1:1 circle sized for running text and compact
     card headers. Exact even-integer delta (14 - 10 = 4 -> 2px per side)
     prevents subpixel rounding from nudging icons down-right. */
  .mana-symbols--inline {
    gap: 1.5px;
  }
  .mana-symbols--inline .pip {
    width: var(--pip-inline-size, 14px);
    height: var(--pip-inline-size, 14px);
    font-size: var(--pip-inline-font, var(--t-10));
    padding: 0;
  }
  .mana-symbols--inline .pip.wide {
    width: auto;
    min-width: var(--pip-inline-size, 14px);
    aspect-ratio: auto;
    padding: 0 2px;
  }
  .mana-symbols--inline .pip svg {
    width: var(--pip-inline-svg, 10px);
    height: var(--pip-inline-svg, 10px);
  }

  /* Dark glyph on a light disc is how every printed mana symbol is drawn, and
     it is also the higher-contrast choice for W, U, G, C and generic. Black
     and red are the two whose tokens are dark enough that the glyph has to
     invert instead. */
  .p-w { background: var(--mana-w); color: #2b2416; }
  .p-u { background: #3b8ce0; color: #0c1f38; }
  .p-g { background: #3da661; color: #0d2a18; }
  .p-c { background: #b2afa9; color: #1e1c18; }
  .p-b { background: #2c2633; color: #f2eef6; }
  .p-r { background: #d64538; color: #fff4ef; }
  /* Generic and X are stone: no colour to claim, so none is given. */
  .p-x { background: var(--ink-faint); color: var(--felt-sunk); }

  /* A hybrid wears both halves, split on the printed symbol's diagonal. */
  .p-split { color: var(--felt-sunk); }
  .p-w-u { background: linear-gradient(135deg, var(--mana-w) 50%, var(--mana-u) 50%); }
  .p-w-b { background: linear-gradient(135deg, var(--mana-w) 50%, var(--mana-b) 50%); }
  .p-u-b { background: linear-gradient(135deg, var(--mana-u) 50%, var(--mana-b) 50%); }
  .p-u-r { background: linear-gradient(135deg, var(--mana-u) 50%, var(--mana-r) 50%); }
  .p-b-r { background: linear-gradient(135deg, var(--mana-b) 50%, var(--mana-r) 50%); }
  .p-b-g { background: linear-gradient(135deg, var(--mana-b) 50%, var(--mana-g) 50%); }
  .p-r-g { background: linear-gradient(135deg, var(--mana-r) 50%, var(--mana-g) 50%); }
  .p-r-w { background: linear-gradient(135deg, var(--mana-r) 50%, var(--mana-w) 50%); }
  .p-g-w { background: linear-gradient(135deg, var(--mana-g) 50%, var(--mana-w) 50%); }
  .p-g-u { background: linear-gradient(135deg, var(--mana-g) 50%, var(--mana-u) 50%); }
  /* Two-brid (2/R) and Phyrexian (W/P): the half with no mana identity of its
     own stays stone, so the coloured half still reads. */
  .p-x-w { background: linear-gradient(135deg, var(--ink-faint) 50%, var(--mana-w) 50%); }
  .p-x-u { background: linear-gradient(135deg, var(--ink-faint) 50%, var(--mana-u) 50%); }
  .p-x-b { background: linear-gradient(135deg, var(--ink-faint) 50%, var(--mana-b) 50%); color: var(--mana-w); }
  .p-x-r { background: linear-gradient(135deg, var(--ink-faint) 50%, var(--mana-r) 50%); }
  .p-x-g { background: linear-gradient(135deg, var(--ink-faint) 50%, var(--mana-g) 50%); }
  .p-w-x { background: linear-gradient(135deg, var(--mana-w) 50%, var(--ink-faint) 50%); }
  .p-u-x { background: linear-gradient(135deg, var(--mana-u) 50%, var(--ink-faint) 50%); }
  .p-b-x { background: linear-gradient(135deg, var(--mana-b) 50%, var(--ink-faint) 50%); color: var(--mana-w); }
  .p-r-x { background: linear-gradient(135deg, var(--mana-r) 50%, var(--ink-faint) 50%); }
  .p-g-x { background: linear-gradient(135deg, var(--mana-g) 50%, var(--ink-faint) 50%); }
  .p-x-x { background: var(--ink-faint); color: var(--felt-sunk); }
</style>
