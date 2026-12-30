<script lang="ts">
  import type { Tucked } from '../lib/tucked';
  import { stackFaces, type CardStackGroup } from '../lib/board';
  import type { CardOptions, TileOptions } from '../lib/cardoptions';
  import { tileOptions, tileOptionsMany } from '../lib/cardoptions';
  import { autoPayPreview } from '../lib/autopaypreview.svelte';
  import { landTaps } from '../lib/landtaps.svelte';
  import CardTile from './CardTile.svelte';
  import { pointerRelease } from '../lib/pointer';

  /**
   * CardStack renders one stackIdentical group: a bare CardTile for a group
   * of one, or a pile. Activating a pile opens it in place to every member;
   * activating again closes it. That state is this component's alone: nothing
   * on the wire drives it, and nothing outside reads it. Tucked cards only
   * ever reach a group of one: a permanent with a card under it never stacks.
   *
   * THE PILE says how many there are, once. It is one card with its number in
   * the top right corner, and a thick lower edge that cannot be counted as
   * cards. No number means one card. Lands merge tapped and untapped copies,
   * and those are drawn as two piles side by side, the untapped one first,
   * each with a number for itself alone. They never overlap, so the picture
   * and the numbers cannot disagree. It is still one control.
   *
   * The first card keeps its data-obj anchor (on the CardTile itself), and
   * the group's every member id is on `data-obj-group` so the client can
   * draw arrows to each member of a stacked tile.
   */
  let { group, size = 'tile', tucked = [], options = null, art = false, expanded = $bindable(false) }: { group: CardStackGroup; size?: 'tile' | 'large'; tucked?: Tucked[]; options?: CardOptions | null; /** render every face as an art tile (CardTile's `art`) */ art?: boolean; /** open to its members; the row it stands in makes room for them */ expanded?: boolean } = $props();

  const faces = $derived(stackFaces(group, expanded));
  const memberIds = $derived(group.cards.map((c) => c.id).join(','));

  // The lands row merges tapped and untapped members into one pile (Quadrant
  // passes ignoreTapped). A creature group can never mix: its stack key still
  // includes tapped.
  const tappedCount = $derived(group.cards.filter((c) => c.tapped).length);
  const mixedTapped = $derived(tappedCount > 0 && tappedCount < group.cards.length);
  const readyCount = $derived(group.cards.length - tappedCount);
  const accessibleLabel = $derived(
    expanded
      ? `${group.cards.length} copies of ${group.cards[0].name}, expanded`
      : `${group.cards.length} copies of ${group.cards[0].name}${mixedTapped ? `, ${readyCount} untapped` : ''}`,
  );

  // The collapsed face presents the PILE's readiness,
  // not the lead member's rotation. A merged lands pile mixes tapped states
  // (only the lands row merges tapped), and rendering the lead's own rotation
  // made ONE member's tap rotate the whole pile's silhouette while the tap
  // badge (the union: the next tap takes the next READY member) stayed up —
  // "i clicked one and it rotated both cards, retaining a tap icon". So the
  // collapsed face reads rotated only when EVERY member is tapped (the pile
  // is then genuinely inert — the union offers nothing, so no badge shows);
  // while any member is ready, the face presents ready and the ready plate
  // carries the tapped/ready counts. For a uniform pile the value always
  // equals the lead's own state, so every non-lands row (whose key still
  // includes tapped, hence can never mix) is byte-identical to before.
  // Deliberately the lead stays the face: the data-obj anchor (what arrows
  // target) and the inspector's subject are untouched, and only the rotation
  // is presentation — pinned in CardStack.test.ts.
  // Copies auto-pay would tap for the hand card pointed at. The plan names any
  // of them, not only the one whose face shows, so the pile answers for all.
  const planned = $derived(group.cards.filter((c) => !c.tapped && autoPayPreview.has(c.id)).length);
  const collapsedFaceTapped = $derived(readyCount === 0);

  // The tapped copies of a mixed pile stand beside the untapped ones as one
  // turned card, the lowest-id tapped member, so the choice is deterministic.
  // The lead face stays the untapped pile until every member is tapped, so a
  // tap never unmounts anything.
  const tappedRep = $derived(mixedTapped ? (group.cards.find((c) => c.tapped) ?? null) : null);

  // One tile's options depends on the pending decision offered THIS object
  // (per member when expanded, or the whole pile when collapsed — stack
  // members are interchangeable, so the pile's options are the union).
  const ids = $derived(group.cards.map((c) => c.id));
  // When the group is collapsed the single rendered tile speaks for every
  // member, so it carries the aggregate of all members' options (the pile
  // is marked and actionable if any member is offered anything). Expanded,
  // each member tile carries its own options.
  const collapsedOptions = $derived(options ? tileOptionsMany(options, ids) : null);
  const singleOptions = $derived(options ? tileOptions(options, group.cards[0].id) : null);
  // A click on a pile of lands taps one of them while that is on offer (lib/landtaps); its count
  // always opens and closes the pile.
  function onStackClick(e: MouseEvent): void {
    const onCount = (e.target as Element | null)?.closest?.('.copies') != null;
    if (!onCount && !expanded && landTaps.click(ids)) {
      e.stopPropagation(); // the picker it may open closes on a click outside
      return;
    }
    expanded = !expanded;
  }
  function memberOptions(id: number): TileOptions | null {
    return options ? tileOptions(options, id) : null;
  }
</script>

{#if group.cards.length === 1}
  <CardTile card={group.cards[0]} {size} {tucked} {options} {art} tileOptions={singleOptions} />
{:else}
  <button
    type="button"
    class="stacked"
    class:expanded
    class:turned={art && !expanded && collapsedFaceTapped}
    data-obj-group={memberIds}
    aria-expanded={expanded}
    aria-label={accessibleLabel}
    use:pointerRelease
    onclick={onStackClick}
  >
    {#each faces as c (c.id)}
      <CardTile card={c} {size} {art} copies={expanded ? 1 : mixedTapped ? readyCount : group.cards.length} {planned} faceTapped={expanded ? undefined : collapsedFaceTapped} willTap={expanded ? undefined : planned > 0} canPay={expanded ? undefined : landTaps.usable(ids)} tileOptions={expanded ? memberOptions(c.id) : collapsedOptions} />
    {/each}
    {#if !expanded && tappedRep}
      <!-- Presentation only: it carries no options of its own (the pile's
           union lives on the lead tile) and the lead face stays the anchor. -->
      <span class="tapped-rep" data-stack-tapped={tappedCount}>
        <CardTile card={tappedRep} {size} {art} copies={tappedCount} faceTapped={true} willTap={false} canPay={false} tileOptions={null} />
      </span>
    {/if}
    {#if expanded}<svg class="close" data-stack-close aria-hidden="true" viewBox="0 0 8 14"><path d="M6.5 1.5 1.5 7l5 5.5" /></svg>{/if}
  </button>
{/if}

<style>
  /* The whole group is one focusable control; the first tile inside it is
     still the data-obj anchor CardTile already drew. */
  .stacked {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0;
    border: none;
    border-radius: var(--radius-card);
    background: none;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  /* Open, the members are a group rather than N loose tiles that happen to
     match, so the set keeps one rule around it. No number: each card is there to see. */
  .stacked.expanded {
    padding: var(--sp-1);
    box-shadow: inset 0 0 0 1px var(--edge-felt);
  }
  .stacked > :global(.tile-wrap ~ .tile-wrap),
  .tapped-rep { --over: 0px; }
  /* Any part of an open pile that is no card closes it; this says so, and gives a finger room. */
  .close { flex: none; width: 8px; height: 14px; margin-right: var(--sp-1); fill: none; stroke: var(--ink-dim); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
  .stacked:is(:hover, :focus-visible) .close { stroke: var(--accent); }
  /* The tapped copies: a pile of their own, clear of the other by more than
     the turned card leans (Quadrant's groupWidth keeps the room, TURNED_BESIDE). */
  .tapped-rep,
  .stacked.turned { margin: 0 calc(var(--card-w, 60px) * 0.06); }
  /* its number stands out past the turned corner */
  .tapped-rep:has(:global(.copies)),
  .stacked.turned { margin-right: calc(var(--card-w, 60px) * 0.07 + 6px); }
</style>
