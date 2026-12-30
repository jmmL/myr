<script lang="ts">
  import type { CardView, PaymentAction, PlayerView } from '../protocol';
  import CardTile from './CardTile.svelte';
  import HandFan from './HandFan.svelte';

  /**
   * A hand over a row of lands, with the payments a dirac table sends: each has
   * a plan whose activations are empty, and names the lands in `taps`.
   */
  const card = (id: number, name: string, types: string): CardView => ({
    id, name, types, printing: { name }, token: '', tapped: false, power: 0, toughness: 0,
    damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false,
  });
  const lands = [card(11, 'Swamp', 'Basic Land Swamp'), card(12, 'Mountain', 'Basic Land Mountain'), card(13, 'Forest', 'Basic Land Forest')];
  const hand = [card(54, 'Stab', 'Instant'), card(55, 'Giant Growth', 'Instant'), card(56, 'Island', 'Basic Land Island')];
  const pays = (object: number, label: string, taps: number[]): PaymentAction => ({
    id: `pay-${object}`, cast: { object, face: 0, origin: 'hand' }, label, taps,
    plans: [{ id: 'auto', version: 1, cost: { generic: 0, mana: [0, 0, 0, 0, 0, 0] }, activations: [], pool_spend: [0, 0, 0, 0, 0, 0], pool_after: [0, 0, 0, 0, 0, 0] }],
  });
  const paymentActions = [pays(54, 'Cast Stab', [11, 13]), pays(55, 'Cast Giant Growth', [13])];
  const player: PlayerView = {
    seat: 0, name: 'Ari', life: 20, lost: false, spells_cast_this_turn: 0, life_gained_this_turn: 0, life_lost_this_turn: 0, tokens_created_this_turn: 0, library_size: 40, hand_size: 3, graveyard_size: 0,
    completed_dungeons: 0, hand, battlefield: lands, graveyard: [], exile: [], pool: {}, command: [], commanders: [], commander_casts: [],
  };
</script>

<div style="display: flex; gap: 24px; padding: 24px; height: 360px" data-lands>
  {#each lands as land (land.id)}<CardTile card={land} />{/each}
</div>
<HandFan {player} width={900} {paymentActions} autoPay={true} onCastPayment={() => {}} />
