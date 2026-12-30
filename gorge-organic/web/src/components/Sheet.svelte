<script lang="ts">
  import type { Snippet } from 'svelte';
  import { portal } from '../lib/portal';

  /**
   * Sheet is the phone's one kind of panel: it slides over the table from the
   * bottom (upright) or the right (on its side), says what it is, and closes
   * by its own button, a tap outside, or Escape. It hangs off <body> so no
   * board layer can cover or clip it.
   */
  let { title, clear = false, onClose, children }: { title: string; /** leave the board bright: the sheet is about what is on it */ clear?: boolean; onClose: () => void; children: Snippet } = $props();

  let panel = $state<HTMLElement | null>(null);
  $effect(() => panel?.focus());
  // A clear sheet leaves the board in sight, and Undo with it, so a press on Undo is not a press to close.
  function outside(e: MouseEvent): void {
    const under = clear ? document.elementsFromPoint(e.clientX, e.clientY).find((el) => el.matches('[data-cluster-undo]')) : undefined;
    if (under) (under as HTMLElement).click();
    else onClose();
  }
  function key(e: KeyboardEvent): void {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    onClose();
  }
</script>

<div class="sheet-root" use:portal>
  <button type="button" class="scrim" class:clear aria-label="Close {title}" tabindex="-1" onclick={outside}></button>
  <div class="sheet" class:clear role="dialog" aria-modal="true" aria-label={title} tabindex="-1" bind:this={panel} onkeydown={key} data-sheet>
    <header>
      <h2>{title}</h2>
      <button type="button" class="x" aria-label="Close" onclick={onClose}>✕</button>
    </header>
    <div class="content">{@render children()}</div>
  </div>
</div>

<style>
  .sheet-root {
    position: fixed;
    inset: 0;
    z-index: 900;
  }
  .scrim {
    position: absolute;
    inset: 0;
    border: 0;
    background: rgb(0 0 0 / 0.5);
  }
  .scrim.clear { background: none; }
  .sheet {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    max-height: 82%;
    display: flex;
    flex-direction: column;
    padding-bottom: env(safe-area-inset-bottom);
    border-top: 1px solid var(--edge-inst);
    border-radius: 14px 14px 0 0;
    background: var(--instrument);
    color: var(--ink-inst);
    box-shadow: 0 -12px 36px rgb(0 0 0 / 0.5);
    outline: none;
  }
  :global(html[data-form='short']) .sheet {
    left: auto;
    top: 0;
    width: min(23rem, 60vw);
    max-height: none;
    padding-bottom: 0;
    padding-right: env(safe-area-inset-right);
    border-top: 0;
    border-left: 1px solid var(--edge-inst);
    border-radius: var(--radius-panel) 0 0 var(--radius-panel);
  }
  /* under the corner with Undo and the menu */
  :global(html[data-form='short']) .sheet.clear { top: 40px; border-top: 1px solid var(--edge-inst); border-radius: var(--radius-panel) 0 0 0; }
  header {
    flex: none;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-1) var(--sp-1) var(--sp-1) var(--sp-4);
    border-bottom: 1px solid var(--edge-inst);
  }
  h2 {
    margin: 0;
    color: var(--ink);
    font: 600 var(--t-16) / 1.2 var(--font-ui);
  }
  .x {
    width: 44px;
    height: 44px;
    border: 0;
    background: none;
    color: var(--ink-dim);
    font-size: var(--t-16);
    cursor: pointer;
  }
  .content {
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
</style>
