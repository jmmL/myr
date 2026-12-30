<script lang="ts">
  import { tick } from 'svelte';
  import type { SeatPanelState } from '../lib/seatpanel.svelte';
  import { form } from '../lib/formfactor.svelte';
  import { pointerRelease } from '../lib/pointer';
  import { portal } from '../lib/portal';
  import Sheet from './Sheet.svelte';

  /**
   * TableMenu is the table's one cog: the options, the log, the details and
   * feedback, and the keyboard shortcuts where there is a keyboard. It drops
   * from the cog on a computer and is a sheet on a phone, where Auto, the list
   * of actions and Concede (which still asks twice) are in it too.
   */
  let { logic = null, onOpenLog = null, onOpenOptions = null, onOpenDetails = null }: {
    logic?: SeatPanelState | null;
    onOpenLog?: (() => void) | null;
    onOpenOptions?: (() => void) | null;
    onOpenDetails?: (() => void) | null;
  } = $props();

  let cog = $state<HTMLButtonElement | null>(null);
  let drop = $state<HTMLElement | null>(null);
  $effect(() => drop?.focus());
  /** where the cog's lower right corner is: the list hangs off <body>, over the stack and every other layer of the board */
  let at = $state({ top: 0, right: 0 });
  function show(): void {
    const r = cog?.getBoundingClientRect();
    if (r) at = { top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) };
    open = true;
  }
  function away(e: PointerEvent): void {
    if (open && !form.compact && !cog?.contains(e.target as Node) && !drop?.contains(e.target as Node)) close();
  }
  function key(e: KeyboardEvent): void {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    close();
    cog?.focus();
  }
  // The key is not heard while a dialog is open, so it waits for this one to go.
  function shortcuts(): void {
    void tick().then(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: '?', shiftKey: true, bubbles: true })));
  }

  /** a cog of eight teeth, r 7.2 at the root and 9.8 at the tip */
  const COG = Array.from({ length: 8 }, (_, i) => {
    const at = (r: number, turn: number): string => {
      const a = ((i * 45 + turn) * Math.PI) / 180;
      return `${(12 + r * Math.cos(a)).toFixed(2)} ${(12 + r * Math.sin(a)).toFixed(2)}`;
    };
    return `${i === 0 ? 'M' : 'L'}${at(7.2, -15)}L${at(9.8, -9)}L${at(9.8, 9)}L${at(7.2, 15)}`;
  }).join('') + 'Z';

  let open = $state(false);
  let sure = $state(false);
  const concede = $derived(logic?.concedeOption ?? null);
  function close(): void {
    open = false;
    sure = false;
  }
  /** Every way out of the menu disarms Concede, or the next visit's first tap would post it. */
  function pick(run: () => void): void {
    close();
    run();
  }
  // So does the game moving on to another question under an open menu.
  $effect(() => {
    void logic?.active?.seq;
    sure = false;
  });
  function doConcede(): void {
    if (!logic || !concede) return;
    if (!sure) {
      sure = true;
      return;
    }
    close();
    if (!logic.confirming) logic.click(concede.index);
    logic.confirmConcede();
  }
  // The hot strip owns the list (and is hidden on a phone); it is offered while it holds anything.
  const actions = (): HTMLButtonElement | null => document.querySelector('[data-hot-tab="actions"]:not([aria-disabled="true"])');
  const feedback = (): HTMLButtonElement | null => document.querySelector('[data-feedback-button]');
  // The phone app adds its own settings button to the page; at a table it is reached from here.
  const appSettings = (): HTMLButtonElement | null => document.querySelector('[data-app-settings]');
</script>

<svelte:window onpointerdown={away} />

{#snippet items()}
  <div class="items">
    {#if logic && form.compact}
      <button type="button" role="switch" aria-checked={logic.auto && !logic.machinePaused} data-menu-auto onclick={() => logic.pressAuto()}><span>Pass for me when I have nothing to do</span><i>{logic.machinePaused ? 'Paused' : logic.auto ? 'On' : 'Off'}</i></button>
      {#if actions()}<button type="button" data-menu-actions onclick={() => pick(() => actions()?.click())}>List everything I can do now</button>{/if}
    {/if}
    {#if onOpenOptions}<button type="button" data-menu-options onclick={() => pick(() => onOpenOptions?.())}>Options</button>{/if}
    {#if onOpenLog}<button type="button" data-menu-log onclick={() => pick(() => onOpenLog?.())}>Game log</button>{/if}
    {#if onOpenDetails}<button type="button" data-menu-details onclick={() => pick(() => onOpenDetails?.())}>Details</button>{/if}
    {#if !form.compact}<button type="button" data-menu-keys onclick={() => pick(shortcuts)}><span>Keyboard shortcuts</span><i>?</i></button>{/if}
    {#if feedback()}<button type="button" data-menu-feedback onclick={() => pick(() => feedback()?.click())}>Send feedback</button>{/if}
    {#if appSettings()}<button type="button" data-menu-app onclick={() => pick(() => appSettings()?.click())}>App settings</button>{/if}
    {#if concede && form.compact}<button type="button" class="danger" class:sure data-menu-concede disabled={logic?.busy} onclick={doConcede}>{sure ? 'Tap again to concede this game' : 'Concede'}</button>{/if}
  </div>
{/snippet}

<div class="table-menu">
  <button type="button" class="more" class:on={open} data-table-menu aria-haspopup="dialog" aria-expanded={open} aria-label="Menu" title={form.compact ? undefined : 'Menu'} bind:this={cog} use:pointerRelease onclick={() => (open ? close() : show())}>
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="3.2" />
      <path d={COG} />
    </svg>
  </button>
  {#if open && !form.compact}
    <div class="drop" role="dialog" aria-label="Menu" tabindex="-1" style:top="{at.top}px" style:right="{at.right}px" use:portal bind:this={drop} onkeydown={key}>{@render items()}</div>
  {/if}
</div>

{#if open && form.compact}
  <Sheet title="Menu" onClose={close}>{@render items()}</Sheet>
{/if}

<style>
  .table-menu { flex: none; margin-left: auto; }
  .more {
    display: grid;
    place-items: center;
    width: 40px;
    height: 34px;
    border: 0;
    border-radius: var(--radius-control);
    background: none;
    color: var(--ink-inst);
    cursor: pointer;
    position: relative;
  }
  /* room for a thumb */
  :global(:is(html[data-form='phone'], html[data-form='short'])) .more::after { content: ''; position: absolute; inset: -2px -4px -8px; }
  .more:hover, .more.on { background: var(--instrument-raised); color: var(--ink); }
  .drop {
    position: fixed;
    z-index: 60;
    width: 14rem;
    border: 1px solid var(--edge-inst);
    border-radius: var(--radius-panel);
    background: var(--instrument);
    box-shadow: var(--shadow-lift);
    outline: none;
    cursor: auto;
  }
  .drop .items { padding: var(--sp-1); }
  .items button:hover { background: var(--instrument-raised); }
  .items {
    display: flex;
    flex-direction: column;
    padding: var(--sp-2);
  }
  .items button {
    min-height: 48px;
    padding: 0 var(--sp-3);
    border: 0;
    border-bottom: 1px solid var(--edge-inst);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    background: none;
    color: var(--ink);
    text-align: left;
    font-size: var(--t-16);
    cursor: pointer;
  }
  .items button:last-child { border-bottom: 0; }
  .items i { color: var(--ink-dim); font-style: normal; font-size: var(--t-14); }
  .items .danger { color: var(--ember); }
  .items .sure {
    border-radius: var(--radius-control);
    background: var(--danger);
    color: #fff;
    font-weight: 600;
  }
  .drop .items button { min-height: 36px; border: 0; border-radius: var(--radius-control); font-size: var(--t-14); }
</style>
