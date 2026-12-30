/**
 * stackpick holds the stack item the player clicked, so the board can mark
 * where it came from and what it targets (Arrows) for as long as they look.
 * Table-wide, like hovered: the floating stack, the rail and the phone's
 * sheet all show the same items. A press anywhere but on the stack drops it.
 */
export class StackPick {
  id = $state<number | null>(null);

  toggle(id: number): void {
    this.id = this.id === id ? null : id;
  }

  /** press reads one pointer target (exported for tests). A sheet is the stack's own, or lies over the board. */
  press(target: EventTarget | null): void {
    const el = target as Element | null;
    if (el && typeof el.closest === 'function' && el.closest('[data-stack-item], [data-floating-stack], .sheet-root')) return;
    this.id = null;
  }

  attach(doc: Document): () => void {
    const on = (e: Event) => this.press(e.target);
    doc.addEventListener('pointerdown', on, true);
    return () => doc.removeEventListener('pointerdown', on, true);
  }
}

export const stackPick = new StackPick();
