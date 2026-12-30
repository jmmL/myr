import type { Option, PotentialAction } from '../protocol';
import type { TileOptions } from './cardoptions';
import { promptWords } from './prompts/words';

/**
 * abilityrows words a permanent's abilities for the board: what each costs,
 * what it does and whether it can be used now. The cost is a lexical reading
 * of the wire's Forge notation ("1 T Sac<1/CARDNAME>"); nothing here decides
 * a rule.
 */

/** the option kinds that are a play a permanent offers, rather than an answer to a question */
const ABILITY_KINDS: ReadonlySet<string> = new Set(['ability', 'granted', 'unlock', 'turn_face_up', 'specialize']);

export interface AbilityCost {
  /** the mana part, in the notation ManaSymbols reads */
  mana: string;
  tap: boolean;
  /** a planeswalker's "+1", "−3" or "0" */
  loyalty: string | null;
  /** everything else, as the card words it */
  words: string[];
}

const COUNT_WORDS = ['no', 'a', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];

/** "1/Creature.Other;another creature" to "another creature", "2/Land" to "two lands", "1/CARDNAME" to "this" */
function things(arg: string): string {
  const [n, what = '', words] = arg.split(/[/;]/);
  if (what === 'CARDNAME' || what === 'NICKNAME') return 'this';
  if (words) return words;
  const noun = (what.split(/[.+,]/)[0] || 'card').toLowerCase();
  const count = Number(n);
  if (count === 1) return `${/^[aeiou]/.test(noun) ? 'an' : 'a'} ${noun}`;
  return `${COUNT_WORDS[count] ?? n} ${noun}s`;
}

export function abilityCost(cost: string | undefined): AbilityCost {
  const out: AbilityCost = { mana: '', tap: false, loyalty: null, words: [] };
  const mana: string[] = [];
  // An argument can hold spaces ("Sac<1/Creature;another creature>").
  for (const token of cost?.match(/[A-Za-z]+<[^>]*>|\S+/g) ?? []) {
    const [, name, arg] = token.match(/^([A-Za-z]+)<([^>]*)>$/) ?? [];
    if (name === undefined) {
      if (token === 'T') out.tap = true;
      else if (token === 'Q' || token === 'Untap') out.words.push('Untap this');
      else if (/^(\d+|[WUBRGCSXYZ]|[WUBRGCP2/]+)$/.test(token)) mana.push(token);
      else if (token === 'Exert') out.words.push('Exert this');
      else if (token !== 'no' && token !== 'cost') out.words.push('Another cost');
      continue;
    }
    const n = arg.split('/')[0];
    const loyalty = /\/LOYALTY\b/.test(arg);
    if (loyalty && (name === 'AddCounter' || name === 'SubCounter')) {
      out.loyalty = n === '0' ? '0' : `${name === 'AddCounter' ? '+' : '−'}${n}`;
      continue;
    }
    out.words.push(
      name === 'Sac' ? `Sacrifice ${things(arg)}`
      : name === 'PayLife' ? `Pay ${n} life`
      : name === 'PayEnergy' ? `Pay ${n} energy`
      : name === 'Discard' ? `Discard ${things(arg)}`
      : name === 'SubCounter' ? n === '1' ? 'Remove a counter' : `Remove ${n} counters`
      : name === 'AddCounter' ? n === '1' ? 'Put a counter on this' : `Put ${n} counters on this`
      : name === 'tapXType' ? `Tap ${things(arg)}`
      : name === 'Return' ? `Return ${things(arg)} to hand`
      : name.startsWith('Exile') ? `Exile ${things(arg)}`
      : 'Another cost',
    );
  }
  out.mana = mana.join(' ');
  return out;
}

export interface AbilityRow {
  key: string;
  cost: AbilityCost;
  /** what it does, without the card's own name in front */
  text: string;
  /** the option to post, or null for an ability the mana does not reach yet */
  option: Option | null;
  later: PotentialAction | null;
}

/** isManaSacrifice: "Sacrifice Eldrazi Spawn: add {C}", a mana ability that spends the permanent, so it is listed and never a direct tap */
const isManaSacrifice = (o: { kind: string; label?: string }) => o.kind === 'activate' && /^Sacrifice .+: add /.test(o.label ?? '');
/** isManaExert: "Exert Arena of Glory: add {R}{R} (haste for a creature)", listed for the same reason: the land stays tapped a turn */
const isManaExert = (o: { kind: string; label?: string }) => o.kind === 'activate' && /^Exert .+: add /.test(o.label ?? '');
const isManaPlay = (o: { kind: string; label?: string }) => isManaSacrifice(o) || isManaExert(o);

/** abilityText drops the "<card name>: " the wire puts before an ability's words; a mana tap reads "Tap for mana". */
export function abilityText(o: { kind: string; label?: string }): string {
  const label = o.label ?? 'Ability';
  if (o.kind === 'activate' && !isManaPlay(o)) return label.replace(/^Tap .+ for mana/, 'Tap for mana');
  const colon = label.indexOf(': ');
  const text = promptWords(colon >= 0 ? label.slice(colon + 2) : label);
  return o.kind === 'activate' ? text.replace(/^add/, 'Add') : text;
}

/**
 * abilityRows lists a tile's abilities, or null when it offers something else
 * (an attack, a target, a cast beside an ability), which keeps its own marks.
 * Interchangeable copies in a pile offer the same thing once each: one row.
 */
export function abilityRows(tile: Pick<TileOptions, 'list' | 'later'>): AbilityRow[] | null {
  const later = tile.later ?? [];
  if (!tile.list.every((o) => ABILITY_KINDS.has(o.kind) || o.kind === 'activate')) return null;
  if (!tile.list.some((o) => ABILITY_KINDS.has(o.kind) || isManaPlay(o)) && !later.some((a) => ABILITY_KINDS.has(a.kind))) return null;
  const rows = new Map<string, AbilityRow>();
  const add = (o: { kind: string; label?: string; ability?: number; mode?: string; cost?: string }, option: Option | null, from: PotentialAction | null) => {
    const key = `${o.kind}|${o.ability ?? 0}|${o.mode ?? ''}|${o.label ?? ''}`;
    if (rows.has(key)) return;
    // A mana tap's cost is the tap its own words name.
    rows.set(key, { key, cost: abilityCost(isManaSacrifice(o) ? 'Sac<1/CARDNAME>' : isManaExert(o) ? 'R T Exert' : o.kind === 'activate' && !o.cost ? 'T' : o.cost), text: abilityText(o), option, later: from });
  };
  for (const o of tile.list) add(o, o, null);
  for (const a of later) add(a, null, a);
  return [...rows.values()];
}

/** printedCost reads a printed cost ("{3}, {T}, Sacrifice this creature", "−2"), or null when the words are no cost. */
function printedCost(words: string): AbilityCost | null {
  const out: AbilityCost = { mana: '', tap: false, loyalty: null, words: [] };
  if (/^[+−-]?\d+$/.test(words)) return { ...out, loyalty: words.replace('-', '−') };
  for (const part of words.split(', ')) {
    if (part === '{T}') out.tap = true;
    else if (/^(\{[^}]+\})+$/.test(part) && part !== '{Q}') out.mana = part.slice(1, -1).split('}{').join(' ');
    else if (/^(Sacrifice|Pay|Discard|Remove|Put|Tap|Untap|Return|Exile|Exert|Reveal|Mill|\{Q\})/.test(part)) out.words.push(part === '{Q}' ? 'Untap this' : part);
    else if (out.words.length > 0) out.words[out.words.length - 1] += `, ${part}`;
    else return null;
  }
  return out;
}

const sameWords = (text: string, name: string) =>
  text.split(name).join('~').replace(/\bthis (creature|land|artifact|enchantment|permanent|equipment|aura|vehicle|token|planeswalker)\b/gi, '~').replace(/[^a-z0-9~+/]+/gi, ' ').trim().toLowerCase();
const sameCost = (c: AbilityCost) => `${c.mana.split(' ').sort().join(' ')}|${c.tap}|${c.loyalty}`;

/**
 * restingAbilities lists the printed abilities the game is not offering now,
 * from the card's own text, so an opened list shows all a creature can do.
 * Mana taps and abilities used from the hand or graveyard are left out. The
 * text is only trusted when every offered row is found in it: a copied,
 * changed or granted ability answers an empty list, never a wrong "not now".
 */
export function restingAbilities(name: string, oracleText: string | undefined, offered: readonly AbilityRow[]): AbilityRow[] {
  const lines: AbilityRow[] = [];
  for (const line of (oracleText ?? '').replace(/\s*\([^)]*\)/g, '').split('\n')) {
    const colon = line.indexOf(': ');
    if (colon < 0) continue;
    // An ability word stands before the cost: "Metalcraft — {T}: ...".
    const cost = printedCost(line.slice(0, colon).replace(/^[^{:]* — /, '').replace(/^\[(.*)\]$/, '$1'));
    const text = line.slice(colon + 2);
    if (!cost || /^Add\b/.test(text) || cost.words.some((w) => /\bthis card\b/.test(w)) || /\b(this card|it) from your (graveyard|hand)\b/i.test(text) || text.includes(`${name} from your graveyard`)) continue;
    lines.push({ key: `rest|${lines.length}`, cost, text, option: null, later: null });
  }
  for (const row of offered) {
    if (row.option?.kind === 'activate') continue;
    let at = lines.findIndex((l) => sameWords(l.text, name) === sameWords(row.text, name));
    // Reworded text still matches by its mana, tap or loyalty, if only one line has that cost.
    if (at < 0 && (row.cost.mana || row.cost.tap || row.cost.loyalty !== null)) {
      const same = lines.filter((l) => sameCost(l.cost) === sameCost(row.cost));
      if (same.length === 1) at = lines.indexOf(same[0]);
    }
    if (at < 0) return [];
    lines.splice(at, 1);
  }
  return lines;
}
