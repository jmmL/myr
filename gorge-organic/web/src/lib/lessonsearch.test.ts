import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Lesson, LessonLines } from '../protocol';
import { LessonSearch, span } from './lessonsearch.svelte';

const lines = { turn: 19 } as LessonLines;
function answers(...all: (Lesson | Error)[]) {
  const ask = vi.fn(async (_have: number, _harder: boolean) => {
    const a = all.shift()!;
    if (a instanceof Error) throw a;
    return a;
  });
  const leave = vi.fn();
  return { ask, leave, search: new LessonSearch(ask, leave) };
}

describe('LessonSearch', () => {
  afterEach(() => vi.useRealTimers());

  it('asks until the lesson is there, then opens it, and opens it again without asking', async () => {
    vi.useFakeTimers();
    const { ask, leave, search } = answers({ state: 'looking' }, { state: 'looking', done: 0.4, most: 75 }, { state: 'found', lesson: lines });
    search.press();
    await vi.advanceTimersByTimeAsync(0);
    expect([search.label, search.note, search.busy]).toEqual(['Stop', 'Looking…', false]);
    await vi.advanceTimersByTimeAsync(1000);
    expect(search.note).toBe('Looking… 40%, up to 2 min left');
    await vi.advanceTimersByTimeAsync(1000);
    expect([search.label, search.open, search.lines]).toEqual(['Show Turning Point', true, lines]);
    search.open = false;
    search.press();
    expect(search.open).toBe(true);
    expect(ask).toHaveBeenCalledTimes(3);
    search.stop();
    expect(leave).not.toHaveBeenCalled(); // the answer is there
  });

  it('says when there is none, and tries again after a failure', async () => {
    const { search } = answers(new Error('gone'), { state: 'none' });
    search.press();
    await vi.waitFor(() => expect(search.label).toBe('Try Again'));
    search.press();
    await vi.waitFor(() => expect(search.label).toBe('No Better Line Found'));
    expect(search.busy).toBe(true);
  });

  it('offers to look harder when the search pauses, and leaves a paused one when stopped', async () => {
    const { ask, leave, search } = answers({ state: 'none', more: true }, { state: 'none' });
    search.press();
    await vi.waitFor(() => expect([search.label, search.note, search.busy]).toEqual(['Look Harder', 'No clear turning point so far.', false]));
    search.press();
    expect(search.label).toBe('Stop');
    await vi.waitFor(() => expect(search.label).toBe('No Better Line Found'));
    expect(ask.mock.calls).toEqual([[0, false], [0, true]]);
    const left = answers({ state: 'none', more: true });
    left.search.press();
    await vi.waitFor(() => expect(left.search.label).toBe('Look Harder'));
    left.search.stop();
    expect(left.leave).toHaveBeenCalledTimes(1);
    expect(left.search.label).toBe('Find Turning Point');
    expect(leave).not.toHaveBeenCalled();
  });

  it('asks no more once stopped', async () => {
    vi.useFakeTimers();
    const { ask, leave, search } = answers({ state: 'looking' }, { state: 'looking' });
    search.press();
    await vi.advanceTimersByTimeAsync(0);
    search.stop();
    search.stop();
    expect(leave).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000);
    expect(ask).toHaveBeenCalledTimes(1);
  });

  it('tells the server when it leaves after a question that failed', async () => {
    const { leave, search } = answers(new Error('offline'));
    search.press();
    await vi.waitFor(() => expect(search.label).toBe('Try Again'));
    search.stop();
    expect(leave).toHaveBeenCalledTimes(1);
  });

  it('can search again after it was left, and drops the answer to the search it left', async () => {
    const late: ((l: Lesson) => void)[] = [];
    const search = new LessonSearch(() => new Promise<Lesson>((done) => late.push(done)), vi.fn());
    search.press();
    search.stop();
    expect(search.label).toBe('Find Turning Point');
    search.press();
    late[0]({ state: 'none' });
    await new Promise((r) => setTimeout(r, 0));
    expect(search.state).toBe('looking');
    late[1]({ state: 'found', lesson: lines });
    await vi.waitFor(() => expect(search.open).toBe(true));
  });

  it('says how long it takes before it begins, and stops when pressed again', async () => {
    const { leave, search } = answers({ state: 'looking' });
    await search.ready(async () => { throw new Error('gone'); });
    expect(search.note).toBe('');
    await search.ready(async () => ({ state: 'ready', least: 40, most: 170 }));
    expect([search.label, search.note]).toEqual(['Find Turning Point', 'Takes 1 to 3 min']);
    search.press();
    search.press();
    expect(leave).toHaveBeenCalledTimes(1);
    expect([search.label, search.note]).toEqual(['Find Turning Point', 'Takes 1 to 3 min']);
    expect([span(5, 50), span(70, 100), span(100, 118)]).toEqual(['under 1 min', '1 to 2 min', 'about 2 min']);
  });

  it('opens the lesson once and adds the steps still being played', async () => {
    vi.useFakeTimers();
    const part = (best: string[], more: boolean): Lesson => ({ state: 'found', more, lesson: { turn: 4, best, own: [] } as unknown as LessonLines });
    const { ask, leave, search } = answers(part(['a', 'b'], true), part([], true), part(['c'], false));
    search.press();
    await vi.advanceTimersByTimeAsync(0);
    expect([search.open, search.more]).toEqual([true, true]);
    search.open = false;
    await vi.advanceTimersByTimeAsync(3000);
    expect(ask.mock.calls).toEqual([[0, false], [2, false], [2, false]]);
    expect(search.lines!.best).toEqual(['a', 'b', 'c']);
    expect([search.open, search.more, search.label]).toEqual([false, false, 'Show Turning Point']);
    search.stop();
    expect(leave).not.toHaveBeenCalled();
  });

  it('asks again when a question about the rest fails', async () => {
    vi.useFakeTimers();
    const part = (best: string[], more: boolean): Lesson => ({ state: 'found', more, lesson: { turn: 4, best, own: [] } as unknown as LessonLines });
    const { search } = answers(part(['a'], true), new Error('gone'), part(['b'], false));
    search.press();
    await vi.advanceTimersByTimeAsync(2000);
    expect([search.lines!.best, search.more]).toEqual([['a', 'b'], false]);
  });

  it('keeps what it shows when the rest does not come, and leaves the rest when stopped', async () => {
    vi.useFakeTimers();
    const first: Lesson = { state: 'found', more: true, lesson: { turn: 4, best: ['a'], own: [] } as unknown as LessonLines };
    const broken = answers(first, ...Array.from({ length: 11 }, () => new Error('gone')));
    broken.search.press();
    await vi.advanceTimersByTimeAsync(11000);
    expect([broken.search.label, broken.search.more]).toEqual(['Show Turning Point', false]);
    const left = answers(first);
    left.search.press();
    await vi.advanceTimersByTimeAsync(0);
    left.search.stop();
    expect(left.leave).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000);
    expect([left.search.label, left.ask.mock.calls.length]).toEqual(['Find Turning Point', 1]);
    expect(left.search.open).toBe(false);
  });
});
