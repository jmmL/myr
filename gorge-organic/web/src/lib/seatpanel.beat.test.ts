import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Decision, Option, View } from '../protocol';
import { SeatPanelState } from './seatpanel.svelte';

// The pass the machine makes waits until the opponent's play can have been read (lib/beat). The game must get the very same answer.
const { postIntentMock } = vi.hoisted(() => ({ postIntentMock: vi.fn() }));
vi.mock('./api', async (original) => ({ ...(await original<typeof import('./api')>()), postIntent: postIntentMock, fetchPending: vi.fn() }));

const opt = (index: number, kind: string): Option => ({ index, kind, label: kind, player: 0 });
const quiet = (seq: number): Decision => ({ seq, player: 0, kind: 'priority', prompt: '', min: 1, max: 1, options: [opt(0, 'pass'), opt(1, 'concede')] });
const main = (seq: number): Decision => ({ ...quiet(seq), options: [opt(0, 'play_land'), opt(1, 'pass'), opt(2, 'concede')] });
const item = (id: number, controller = 1) => ({ id, controller, kind: 'spell', name: `Spell ${id}`, text: 'a'.repeat(50), targets: [] }) as unknown as View['stack'][number];
const view = (stack: View['stack'] = [], over: Partial<View> = {}): View => ({ active: 1, step: 'main1', turn: 2, stack, players: [], ...over }) as unknown as View;
const WAIT = 1200 + 16 * 50 + 450; // the last for the card's flight

function seat(): SeatPanelState {
  const p = new SeatPanelState('t1', 1, { seat: 0, token: 'tok' }, null);
  p.settings = { ...p.settings, pacing: { stepMs: 200, resolveMs: 400 } };
  return p;
}
const show = (p: SeatPanelState, d: Decision, v: View) => { p.adoptView(d); p.considerAuto(v); };

beforeEach(() => {
  vi.useFakeTimers();
  postIntentMock.mockReset();
  postIntentMock.mockResolvedValue(undefined);
});
afterEach(() => { vi.useRealTimers(); });

describe('an opponent’s play the player cannot answer', () => {
  it('stays for its reading time and is then passed with the same answer as before', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    expect(p.beat).toMatchObject({ ms: WAIT, left: WAIT });
    await vi.advanceTimersByTimeAsync(WAIT - 1);
    expect(postIntentMock).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
    expect(postIntentMock.mock.calls[0][2]).toEqual({ seq: 1, player: 0, choices: [0] });
    expect(p.beat).toBeNull();
  });

  it('is not waited for again while it is still on the stack', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT);
    show(p, quiet(2), view([item(9)]));
    expect(p.beat).toBeNull();
    await vi.advanceTimersByTimeAsync(400);
    expect(postIntentMock).toHaveBeenCalledTimes(2);
  });

  it('a repaint of the same question goes on with the wait it had', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT - 500);
    show(p, quiet(1), view([item(9)]));
    expect(p.beat?.left).toBe(500);
    await vi.advanceTimersByTimeAsync(500);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('Pass and a tap end the wait at once', async () => {
    for (const end of [(p: SeatPanelState) => p.passClick(), (p: SeatPanelState) => p.skipBeat()]) {
      postIntentMock.mockClear();
      const p = seat();
      show(p, quiet(1), view([item(9)]));
      await vi.advanceTimersByTimeAsync(100);
      end(p);
      await vi.advanceTimersByTimeAsync(0);
      expect(postIntentMock).toHaveBeenCalledTimes(1);
      expect(postIntentMock.mock.calls[0][2].choices).toEqual([0]);
      await vi.advanceTimersByTimeAsync(10_000);
      expect(postIntentMock).toHaveBeenCalledTimes(1);
    }
  });

  it('a held finger stops the wait, and lifting it lets the rest run', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT - 300);
    p.holdBeat(true);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(postIntentMock).not.toHaveBeenCalled();
    p.holdBeat(false);
    await vi.advanceTimersByTimeAsync(299);
    expect(postIntentMock).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('a Pass pressed just as the wait ran out does not answer the next question', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT);
    show(p, main(2), view([], { active: 0 }));
    await vi.advanceTimersByTimeAsync(100);
    p.passClick();
    expect(postIntentMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(300);
    p.passClick();
    expect(postIntentMock).toHaveBeenCalledTimes(2);
  });

  it('is not waited for by a player who asked to skip ahead, or who turned it off', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    p.startResolveAll(view([item(9)]));
    p.considerAuto(view([item(9)]));
    expect(p.beat).toBeNull();
    const q = seat();
    q.settings = { ...q.settings, showPlays: 'off' };
    show(q, quiet(1), view([item(9)]));
    expect(q.beat).toBeNull();
  });

  it('a press elsewhere holds the wait and lets it go on; it does not lose the pass', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(500);
    p.pointerPress();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(postIntentMock).not.toHaveBeenCalled();
    p.holdBeat(false);
    await vi.advanceTimersByTimeAsync(WAIT - 500);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('a held wait that starts again is not held: the lift may never come', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    p.holdBeat(true);
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('does not pass behind an open card or menu', async () => {
    const p = seat();
    let open = true;
    p.looking = () => open;
    show(p, quiet(1), view([item(9)]));
    await vi.advanceTimersByTimeAsync(WAIT + 5000);
    expect(postIntentMock).not.toHaveBeenCalled();
    open = false;
    await vi.advanceTimersByTimeAsync(250);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('makes way for an undo, and is taken up again if that fails', async () => {
    const p = seat();
    show(p, quiet(1), view([item(9)]));
    p.cancelPass();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(postIntentMock).not.toHaveBeenCalled();
    p.resumePass();
    await vi.advanceTimersByTimeAsync(WAIT);
    expect(postIntentMock).toHaveBeenCalledTimes(1);
  });

  it('full control and back keeps the player’s choice', () => {
    const p = seat();
    p.settings = { ...p.settings, showPlays: 'off' };
    p.toggleFullControl();
    expect(p.settings.showPlays).toBe('off');
    p.settings = { ...p.settings, showPlays: 'slow' };
    p.toggleFullControl();
    expect(p.settings.showPlays).toBe('slow');
  });

  it('the player’s own spell keeps the short pause', () => {
    const p = seat();
    show(p, quiet(1), view([item(9, 0)]));
    expect(p.beat).toBeNull();
  });

  it('an Undo forgets the wait', async () => {
    const p = seat();
    show(p, quiet(5), view([item(9)]));
    p.rewind();
    expect(p.beat).toBeNull();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(postIntentMock).not.toHaveBeenCalled();
  });
});
