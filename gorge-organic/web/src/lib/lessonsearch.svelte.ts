import type { Lesson, LessonLines } from '../protocol';

const EVERY = 1000;

/** span is how long a search takes, in words: least to most seconds. */
export function span(least: number, most: number): string {
  if (most <= 60) return 'under 1 min';
  const [from, to] = [Math.max(1, Math.round(least / 60)), Math.ceil(most / 60)];
  return from === to ? `about ${to} min` : `${from} to ${to} min`;
}

/**
 * LessonSearch asks the server after a lost game's turning point until it has an answer, and, where the better line is still being played out,
 * until it has all of it. have is how many steps of that line it holds already.
 */
export class LessonSearch {
  /** paused: nothing so far, and the server can look harder. */
  state = $state<'idle' | 'looking' | 'found' | 'paused' | 'none' | 'failed'>('idle');
  /** How far the search is, 0 to 1. */
  done = $state(0);
  lines = $state.raw<LessonLines | null>(null);
  /** more: the better line has further steps to come. */
  more = $state(false);
  open = $state(false);
  private takes = $state('');
  private left = $state(0);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private run = 0; // counts up when a search begins or is left, so that a late answer to an earlier one is dropped
  private missed = 0; // questions in a row that failed
  private awake: WakeLockSentinel | null = null;

  constructor(private readonly ask: (have: number, harder: boolean) => Promise<Lesson>, private readonly leave: () => void,
    private readonly words = { find: 'Find Turning Point', show: 'Show Turning Point' }) {}

  /** ready says beforehand how long a search takes, where the server can tell. */
  async ready(ask: () => Promise<Lesson>): Promise<void> {
    try {
      const l = await ask();
      if (l.most) this.takes = span(l.least ?? 0, l.most);
    } catch { /* the button stands without it */ }
  }

  /** What the button says. */
  get label(): string {
    switch (this.state) {
      case 'looking': return 'Stop';
      case 'found': return this.words.show;
      case 'paused': return 'Look Harder';
      case 'none': return 'No Better Line Found';
      case 'failed': return 'Try Again';
      default: return this.words.find;
    }
  }

  /** What stands beside it: how long a search takes, or how one is getting on. */
  get note(): string {
    if (this.state === 'looking') {
      const left = this.left === 0 ? '' : this.left <= 60 ? ', under 1 min left' : `, up to ${Math.ceil(this.left / 60)} min left`;
      return this.done > 0 ? `Looking… ${Math.round(this.done * 100)}%${left}` : 'Looking…';
    }
    if (this.state === 'paused') return 'No clear turning point so far.';
    if (this.state === 'failed') return 'The search failed.';
    return this.state === 'idle' && this.takes ? `Takes ${this.takes}` : '';
  }

  get busy(): boolean {
    return this.state === 'none';
  }

  press(): void {
    if (this.busy) return;
    if (this.state === 'found') { this.open = true; return; }
    if (this.state === 'looking') { this.stop(); return; }
    const harder = this.state === 'paused';
    this.state = 'looking';
    this.done = this.left = 0;
    void this.poll(++this.run, harder);
    void this.stayAwake(this.run);
  }

  /** stop ends the search, by the person or because they leave the game. A page the browser brings back can search again. */
  stop(): void {
    if (this.state === 'looking' || this.state === 'paused' || this.state === 'failed' || this.more) { // a failed question can leave the server searching
      this.leave();
      this.state = 'idle'; // half a better line is not kept: a new search finds it again
      this.open = false;
    }
    this.more = false;
    this.run++;
    this.sleep();
    if (this.timer !== null) clearTimeout(this.timer);
  }

  /** A phone that locks itself stops the page, and a search in it. */
  private async stayAwake(run: number): Promise<void> {
    try {
      const lock = await navigator.wakeLock?.request('screen');
      if (!lock) return;
      if (run === this.run && this.state === 'looking') this.awake = lock; else void lock.release();
    } catch { /* not allowed: the search goes on while the screen is on */ }
  }

  private sleep(): void {
    void this.awake?.release().catch(() => {});
    this.awake = null;
  }

  private async poll(run: number, harder = false): Promise<void> {
    const have = this.more ? (this.lines?.best.length ?? 0) : 0;
    let l: Lesson;
    try {
      l = await this.ask(have, harder);
    } catch {
      if (run !== this.run) return;
      if (this.state === 'found' && this.missed++ < 10) { // the rest of the better line is still wanted
        this.timer = setTimeout(() => void this.poll(run), EVERY);
        return;
      }
      this.sleep();
      if (this.state === 'found') { this.more = false; this.leave(); } else this.state = 'failed';
      return;
    }
    if (run !== this.run) return;
    this.missed = 0;
    if (l.state === 'looking' && this.state === 'looking') {
      this.done = l.done ?? 0;
      this.left = l.most ?? 0;
      this.timer = setTimeout(() => void this.poll(run), EVERY);
      return;
    }
    this.sleep();
    if (l.state === 'found' && l.lesson) {
      this.lines = have > 0 && this.lines ? { ...this.lines, best: [...this.lines.best, ...l.lesson.best] } : l.lesson;
      if (this.state !== 'found') this.open = true;
      this.state = 'found';
      this.more = l.more ?? false;
      if (this.more) this.timer = setTimeout(() => void this.poll(run), EVERY);
    } else if (this.state === 'found') {
      this.more = false;
    } else {
      this.state = l.state === 'none' ? (l.more ? 'paused' : 'none') : 'failed';
    }
  }
}
