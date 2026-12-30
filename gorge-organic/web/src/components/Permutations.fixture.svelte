<script lang="ts">
  import type { CardView } from '../protocol';
  import { IMAGE_KEY } from '../lib/images';
  import CardImage from './CardImage.svelte';
  import CardTile from './CardTile.svelte';
  import ManaSymbols from './ManaSymbols.svelte';

  const ART_BASE = (typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('artBase')) || '/__art__';
  // 100% real FDN and MH3 cards cached in play/art/.
  const STEMS: Record<string, string> = {
    Plains: 'd175337999aa0d47a2b013f4419057ffad52b83dbdbdb4bdc4fdd94a36ae88f0',
    Island: '7dab1da4a36f4fb6dea7b893fe78ee6978d277baa51b9a50aa192bde06d8da68',
    Swamp: '4d1ef76674b933839113bfaa2b41ed302ddbf440f726ebbd5a72d64b22dd581c',
    Mountain: 'e89d0407f757cea6ceb646ac44ba1b6cb9efee096093f536c02b655d12b26b4b',
    Forest: '20f8affb18eab9141f04b8ae87581c00ebedc2c9d368c417480940e731ece7e0',
    'Bloodfell Caves': '660c3f9c6107f60cd68e553eda5e26167f255a872e235a494b2e1ef06e56e287',
    "Healer's Hawk": 'e62bea7e7a4b7317e2b67ecae2d7ef24ddb2e1c0f6910b2026aabe6e0934bfff',
    'Faebloom Trick': '6196e95bd03c9d2da52049855ded718fc953366e1c68949d9a8be578fef6874d',
    'Vampire Nighthawk': 'a78c377f8877d4f23155150d18e427552eb527469a27e11c04bd9d4fce0da5b3',
    'Burst Lightning': '29e5f48ed0dd76ef3167ce63ee2fa6f2fb508609e2f7d4c447ded8cf6b50aedf',
    'Llanowar Elves': '22ef506926986b45a7601d37016e99c22a59e8bfe624c2b2542e5b816084ecd7',
    'Glaring Fleshraker': '48c9f9fa6224c5d4090c41bc27712930aa91c668f3e9ae5b694d35d062ecd3a2',
    'Dreadwing Scavenger': 'a440b2dfb0c77f84adb5b4366a8e003e51c935d957c18a01d10db5388ca1fc21',
    'Perforating Artist': 'a2b3e2715bc163ece532c86dc3a59ad4e56d948a56b7e509c4abad1992057ed4',
    'Arna Kennerüd, Skycaptain': '7c25d9c6e033123ec5f8ecbe49c1f535c530fbfa018c232cb1162376cc0f5b1c',
    'Writhing Chrysalis': '93f030b16ea824a89eacaaf5b4398912e4e354936c353eff79376fe1fcf2159d',
    'Liliana, Dreadhorde General': 'e5934c66c69de96fdda5c40acc781ff2dce8f409539b9b1c74263a4373053b40',
    'Banishing Light': '9e62327a69bd81f2aa69fef24e7a3621f01d97b2fbc80663221d6a71be6d8a6c',
  };

  for (const [name, stem] of Object.entries(STEMS)) {
    localStorage.setItem(`${IMAGE_KEY}${name}`, `${ART_BASE}/${stem}.art.jpg`);
  }

  const origFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    if (url.includes('/cards/named')) {
      const m = new URL(url, window.location.origin).searchParams.get('exact') ?? '';
      if (STEMS[m]) {
        const res = await origFetch(`${ART_BASE}/${STEMS[m]}.json`);
        if (res.ok) return res;
      }
      return new Response('not found', { status: 404 });
    }
    return origFetch(input, init);
  };

  function makeCard(id: number, name: string, over: Record<string, unknown>): CardView {
    return {
      id, name, printing: { name, set: 'FDN', number: '1' },
      mana_cost: '', types: 'Creature', keywords: [], counters: {},
      damage: 0, tapped: false, summon_sick: false, attacking: false,
      controller: 0, owner: 0, attached_to: 0, is_token: false,
      ...over,
    } as unknown as CardView;
  }

  const row1 = [
    makeCard(1, "Healer's Hawk", { types: 'Creature', mana_cost: '{W}', power: 1, toughness: 1, keywords: ['Flying', 'Lifelink'] }),
    makeCard(2, 'Faebloom Trick', { types: 'Instant', mana_cost: '{2}{U}' }),
    makeCard(3, 'Vampire Nighthawk', { types: 'Creature', mana_cost: '{1}{B}{B}', power: 2, toughness: 3, keywords: ['Flying', 'Deathtouch', 'Lifelink'] }),
    makeCard(4, 'Burst Lightning', { types: 'Instant', mana_cost: '{R}' }),
    makeCard(5, 'Llanowar Elves', { types: 'Creature', mana_cost: '{G}', power: 1, toughness: 1 }),
    makeCard(6, 'Glaring Fleshraker', { types: 'Creature', mana_cost: '{2}{C}', power: 2, toughness: 2 }),
  ];

  const row2 = [
    makeCard(11, 'Dreadwing Scavenger', { types: 'Creature', mana_cost: '1 U B', power: 2, toughness: 2, keywords: ['Flying'] }),
    makeCard(12, 'Perforating Artist', { types: 'Creature', mana_cost: '1 B R', power: 3, toughness: 2, keywords: ['Deathtouch'] }),
    makeCard(13, 'Arna Kennerüd, Skycaptain', { types: 'Legendary Creature', mana_cost: '2 W U B', power: 4, toughness: 4, keywords: ['Flying', 'Lifelink', 'Ward'] }),
    makeCard(14, 'Writhing Chrysalis', { types: 'Creature', mana_cost: '2 R G', power: 2, toughness: 3, keywords: ['Devoid', 'Reach'] }),
    makeCard(15, 'Liliana, Dreadhorde General', { types: 'Legendary Planeswalker', mana_cost: '4 B B', counters: { LOYALTY: 6 } }),
    makeCard(16, 'Banishing Light', { types: 'Enchantment', mana_cost: '2 W' }),
  ];

  const row3 = [
    makeCard(21, 'Plains', { types: 'Basic Land' }),
    makeCard(22, 'Island', { types: 'Basic Land' }),
    makeCard(23, 'Swamp', { types: 'Basic Land' }),
    makeCard(24, 'Mountain', { types: 'Basic Land' }),
    makeCard(25, 'Forest', { types: 'Basic Land' }),
    makeCard(26, 'Bloodfell Caves', { types: 'Land' }),
  ];

  const row4 = [
    row1[0], // Healer's Hawk (W)
    makeCard(31, 'Dreadwing Scavenger', { types: 'Creature', mana_cost: '1 U B', power: 2, toughness: 2, keywords: ['Flying'], tapped: true }),
    row2[2], // Arna Kennerüd, Skycaptain (WUB)
    makeCard(32, 'Writhing Chrysalis', { types: 'Creature', mana_cost: '2 R G', power: 2, toughness: 3, keywords: ['Devoid', 'Reach'], summon_sick: true }),
    row2[4], // Liliana, Dreadhorde General (Planeswalker, Loyalty 6)
    row1[5], // Glaring Fleshraker (Colourless {2}{C})
    row3[1], // Island (Basic Land)
  ];
</script>

<main class="sheet">
  <section>
    <h2>1. Mono-colours (W / U / B / R / G) + Colourless Eldrazi (Glaring Fleshraker, MH3)</h2>
    <div class="row" style="--card-w:176px">
      {#each row1 as c (c.id)}<CardImage card={c} />{/each}
    </div>
  </section>

  <section>
    <h2>2. Multicolour (FDN &amp; MH3: 2 &amp; 3 colours), Planeswalker (Loyalty), Enchantment &amp; Long Text</h2>
    <div class="row" style="--card-w:176px">
      {#each row2 as c (c.id)}<CardImage card={c} />{/each}
    </div>
  </section>

  <section>
    <h2>3. Basic Lands (FDN art, prominent emblem) + Nonbasic Dual Land</h2>
    <div class="row" style="--card-w:176px">
      {#each row3 as c (c.id)}<CardImage card={c} />{/each}
    </div>
  </section>

  <section>
    <h2>4. Battlefield Art Tiles (uniform aspect ratio, tapped tilt, Devoid, zZz, Loyalty)</h2>
    <div class="row" style="--card-w:148px">
      {#each row4 as c (c.id)}<CardTile card={c} art={true} />{/each}
    </div>
  </section>

  <section>
    <h2>5. Mana Symbols — centered 1:1 circles (W, U, B, R, G, C, 0, 1, 2, 5, X)</h2>
    <div class="mana-bar"><ManaSymbols cost="W U B R G C 0 1 2 5 X" /></div>
  </section>
</main>

<style>
  .sheet {
    padding: 20px 24px 28px;
    display: flex;
    flex-direction: column;
    gap: 18px;
    background: #1c1915;
    width: fit-content;
    min-width: 1140px;
    box-sizing: border-box;
  }
  section {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  h2 {
    margin: 0;
    font: 600 13px/1.2 system-ui, sans-serif;
    color: #d6cfc2;
  }
  .row {
    display: flex;
    align-items: flex-start;
    gap: 12px;
  }
  .mana-bar {
    padding: 14px 24px;
    width: fit-content;
    border-radius: var(--radius-control);
    background: #14161b;
    border: 1px solid #353a43;
    transform-origin: left center;
    transform: scale(1.9);
    margin: 28px 0 32px;
  }
</style>
