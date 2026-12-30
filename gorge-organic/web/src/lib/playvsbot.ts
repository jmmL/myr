import { createGame, type CreateGame, type DeckInfo } from './api';
import { withBase } from './basepath';
import type { SeatInfo } from '../protocol';

/** deckLabel is a deck as the pickers list it; a refused deck reads why. */
const COLOUR: Record<string, string> = { W: 'White', U: 'Blue', B: 'Black', R: 'Red', G: 'Green' };
const colours = (s: string): string => [...s].map((c) => COLOUR[c]).join('-');

/**
 * deckTitle is a deck's name in words. The draft decks are filed by code
 * (Trophy_006_FDN_top_23758_UBpW: set, number, colours, splash after the p; MH3_all_0123f7a73289b0_WBG: a code for
 * the number, shortened to its start and its last digit, which tells two builds of one draft apart);
 * any other name is left as it is.
 */
export function deckTitle(name: string): string {
  const m = /^(Trophy_)?(?:\d+_)?[A-Z0-9]{3}_(?:top_0*(\d+)|all_([0-9a-f]{3})[0-9a-f]*([0-9a-f]))_([WUBRG]+)(?:p([WUBRG]+))?$/.exec(name);
  if (!m) return name;
  const number = m[2] ?? parseInt(m[3] + m[4], 16);
  return `${colours(m[5])}${m[6] ? `, splash ${colours(m[6])}` : ''}${m[1] ? ', trophy deck' : ''} (${number})`;
}

export function deckLabel(d: DeckInfo): string {
  if (d.refused) return `${deckTitle(d.name)} — ${d.refused}`;
  const details = [d.archetype, d.commander ? `Commander: ${d.commander}` : ''].filter(Boolean);
  return details.length === 0 ? deckTitle(d.name) : `${deckTitle(d.name)} — ${details.join(' · ')}`;
}

/**
 * deckCardSet is a deck's card set (FDN, MH3), read from the set code in its name (FDN_top_00001_WB,
 * Trophy_FDN_top_..., MH3_all_0123f7a73289b0_WBG); '' when the name carries none. The lobby's card set toggle groups by it.
 */
export function deckCardSet(d: DeckInfo): string {
  const set = /(?:^|_)([A-Z0-9]{3})_(?:top|all)_/;
  const m = set.exec(d.name) ?? set.exec(d.id);
  return m ? m[1] : '';
}

/** policyCardSet is a bot's card set from its name's "<set>-" prefix (mh3-po is MH3); '' when it has none. */
export function policyCardSet(name: string, sets: readonly string[]): string {
  const i = name.indexOf('-');
  const p = i > 0 ? name.slice(0, i).toUpperCase() : '';
  return sets.includes(p) ? p : '';
}

/**
 * cardSets lists the card sets of the constructed decks for the toggle: sets no bot claims by prefix first (the
 * server's own set, whose bots carry no prefix), then the rest alphabetically. Decks with no set are left out.
 */
export function cardSets(decks: readonly DeckInfo[], policies: readonly { name: string }[]): string[] {
  const all = [...new Set(decks.map(deckCardSet).filter(Boolean))].sort();
  const claimed = new Set(policies.map((p) => policyCardSet(p.name, all)).filter(Boolean));
  return [...all.filter((s) => !claimed.has(s)), ...all.filter((s) => claimed.has(s))];
}

const SET_NAMES: Record<string, string> = { FDN: 'Foundations', MH3: 'Modern Horizons 3' };
/** setName is a card set's name in words, or its code when it has none here. */
export const setName = (code: string): string => SET_NAMES[code] ?? code;

/** The last choices made in the lobby, so another game of the same kind is one click. */
export interface LobbyChoice {
  set: string;
  human: string;
  bot: string;
  policy: string;
  mulligans: number;
  /** false once a person has turned Smooth Opening Hands off */
  smooth?: boolean;
}
const CHOICE_KEY = 'gorge.lobby.choice';
export function loadChoice(storage: Pick<Storage, 'getItem'> | null): Partial<LobbyChoice> {
  try {
    const v: unknown = JSON.parse(storage?.getItem(CHOICE_KEY) ?? 'null');
    return typeof v === 'object' && v !== null ? (v as Partial<LobbyChoice>) : {};
  } catch {
    return {};
  }
}
export function saveChoice(storage: Pick<Storage, 'setItem'> | null, c: LobbyChoice): void {
  try {
    storage?.setItem(CHOICE_KEY, JSON.stringify(c));
  } catch {
    // Storage may be full or refused; the lobby just forgets.
  }
}

/** The formats the play-vs-bot entry point offers, in the order shown. */
export const VS_BOT_FORMATS = [
  { value: 'commander', label: 'Commander' },
  { value: 'constructed', label: 'Constructed' },
] as const;
export type VsBotFormat = (typeof VS_BOT_FORMATS)[number]['value'];

/** The mulligan allowances the play-vs-bot entry point offers: 0 (no pre-game round) through 6 (down to a one-card hand), the default. */
export const VS_BOT_MULLIGANS = [0, 1, 2, 3, 4, 5, 6] as const;
export type VsBotMulligans = (typeof VS_BOT_MULLIGANS)[number];

/** The hand smoother of a game with Smooth Opening Hands on: each seven is picked from this many shuffles. */
const HAND_SMOOTHER = 3;

/**
 * smoothing is the request's part for Smooth Opening Hands. A Constructed game always says which, on or off: a page that
 * keeps a game as its request and seed deals it again from them, and must not depend on a default.
 */
export function smoothing(format: string, smooth: boolean): { hand_smoother?: number } {
  return format === 'constructed' ? { hand_smoother: smooth ? HAND_SMOOTHER : 0 } : {};
}

/** The seat counts the play-vs-bot entry point offers for Commander: 2 is a duel, 3 and 4 are pods (one human, bots in the rest). */
export const VS_BOT_SEATS = [2, 3, 4] as const;
export type VsBotSeats = (typeof VS_BOT_SEATS)[number];

/** The largest pasted decklist the client sends, in UTF-8 bytes; the server's own bound for one seat's text. */
export const MAX_DECK_TEXT_BYTES = 65536;

/** deckTextTooLong reports a pasted list over MAX_DECK_TEXT_BYTES. It is the only check the client makes: legality is the server's. */
export function deckTextTooLong(s: string): boolean {
  return new TextEncoder().encode(s).length > MAX_DECK_TEXT_BYTES;
}

/**
 * startPlayVsBot asks the server to seat the player against a bot in the
 * given format and returns the base-relative join path to follow. It is the
 * pure half of the landing-page action (the side-effect — actually
 * navigating — stays in the component), so it is testable without a DOM: a
 * success returns the join path, a server rejection throws the ApiError the
 * calling component renders.
 *
 * mulligans is the per-game London allowance. It is always sent: the
 * entry point's default of 6 (mulligan down to one card) is a client choice,
 * independent of the server's -mulligans flag for its own tables.
 *
 * botPolicy names the opponent's hosted policy; empty keeps the server's
 * default (-bot-policy), exactly as an omitted deck id keeps random.
 *
 * pairedBot chooses the table's paired bot; empty keeps the server's default.
 *
 * seats above 2 asks for a pod with one human seat: the deck ids are not
 * sent (the server deals pod decks from its Commander pool and refuses
 * bot_deck there), and seats/humans follow the other keys. At 2 the body is
 * the duel body, with no seats key at all.
 *
 * deckText is the player's own pasted decklist. When it holds more than
 * whitespace it is sent trimmed as seat 0's deck, and humanDeck is not sent.
 *
 * substitute is the player's consent to replacing each unsupported card (at
 * most three) with a basic land. It rides on the seat entry only with text
 * present and consent given; otherwise the entry is unchanged and the server
 * decides on its own rules.
 *
 * smooth is Smooth Opening Hands (smoothing).
 */
export async function startPlayVsBot(
  format: VsBotFormat,
  humanDeck = '',
  botDeck = '',
  mulligans: VsBotMulligans = 6,
  botPolicy = '',
  pairedBot = '',
  seats: VsBotSeats = 2,
  deckText = '',
  substitute = false,
  smooth = true,
): Promise<string> {
  const pod = seats > 2;
  const text = deckText.trim();
  const g: CreateGame = await createGame({
    format,
    ...(!pod && !text && humanDeck ? { human_deck: humanDeck } : {}),
    ...(!pod && botDeck ? { bot_deck: botDeck } : {}),
    ...(botPolicy ? { bot_policy: botPolicy } : {}),
    mulligans,
    ...smoothing(format, smooth),
    ...(pairedBot ? { paired_bot: pairedBot } : {}),
    ...(pod ? { seats, humans: 1 } : {}),
    ...(text ? { decks: [{ seat: 0, text, ...(substitute ? { substitute: true } : {}) }] } : {}),
  });
  return withBase(g.join);
}

/** Return the exact deck ids in human/bot roles, independent of seat order. */
export function rematchDecks(seats: SeatInfo[], humanSeat: number): { humanDeck: string; botDeck: string } {
  const botSeat = seats.findIndex((_, index) => index !== humanSeat);
  const humanDeck = seats[humanSeat]?.deck_id;
  const botDeck = seats[botSeat]?.deck_id;
  if (!humanDeck || !botDeck) throw new Error('Cannot restart: exact deck IDs are unavailable for this game.');
  return { humanDeck, botDeck };
}

/**
 * startRematch asks the server for a NEW vs-bot game with the SAME matchup as
 * the one the player is in — same format, same two deck ids, same bot_policy
 * and same London mulligan allowance — and returns the base-relative join
 * path for it. The server mints a fresh seed on every create, so the rematch
 * is the same decks with fresh luck. It is the pure half of the seated
 * Restart control (Table.svelte navigates), so it is testable without a DOM
 * exactly like startPlayVsBot.
 *
 * Every value here is the CURRENT game's resolved public config: format and
 * bot_policy and mulligans come off the table's TableInfo, and the deck ids
 * are the exact pool ids a seat plays (SeatInfo.deck_id, host/match.go's
 * deckNames) — NOT the display names, which may differ from the id. All four
 * are sent: unlike the entry point's "leave it random" path, a rematch must
 * recreate the matchup exactly. Missing deck ids throw before any POST, so
 * Table's catch renders an error instead of silently choosing random decks.
 * smooth is the person's own setting (loadChoice), not the last game's: a
 * resumed game from before the setting must not turn it off for good.
 */
export async function startRematch(
  format: VsBotFormat,
  humanDeck: string,
  botDeck: string,
  botPolicy: string,
  mulligans: number,
  pairedBot = '',
  smooth = true,
): Promise<string> {
  // Unlike the lobby's random-deck flow, a rematch must not let the server
  // substitute random decks when an older snapshot lacks either exact id.
  if (!humanDeck || !botDeck) throw new Error('Cannot restart: exact deck IDs are unavailable for this game.');
  const g: CreateGame = await createGame({
    format,
    human_deck: humanDeck,
    bot_deck: botDeck,
    ...(botPolicy ? { bot_policy: botPolicy } : {}),
    mulligans,
    ...smoothing(format, smooth),
    ...(pairedBot ? { paired_bot: pairedBot } : {}),
  });
  return withBase(g.join);
}
