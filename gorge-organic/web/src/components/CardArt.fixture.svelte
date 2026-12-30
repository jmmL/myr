<script lang="ts">
  import type { CardView } from '../protocol';
  import CardTile from './CardTile.svelte';

  /**
   * One tapped creature with its picture, for what a new view does to it:
   * window.nextView() hands the tile a fresh object for the same card, as
   * every step of a game does; window.nextView('Name') another card.
   */
  const picture = (name: string) => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="60" height="44"><title>${name}</title><rect width="60" height="44" fill="teal"/></svg>`)}`;
  window.fetch = async (input) => {
    const name = new URL(String(input), window.location.href).searchParams.get('exact') ?? '';
    return new Response(JSON.stringify({ name, image_uris: { normal: picture(name), art_crop: picture(name) } }), { headers: { 'Content-Type': 'application/json' } });
  };
  const creature = (name: string): CardView => ({
    id: 5, name, types: 'Creature — Bear', mana_cost: '{1}{G}', printing: { name }, token: '', tapped: true,
    power: 2, toughness: 2, damage: 0, attacking: false, controller: 0, owner: 0, summon_sick: false,
  });
  let card = $state.raw(creature('Grizzly Bears'));
  (window as unknown as { nextView: (name?: string) => void }).nextView = (name = card.name) => (card = creature(name));
</script>

<div style="width:120px;padding:40px"><CardTile {card} art /></div>
