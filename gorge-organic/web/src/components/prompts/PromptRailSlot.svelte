<script lang="ts">
  import type { Snippet } from 'svelte';

  /**
   * PromptRailSlot is the rail's mount point for the prompt dock: the top
   * slot ('dock') or the lower slot ('dock-bottom', the shipped default).
   * Table.svelte mounts it for both; it is its own component so the
   * Feedback-clearance geometry is the production CSS the geometry fixture
   * measures, not a copy of it.
   *
   * The persistent Feedback button is fixed in the viewport's bottom-right
   * corner, which is the lower slot's corner whenever the rail is on the
   * right (or is the hidden drawer, which slides in from the right).
   * `clearFeedback` reserves that corner as bottom margin so the prompt can
   * never sit under the button; a left rail does not reach it.
   */
  let { placement, clearFeedback, children }: {
    placement: 'dock' | 'dock-bottom';
    clearFeedback: boolean;
    children: Snippet;
  } = $props();
</script>

<div class="prompt-dock" class:bottom={placement === 'dock-bottom'} class:clear-feedback={clearFeedback} data-prompt-dock-slot data-placement={placement}>{@render children()}</div>

<style>
  .prompt-dock:empty {
    display: none;
  }
  /* The slot never scrolls itself: it caps the dock's height and the dock
     (a flex item allowed to shrink) scrolls its own body, so the dock's
     footer (Confirm, No blocks) can stay pinned in view. */
  .prompt-dock {
    flex: 0 1 auto;
    min-height: 0;
    max-height: 66%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .prompt-dock > :global(*) { flex: 0 1 auto; min-height: 0; max-height: none; }
  .prompt-dock.bottom { max-height: 60%; border-top: 1px solid var(--edge-inst); }
  .prompt-dock.bottom.clear-feedback { margin-bottom: var(--feedback-clear, 0px); }
</style>
