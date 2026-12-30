import { manaSymbols, type ManaColour } from './mana';

const COLOUR_ORDER: readonly ManaColour[] = ['W', 'U', 'B', 'R', 'G'];

const COLOUR_HEX: Record<ManaColour, { border: string; body: string; head: string }> = {
  W: { border: '#e8dec5', body: '#3e392d', head: '#59523f' },
  U: { border: '#3b8ce0', body: '#142f4f', head: '#1d4675' },
  B: { border: '#4a4452', body: '#141317', head: '#211e26' },
  R: { border: '#de4d3f', body: '#471a16', head: '#6b2720' },
  G: { border: '#3da661', body: '#153622', head: '#1f5434' },
};

const LAND_COLOUR: Record<string, ManaColour> = {
  Plains: 'W',
  Island: 'U',
  Swamp: 'B',
  Mountain: 'R',
  Forest: 'G',
};

/**
 * Normalises Scryfall braced notation ("{1}{U}{B}") and Forge space-separated
 * notation ("1 U B") into the space-separated form `manaSymbols` parses.
 */
export function normaliseManaCost(cost: string): string {
  return cost.replace(/\{([^}]+)\}/g, '$1 ').replace(/\s+/g, ' ').trim();
}

/**
 * Extracts ordered WUBRG colours from a mana cost string (Forge or Scryfall
 * notation), falling back to basic land subtypes when a land has no cost.
 */
export function cardColours(cost: string, types: string, name: string): ManaColour[] {
  const seen = new Set<ManaColour>();
  for (const sym of manaSymbols(normaliseManaCost(cost))) {
    if (sym.kind === 'colour' || sym.kind === 'twobrid' || sym.kind === 'phyrexian') {
      seen.add(sym.colour);
    } else if (sym.kind === 'hybrid' || sym.kind === 'phyrexianHybrid') {
      if (sym.a !== 'C') seen.add(sym.a);
      if (sym.b !== 'C') seen.add(sym.b);
    }
  }
  if (seen.size === 0 && types.includes('Land')) {
    for (const [land, col] of Object.entries(LAND_COLOUR)) {
      if (types.includes(land) || name.includes(land)) seen.add(col);
    }
  }
  return COLOUR_ORDER.filter((c) => seen.has(c));
}

export interface CardFrame {
  colours: ManaColour[];
  isMulti: boolean;
  /** Inline CSS custom properties for CardImage vector frames. */
  vectorStyle: string;
  /** CSS background value for CardTile battlefield borders. */
  tileBorder: string;
}

/**
 * Computes consistent frame styling for both vector cards (CardImage) and
 * battlefield art tiles (CardTile). Several colours run left to
 * right. A devoid card is colourless, whatever its cost.
 */
export function cardFrame(cost: string, types: string, name: string, isDevoid = false): CardFrame {
  const colours = cardColours(cost, types, name);

  if (!isDevoid && colours.length >= 2) {
    const borders = colours.map((k) => COLOUR_HEX[k].border).join(', ');
    const bodies = colours.map((k) => COLOUR_HEX[k].body).join(', ');
    const heads = colours.map((k) => COLOUR_HEX[k].head).join(', ');
    return {
      colours,
      isMulti: true,
      vectorStyle: `--frame-a:${COLOUR_HEX[colours[0]].border};--frame-b:${COLOUR_HEX[colours[colours.length - 1]].border};--frame-bg:linear-gradient(90deg, ${borders});--body-bg:linear-gradient(90deg, ${bodies});--head-bg:linear-gradient(90deg, ${heads});--frame-gold:#cfa756`,
      tileBorder: `linear-gradient(90deg, ${borders})`,
    };
  }

  if (!isDevoid && colours.length === 1) {
    const c = COLOUR_HEX[colours[0]];
    return {
      colours,
      isMulti: false,
      vectorStyle: `--frame-a:${c.border};--frame-b:${c.border};--frame-bg:${c.border};--body-bg:${c.body};--head-bg:${c.head};--frame-gold:${c.border}`,
      tileBorder: c.border,
    };
  }

  if (types.includes('Land')) {
    return {
      colours,
      isMulti: false,
      vectorStyle: '--frame-a:#9c8667;--frame-b:#76644a;--frame-bg:linear-gradient(135deg, #9c8667, #6b5a42);--body-bg:#332b21;--head-bg:#4a3d2f;--frame-gold:#9c8667',
      tileBorder: '#9c8667',
    };
  }

  return {
    colours,
    isMulti: false,
    vectorStyle: '--frame-a:#888e99;--frame-b:#616670;--frame-bg:#747984;--body-bg:#24272e;--head-bg:#343842;--frame-gold:#888e99',
    tileBorder: '#7d828c',
  };
}
