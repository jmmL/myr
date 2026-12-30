import type { LessonLines } from '../protocol';
import { fetchCapabilities, fetchKeptLessons, fetchKeptLines, fetchPlayedGames, importGames } from './api';

/** PlayedGame is one finished game's facts. The web version keeps them in the browser (its history.js names the same fields). */
export interface PlayedGame {
  id: string;
  set: string;
  ended: string;
  /** by is who played: a person, or a test. */
  by: string;
  result: 'won' | 'lost' | 'draw';
  conceded: boolean;
  onPlay: boolean;
  turns: number;
  mulligans: number;
  deck: string;
  botDeck: string;
  /** bot is the policy's name; botName what it was called when it played, and net its network. */
  bot: string;
  botName?: string;
  net?: string;
  /** limit is the bot's time for a move in seconds, 0 for none. */
  limit?: number;
}

/** KeptLesson is what one search for a turning point said, without its boards. turn: the one asked for, 0 for the whole game. */
export interface KeptLesson {
  game: string;
  turn: number;
  state: 'found' | 'none';
  onTurn?: number;
  ownWin?: number;
  bestWin?: number;
}

/** Imported is how many games a file added, how many were here already, and how many turning points those got. */
export interface Imported { added: number; known: number; lessons: number }

/** GameHistory is where finished games are kept: in this browser (the web version), or on the server. */
export interface GameHistory {
  games(): Promise<PlayedGame[]>;
  lessons(): Promise<KeptLesson[]>;
  lines(game: string, turn: number): Promise<LessonLines | null>;
  /** add takes the games of an exported file, where that is possible. */
  add?(file: Blob): Promise<Imported>;
}

const onServer: GameHistory = { games: fetchPlayedGames, lessons: fetchKeptLessons, lines: fetchKeptLines, add: importGames };

/** gameHistory is the history this page can show, or null where nobody keeps one. */
export async function gameHistory(): Promise<GameHistory | null> {
  const here = (globalThis as { gameHistory?: GameHistory }).gameHistory;
  return here ?? ((await fetchCapabilities()).history ? onServer : null);
}

export interface Tally { games: number; won: number; lost: number; drawn: number; conceded: number; /** The share won, and its likely range (95%), of the games that somebody won. */ rate: number; least: number; most: number }

/** tally counts results. The range is Wilson's: right for few games too, where the plain one says 0 to 0% after one loss. */
export function tally(games: readonly PlayedGame[]): Tally {
  const won = games.filter((g) => g.result === 'won').length;
  const lost = games.filter((g) => g.result === 'lost').length;
  const n = won + lost;
  const z = 1.96;
  const rate = n === 0 ? 0 : won / n;
  const mid = (rate + (z * z) / (2 * n)) / (1 + (z * z) / n);
  const half = (z * Math.sqrt((rate * (1 - rate)) / n + (z * z) / (4 * n * n))) / (1 + (z * z) / n);
  return {
    games: games.length, won, lost, drawn: games.length - n, conceded: games.filter((g) => g.result === 'lost' && g.conceded).length,
    rate, least: n === 0 ? 0 : Math.max(0, mid - half), most: n === 0 ? 1 : Math.min(1, mid + half),
  };
}

/** colours are a deck's, from the end of its name (MH3_all_9ad3ca7b1f5fb0_URpW): capitals are its main colours, a small letter a splash. */
export function colours(deck: string): string {
  return /_([WUBRG]+(?:p[WUBRG]+)?)$/.exec(deck)?.[1].replace(/p([WUBRG]+)/, (_, s: string) => s.toLowerCase()) ?? '';
}

/**
 * botNames says which bot played each of these games. One name has stood for several networks, so where it does the network
 * is told too; and a bot with a time limit is a weaker one.
 */
export function botNames(games: readonly PlayedGame[]): (g: PlayedGame) => string {
  const nets = new Map<string, Set<string>>();
  const name = (g: PlayedGame) => g.botName ?? g.bot;
  for (const g of games) nets.set(name(g), (nets.get(name(g)) ?? new Set()).add(g.net ?? ''));
  return (g) => name(g) + ((nets.get(name(g))?.size ?? 0) > 1 && g.net ? ` ${g.net.slice(0, 6)}` : '') + (g.limit ? `, ${g.limit} s limit` : '');
}

/** What the games can be narrowed to; '' is all of them. */
export interface Filter { set: string; bot: string; deck: string; first: '' | 'play' | 'draw' }
export const ALL: Filter = { set: '', bot: '', deck: '', first: '' };

export function matches(g: PlayedGame, f: Filter, botOf: (g: PlayedGame) => string): boolean {
  return (f.set === '' || g.set === f.set) && (f.bot === '' || botOf(g) === f.bot) && (f.deck === '' || colours(g.deck) === f.deck)
    && (f.first === '' || (f.first === 'play') === g.onPlay);
}

/** choices are the values a filter offers, in order; one alone is no choice. */
export function choices(games: readonly PlayedGame[], of: (g: PlayedGame) => string): string[] {
  const all = [...new Set(games.map(of))].filter(Boolean).sort();
  return all.length > 1 ? all : [];
}
