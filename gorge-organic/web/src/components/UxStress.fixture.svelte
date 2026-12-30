<script lang="ts">
  import type { CardView, PlayerView, SeatInfo, View } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import BoardStage from './BoardStage.svelte';
  import HandFan from './HandFan.svelte';
  import FloatingStack from './FloatingStack.svelte';
  import RecentPlaysChip from './RecentPlays.svelte';
  import { RecentPlays } from '../lib/plays.svelte';
  import { autoPayPreview } from '../lib/autopaypreview.svelte';
  import { layoutStore } from '../lib/layouts.svelte';

  const params = new URLSearchParams(typeof window === 'undefined' ? '' : window.location.search);
  const scene = params.get('scene') ?? 'crowded';

  let nextId = 100;
  function card(over: Record<string, unknown> & { name: string }): CardView {
    return {
      id: nextId++,
      name: over.name,
      printing: { name: over.name, set: 'FDN', number: '1' },
      mana_cost: over.mana_cost ?? '',
      types: over.types ?? 'Creature',
      power: over.power ?? 2,
      toughness: over.toughness ?? 2,
      damage: over.damage ?? 0,
      tapped: over.tapped ?? false,
      summon_sick: over.summon_sick ?? false,
      attacking: over.attacking ?? false,
      controller: over.controller ?? 0,
      owner: over.owner ?? over.controller ?? 0,
      keywords: over.keywords ?? [],
      counters: over.counters ?? {},
      attached_to: over.attached_to ?? 0,
      is_token: over.is_token ?? false,
    } as unknown as CardView;
  }

  const oppLands = [
    card({ name: 'Swamp', types: 'Basic Land', controller: 1, tapped: true }),
    card({ name: 'Swamp', types: 'Basic Land', controller: 1, tapped: true }),
    card({ name: 'Mountain', types: 'Basic Land', controller: 1 }),
    card({ name: 'Mountain', types: 'Basic Land', controller: 1, tapped: true }),
    card({ name: 'Bloodfell Caves', types: 'Land', controller: 1 }),
    card({ name: 'Forest', types: 'Basic Land', controller: 1 }),
  ];
  const ownLand1 = card({ name: 'Island', types: 'Basic Land', controller: 0 });
  const ownLand2 = card({ name: 'Swamp', types: 'Basic Land', controller: 0 });
  const ownLands = [
    ownLand1,
    ownLand2,
    card({ name: 'Island', types: 'Basic Land', controller: 0, tapped: true }),
    card({ name: 'Swamp', types: 'Basic Land', controller: 0, tapped: true }),
    card({ name: 'Dismal Backwater', types: 'Land', controller: 0 }),
    card({ name: 'Plains', types: 'Basic Land', controller: 0 }),
    card({ name: 'Plains', types: 'Basic Land', controller: 0, tapped: true }),
  ];

  const oppCreatures = [
    card({ name: 'Vampire Nighthawk', mana_cost: '{1}{B}{B}', power: 2, toughness: 3, controller: 1, keywords: ['Flying', 'Deathtouch', 'Lifelink'], attacking: scene === 'crowded' }),
    card({ name: 'Perforating Artist', mana_cost: '{1}{B}{R}', power: 3, toughness: 2, controller: 1, keywords: ['Deathtouch'], damage: 1, counters: { '+1/+1': 1 } }),
    card({ name: 'Brazen Scourge', mana_cost: '{1}{R}{R}', power: 3, toughness: 3, controller: 1, keywords: ['Haste', 'Trample', 'Menace'], tapped: true }),
    card({ name: 'Nessian Hornbeetle', mana_cost: '{1}{G}', power: 4, toughness: 4, controller: 1, counters: { '+1/+1': 2 }, summon_sick: true }),
    card({ name: "Healer's Hawk", mana_cost: '{W}', power: 1, toughness: 1, controller: 1, keywords: ['Flying', 'Lifelink', 'Vigilance', 'Ward 1', 'Indestructible'] }),
  ];
  const ownCreatures = [
    card({ name: 'Dreadwing Scavenger', mana_cost: '{1}{U}{B}', power: 3, toughness: 3, controller: 0, keywords: ['Flying', 'First strike', 'Lifelink', 'Hexproof', 'Reach'], counters: { '+1/+1': 1 }, damage: 2 }),
    card({ name: 'Sanguine Syphoner', mana_cost: '{1}{B}', power: 1, toughness: 3, controller: 0, summon_sick: true }),
    card({ name: 'Diregraf Ghoul', mana_cost: '{B}', power: 2, toughness: 2, controller: 0, tapped: true }),
    card({ name: 'Bigfin Bouncer', mana_cost: '{3}{U}', power: 3, toughness: 2, controller: 0, keywords: ['Double strike', 'Protection from red'], damage: 1 }),
    card({ name: 'Spectral Sailor', mana_cost: '{U}', power: 1, toughness: 1, controller: 0, keywords: ['Flying'] }),
  ];

  const baseHand = [
    card({ name: 'Think Twice', mana_cost: '{1}{U}', types: 'Instant', zone: 'hand', controller: 0 }),
    card({ name: 'Uncharted Voyage', mana_cost: '{3}{U}', types: 'Instant', zone: 'hand', controller: 0 }),
    card({ name: "Hero's Downfall", mana_cost: '{1}{B}{B}', types: 'Instant', zone: 'hand', controller: 0 }),
    card({ name: 'Eaten Alive', mana_cost: '{B}', types: 'Sorcery', zone: 'hand', controller: 0 }),
    card({ name: 'Extravagant Replication', mana_cost: '{4}{U}{U}', types: 'Enchantment', zone: 'hand', controller: 0 }),
    card({ name: 'Island', types: 'Basic Land', zone: 'hand', controller: 0 }),
  ];
  const extraHand = [
    card({ name: 'Stab', mana_cost: '{B}', types: 'Instant', zone: 'hand', controller: 0 }),
    card({ name: 'Burst Lightning', mana_cost: '{R}', types: 'Instant', zone: 'hand', controller: 0 }),
    card({ name: 'Swamp', types: 'Basic Land', zone: 'hand', controller: 0 }),
  ];
  const ownHand = scene === 'hand9' ? [...baseHand, ...extraHand] : baseHand;

  const stackItems = scene === 'stack'
    ? [
        card({ name: 'Stab', mana_cost: '{B}', types: 'Instant', zone: 'stack', controller: 1, targets: [ownCreatures[0].id] }),
        card({ name: 'Burst Lightning', mana_cost: '{R}', types: 'Instant', zone: 'stack', controller: 0 }),
        card({ name: 'Fake Your Own Death', mana_cost: '{1}{B}', types: 'Instant', zone: 'stack', controller: 1 }),
        card({ name: 'Think Twice', mana_cost: '{1}{U}', types: 'Instant', zone: 'stack', controller: 0 }),
      ].map((c) => ({ id: c.id, card: c, controller: c.controller, targets: [], text: c.name, name: c.name }))
    : [];

  const ownPlayer: PlayerView = {
    seat: 0, name: 'You', life: 14, hand: ownHand, hand_count: ownHand.length,
    library_count: 24, graveyard: [card({ name: 'Macabre Waltz', types: 'Sorcery', zone: 'graveyard', controller: 0 })],
    exile: [], commanders: [], battlefield: [...ownCreatures, ...ownLands],
    pool: {}, pool_restrictions: [], lost: false, land_drop_spent: scene === 'hand9',
    graveyard_count: 1, exile_count: 0,
  } as unknown as PlayerView;

  const oppPlayer: PlayerView = {
    seat: 1, name: 'Bot', life: 11, hand: [], hand_count: 4,
    library_count: 21, graveyard: [], exile: [], commanders: [],
    battlefield: [...oppCreatures, ...oppLands], pool: {}, pool_restrictions: [], lost: false,
    graveyard_count: 0, exile_count: 0,
  } as unknown as PlayerView;

  const view: View = {
    viewer: 0, visibility: 'seat', turn: 7, round: 4,
    step: scene === 'crowded' ? 'declare-blockers' : 'main1',
    phase: scene === 'crowded' ? 'combat' : 'main1',
    active: scene === 'crowded' ? 1 : 0,
    priority: 0, over: false, draw: false, winner: null,
    players: [ownPlayer, oppPlayer],
    battlefield: [...ownCreatures, ...ownLands, ...oppCreatures, ...oppLands],
    stack: stackItems,
  } as unknown as View;

  const seats: SeatInfo[] = [
    { seat: 0, name: 'You', colour: '#d4ad62', bot: false },
    { seat: 1, name: 'Bot', colour: '#4a8fd4', bot: true },
  ] as unknown as SeatInfo[];

  // BoardStage reads view.players[seat].battlefield; check stack/events
  const plays = new RecentPlays(0);
  if (scene === 'stack') plays.see({ type: 'step', prev: { ...view, stack: [] }, next: view, transitions: [] });

  $effect(() => {
    layoutStore.profile.panels.rail = 'hidden';
    if (scene === 'crowded') autoPayPreview.set([ownLand1.id, ownLand2.id]);
    else autoPayPreview.clear();
    return () => autoPayPreview.clear();
  });

  // Synthetic playable highlights for visual testing
  const fakeOptions = {
    byObj: new Map([
      [ownHand[0].id, [{ index: 0, kind: 'cast', label: 'Cast Think Twice' }]],
      [ownHand[5].id, [{ index: 1, kind: 'play_land', label: 'Play Island' }]],
      [oppCreatures[0].id, [{ index: 2, kind: 'target', label: 'Target Vampire Nighthawk' }]],
    ]),
    byPlayer: new Map(),
    picked: [],
    tone: 'offered' as const,
    post: () => {},
  } as unknown as CardOptions;
</script>

<div class="table rail-hidden" style="position:relative;width:100vw;height:100vh;background:#1c1915;overflow:hidden">
  <BoardStage
    {view}
    {seats}
    options={fakeOptions}
    seat={0}
    stops={{ yours: new Set(['main1', 'main2']), opponents: new Set(['end']) }}
    onToggle={() => {}}
    mulligan={false}
    controls={null}
    controlsLive={false}
  >
    {#snippet hand({ cardWidth, visible, raise })}
      <HandFan player={ownPlayer} {cardWidth} {visible} {raise} options={fakeOptions} />
    {/snippet}
  </BoardStage>
  {#if scene === 'stack'}
    <FloatingStack {view} yields={null} onYield={null} viewerSeat={0} />
    <RecentPlaysChip {plays} />
  {/if}
</div>
