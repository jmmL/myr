import type { Option, PaymentAction, PotentialAction } from '../protocol';

/**
 * playwords names the ways to play one card as a player would: "Cast Burst
 * Lightning with Kicker", "Plainscycling {2}", "Play Boggart Bog". The wire
 * tells the ways apart by code words ("kicked1", "adventure_alt"), which other
 * tools read, so the wording happens here. Nothing here decides a rule: a way
 * it does not know keeps the server's own label.
 */

/** casts that are the only way to cast the card from where it is, so "Cast X" says it all */
const PLAIN: ReadonlySet<string> = new Set([
  '', 'mayplay', 'adventure_recast', 'warp_recast', 'plot_cast', 'foretell_cast', 'airbend_cast', 'prepared_copy', 'beam_me_up',
]);
/** casts of the card's other face, which has a name of its own */
const OTHER_FACE: ReadonlySet<string> = new Set(['modal_spell', 'adventure_alt', 'split_alt', 'room_alt', 'omen_alt', 'aftermath']);
/** the wire's word for a cast, and the ability the card prints for it */
const KEYWORD: Readonly<Record<string, string>> = {
  kicked: 'Kicker', multikicked: 'Multikicker', flashback: 'Flashback', overloaded: 'Overload', bestowed: 'Bestow', evoked: 'Evoke', entwined: 'Entwine',
  prototype: 'Prototype', emerged: 'Emerge', escape: 'Escape', buyback: 'Buyback', cleaved: 'Cleave', spectacle: 'Spectacle', warped: 'Warp', dashed: 'Dash', blitzed: 'Blitz', surged: 'Surge',
  impended: 'Impending', offspring: 'Offspring', bargained: 'Bargain', casualty: 'Casualty', conspired: 'Conspire', mutated: 'Mutate',
  retrace: 'Retrace', jumpstart: 'Jump-start', harmonize: 'Harmonize', mayhem: 'Mayhem', sneak: 'Sneak', 'web-slinging': 'Web-slinging',
};

/** special actions the wire sends as casts: the word comes first ("Plot Loan Shark") */
const ACTION: Readonly<Record<string, string>> = { plot: 'Plot', foretell: 'Foretell', suspend: 'Suspend' };

export type PlayOption = Pick<Option, 'kind' | 'label' | 'mode' | 'alt_cost_index' | 'obj'>;

export interface PlayWords {
  /** the menu row, with mana in braces as rules text has it */
  text: string;
  /** the one or two words of the button on the card itself */
  chip: string;
}

/** "Kicker {G} and/or {1}{U}": the costs of a card with two kickers, in the order the wire numbers them */
function kickers(rules: string): [string, string] | null {
  const m = rules.match(/^Kicker ((?:\{[^}]+\})+) and\/or ((?:\{[^}]+\})+)/m);
  return m ? [m[1], m[2]] : null;
}

/** the mana at the end of an ability's words: "Plainscycling 2", "Cycling G U R", "Reinforce 2—2 G" */
const BARE_MANA = /^([A-Z][A-Za-z' -]*?(?: \d+(?=—))?)(?: |—)((?:\d+|[WUBRGCX])(?: (?:\d+|[WUBRGCX]))*)$/;

function abilityWords(label: string, name: string): string {
  const text = label.startsWith(`${name}: `) ? label.slice(name.length + 2) : label;
  const m = text.match(BARE_MANA);
  return m ? `${m[1]} ${m[2].split(' ').map((s) => `{${s}}`).join('')}` : text;
}

/** the name the server gives the other face in its list of what the seat could play ("Cast Throw a Line") */
function otherFace(o: PlayOption, potential: readonly PotentialAction[]): string | null {
  const same = potential.find((a) => a.kind === 'cast' && a.obj === o.obj && a.mode === o.mode);
  return same?.label?.match(/^Cast (.+?)(?: \(aftermath\))?$/)?.[1] ?? null;
}

/**
 * playWords words option o of the card called name. rules is the card's
 * printed text, when the page has it: it says which kicker, and what an
 * alternative cost is.
 */
export function playWords(o: PlayOption, name: string, potential: readonly PotentialAction[] = [], rules = ''): PlayWords {
  if (o.kind === 'play_land') return { text: o.label.startsWith('Play ') ? o.label : `Play ${o.label}`, chip: 'Play' };
  if (o.kind !== 'cast') return { text: abilityWords(o.label, name), chip: '' };
  const cast = `Cast ${name}`;
  const mode = o.mode ?? '';
  const alt = o.alt_cost_index ?? 0;
  if (PLAIN.has(mode) && alt > 0) {
    // On dirac the card's own alternative is the first, and a free cast (Omniscience) comes after it.
    const instead = alt === 1 && mode === '' ? rules.match(/\bYou may ([^.\n]+) rather than pay this spell's mana cost/)?.[1] : undefined;
    return { text: instead ? `${cast}: ${instead}` : `${cast} (alternative cost${alt > 1 ? ` ${alt}` : ''})`, chip: alt > 1 ? `Other cost ${alt}` : 'Other cost' };
  }
  if (PLAIN.has(mode)) return { text: cast, chip: 'Cast' };
  if (ACTION[mode]) return { text: `${ACTION[mode]} ${name}`, chip: ACTION[mode] };
  if (OTHER_FACE.has(mode)) {
    const other = otherFace(o, potential);
    return other && other !== name ? { text: `Cast ${other}`, chip: other } : { text: o.label, chip: 'Other half' };
  }
  if (mode === 'kicked1' || mode === 'kicked2') {
    const at = mode === 'kicked1' ? 0 : 1;
    const which = kickers(rules)?.[at];
    return { text: which ? `${cast} with Kicker ${which}` : `${cast} with ${at === 0 ? 'First' : 'Second'} Kicker`, chip: `Kicker ${at + 1}` };
  }
  if (mode === 'kickedboth') return { text: `${cast} with Both Kickers`, chip: 'Both' };
  // The dirac engine sends an emerge cast under the as-though-it-had-flash word.
  if (mode === 'mayflash') {
    return /^Emerge\b/m.test(rules) ? { text: `${cast} with Emerge`, chip: 'Emerge' } : { text: `${cast} (other way)`, chip: 'Other way' };
  }
  // The engine sends each of these as a kicked cast.
  const keyword = mode === 'kicked' ? rules.match(/^(Squad|Replicate|Multikicker)\b/m)?.[1] ?? 'Kicker' : KEYWORD[mode];
  return keyword ? { text: `${cast} with ${keyword}`, chip: keyword } : { text: o.label, chip: mode.charAt(0).toUpperCase() + mode.slice(1).replaceAll('_', ' ') };
}

/** needsRules reports whether playWords says more of o with the card's printed text at hand. */
export function needsRules(o: PlayOption): boolean {
  return o.kind === 'cast' && ((o.alt_cost_index ?? 0) > 0 || o.mode === 'kicked' || o.mode === 'kicked1' || o.mode === 'kicked2' || o.mode === 'mayflash');
}

/** The ending the server gives the name of a planned cast that is not the plain one: "Nulldrifter (evoked)". */
const WAY = / \((?:alternative cost(?: (\d+))?|([a-z][a-z0-9_-]*))\)$/;

/**
 * plannedOption is a planned cast as the option it stands for. The plan has no
 * word for its way, so a card that can only be evoked read as a plain cast.
 */
export function plannedOption(action: Pick<PaymentAction, 'label' | 'cast'>): PlayOption {
  const way = action.label.match(WAY);
  const mode = way?.[2] ?? action.cast.mode ?? '';
  return { kind: 'cast', label: action.label, obj: action.cast.object, mode, alt_cost_index: way && !way[2] ? Number(way[1] ?? 1) : 0 };
}

/**
 * unpaidPlays are the ways to play card id that only their cost keeps from
 * being offered, as the engine lists them. Without a cost named it is not
 * known to be the reason, and the way is left out.
 */
export function unpaidPlays(potential: readonly PotentialAction[], id: number): PotentialAction[] {
  return potential.filter((a) => a.obj === id && a.payable === false && (!!a.cost || (a.alt_cost_index ?? 0) > 0));
}

export function unpaidOption(a: PotentialAction): PlayOption {
  return { kind: a.kind, label: a.label ?? '', mode: a.mode, alt_cost_index: a.alt_cost_index, obj: a.obj ?? 0 };
}

const braces = (mana: string): string => mana.split(' ').map((m) => `{${m}}`).join('');

/** unpaidReason is why a way can't be used now: "{3}{W}{W} Needs {W} More". An ability's own words hold its cost already. */
export function unpaidReason(a: PotentialAction): string {
  const missing = a.missing ?? '';
  const why = missing === '' ? 'Can\'t Pay' : /^\d+$/.test(missing) ? `Needs ${missing} More Mana` : `Needs ${braces(missing)} More`;
  return a.kind === 'cast' && a.cost ? `${braces(a.cost)} ${why}` : why;
}

const RANK: Readonly<Record<string, number>> = { cast: 0, play_land: 1 };

/** inMenuOrder puts a card's casts first, then its land, then what else it does from the hand. */
export function inMenuOrder<T extends Pick<Option, 'kind'>>(list: readonly T[]): T[] {
  return [...list].sort((a, b) => (RANK[a.kind] ?? 2) - (RANK[b.kind] ?? 2));
}
