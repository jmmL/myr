/**
 * touchhold is how a finger asks to read a card: press and hold, and let go
 * to close; or tap one that a tap would otherwise do nothing with, and tap
 * again anywhere to close. A mouse hovers and a keyboard focuses, but a tap does both at
 * once (the browser focuses whatever was tapped), which used to open the
 * preview on every tap and leave it stuck over the board.
 *
 * It watches the window once, ahead of every component (capture phase), and
 * answers one question for HoverCard: did the last input come from a finger?
 */

/** how long a finger rests on a card before the preview opens, ms */
export const HOLD = 320;
/** a focus or click this soon after the finger lifts belongs to that touch, ms */
export const TOUCH_TAIL = 700;

class TouchHold {
  private touching = false;
  private liftedAt = Number.NEGATIVE_INFINITY;
  private swallow = false;
  private open: (() => void) | null = null;
  private closedAt = Number.NEGATIVE_INFINITY;
  private readonly now: () => number;

  constructor(now: () => number = () => performance.now()) {
    this.now = now;
  }

  /** active is true while a finger is down and for the moment after it lifts. */
  get active(): boolean {
    return this.touching || this.now() - this.liftedAt < TOUCH_TAIL;
  }

  /** opened registers the preview a hold has just opened: lifting the finger closes it. */
  opened(close: () => void): void {
    if (!this.touching) return;
    this.open = close;
    this.swallow = true;
  }

  /** tapped keeps a preview that a tap asks for open until the next touch. False when this very tap has just closed one, or came from no finger. */
  tapped(close: () => void): boolean {
    if (this.touching || !this.active || this.closedAt > this.liftedAt - TOUCH_TAIL) return false;
    this.open = close;
    return true;
  }

  pointer(type: string): void {
    this.touching = type === 'touch';
    this.swallow = false;
    if (!this.touching) this.liftedAt = Number.NEGATIVE_INFINITY;
    this.closeOpen();
  }

  lift(): void {
    if (!this.touching) return;
    this.touching = false;
    this.liftedAt = this.now();
    this.closeOpen();
  }

  key(): void {
    this.touching = false;
    this.liftedAt = Number.NEGATIVE_INFINITY;
    this.closeOpen();
  }

  /** takesClick is true once for the click that ends a hold: reading a card must not also play it. */
  takesClick(): boolean {
    const s = this.swallow && this.now() - this.liftedAt < TOUCH_TAIL;
    this.swallow = false;
    return s;
  }

  private closeOpen(): void {
    if (this.open) this.closedAt = this.now();
    this.open?.();
    this.open = null;
  }

  watch(w: Window): void {
    const on = (type: string, fn: (e: Event) => void) => w.addEventListener(type, fn, true);
    // pointerover comes before the pointerenter that arms a card; for a mouse it fires on every move between elements.
    on('pointerover', (e) => {
      const t = (e as PointerEvent).pointerType;
      if (t === 'touch' ? !this.touching : this.touching || this.active) this.pointer(t);
    });
    on('pointerup', () => this.lift());
    on('pointercancel', () => this.lift());
    on('keydown', () => this.key());
    on('click', (e) => {
      if (!this.takesClick()) return;
      e.preventDefault();
      e.stopPropagation();
    });
    // The phone's own long-press menu (save image, look up) would cover the preview.
    on('contextmenu', (e) => {
      if (this.active && (e.target as Element | null)?.closest?.('[data-obj], .card-image')) e.preventDefault();
    });
  }
}

export { TouchHold };
export const touchHold = new TouchHold();
if (typeof window !== 'undefined') touchHold.watch(window);
