<script lang="ts">
  import type { CardView, Decision, PlayerView, SeatInfo, StackView, View } from '../protocol';
  import { overTargets, showAsking } from '../lib/asking';
  import { optionsByObj, optionsByPlayer, type CardOptions } from '../lib/cardoptions';
  import { combatBoard } from '../lib/combatboard.svelte';
  import { declaredCombatTags } from '../lib/prompts/combat';
  import Arrows from './Arrows.svelte';
  import FloatingStack from './FloatingStack.svelte';
  import { form } from '../lib/formfactor.svelte';
  import BoardStage from './BoardStage.svelte';
  import HandFan from './HandFan.svelte';
  import PileHost from './PileHost.svelte';
  import { pileOpener } from '../lib/pileopener.svelte';
  import PromptDock from './prompts/PromptDock.svelte';
  import ZoomCard from './ZoomCard.svelte';
  import SeatPanel from './SeatPanel.svelte';
  import { SeatPanelState } from '../lib/seatpanel.svelte';
  import { layoutStore } from '../lib/layouts.svelte';

  /**
   * A set-up board for what lies under a permanent (lib/tucked) and for the
   * players' counters: an equipped and enchanted creature, an Aura on the
   * other player's creature, and a card held in exile by each side.
   *
   *  - ?tapped turns the creature under the attachments sideways;
   *  - ?target offers the creature's Aura as a target;
   *  - ?act offers two actions on the creature and two on its Aura;
   *  - ?hand=N holds N cards;
   *  - ?elsewhere can cast cards from the graveyard, exile and the top of the library (&pile=graveyard or exile opens one);
   *  - ?counters gives the viewer three kinds of counter;
   *  - ?walker gives the viewer a planeswalker;
   *  - ?fight has the other player attack, and asks for blocks; ?fight=2 attacks with two creatures;
   *  - ?blocks declares blocks by the creature under the attachments and one Glyph Elemental;
   *  - ?ask poses the creature's "you may pay {E}{E}" trigger;
   *  - ?respond is the other player's turn with that trigger on the stack and priority yours: Undo, what passes more than once, and the stack's box;
   *  - ?fight has one attacker at you, ?fight=2 two, ?walker&fight=walker one at your planeswalker;
   *  - ?ask&stack=N puts N triggers in the stack's box over the board;
   *  - ?scry asks for Serum Visionary's scry 2, with a creature on top;
   *  - ?counter asks what to target: a spell on the stack, a creature, or the other player;
   *  - ?counter&trigger has the creature's own trigger on the stack, which is no target;
   *  - ?look offers one of three cards from the top of the library, ?grave a target in your graveyard;
   *  - ?token adds Reef Worm's Fish, whose words come with it;
   *  - ?crowd=small is a few creatures and one loose artifact each; ?crowd=big is far more than a row holds, with a land that has become a creature;
   *  - ?lands=few|some|many sets both players' lands, basics and special ones, a third of them tapped; &others=N gives each N artifacts
   *    (&same: alike), &beside puts the lands in the creatures' row; window.__lands(name) plays one more of yours and window.__tap(id) taps or untaps one,
   *    __remove(id) takes one away and __stack(n) puts n triggers on the stack;
   *  - ?ask&paused does so with Auto paused, as after an Undo.
   */
  const params = new URLSearchParams(typeof window === 'undefined' ? '' : window.location.search);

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
      attacking_player: over.attacking_player,
      attacking_permanent: over.attacking_permanent,
      attacked_permanent: over.attacked_permanent,
      exiled_cards: over.exiled_cards ?? [],
      attached_to: over.attached_to ?? 0,
      blocked_by: over.blocked_by ?? [],
      is_token: over.is_token ?? false,
      printed_pt: over.printed_pt,
      rules_text: over.rules_text,
    } as unknown as CardView;
  }

  // A creature of each player's, held in exile by permanents.
  const held = card({ name: 'Writhing Chrysalis', mana_cost: '{2}{R}{G}', types: 'Creature — Eldrazi Drone', controller: 1 });
  const heldOwn = card({ name: 'Dreamtide Whale', mana_cost: '{2}{U}', types: 'Creature — Whale', controller: 0 });

  const gargoyle = card({ name: 'Riddle Gate Gargoyle', mana_cost: '{W}{U}', types: 'Artifact Creature — Gargoyle', power: 5, toughness: 4, keywords: ['Flying'], tapped: params.has('tapped') });
  const plain = card({ name: 'Glyph Elemental', mana_cost: '{1}{W}', types: 'Enchantment Creature — Elemental', power: 2, toughness: 2 });
  const twin = card({ name: 'Glyph Elemental', mana_cost: '{1}{W}', types: 'Enchantment Creature — Elemental', power: 2, toughness: 2 });
  const fish = params.has('token') ? [card({ name: 'Fish Token', types: 'Creature Fish', power: 3, toughness: 3, printed_pt: '3/3', is_token: true, rules_text: 'When this token dies, create a 6/6 blue Whale creature token with "When this token dies, create a 9/9 blue Kraken creature token."' })] : [];
  const slith = card({ name: 'Hexgold Slith', mana_cost: '{1}{W}', types: 'Artifact Creature — Phyrexian Slith', power: 3, toughness: 1 });
  const ram = card({ name: 'Cranial Ram', mana_cost: '{B}{R}', types: 'Artifact — Equipment', attached_to: gargoyle.id });
  const umbra = card({ name: 'Dog Umbra', mana_cost: '{1}{W}', types: 'Enchantment — Aura', attached_to: gargoyle.id });
  const prison = card({ name: 'Static Prison', mana_cost: '{W}', types: 'Enchantment', counters: { STUN: 2 }, exiled_cards: [held.id] });
  const walker = params.has('walker') ? [card({ name: 'Ajani, Caller of the Pride', types: 'Legendary Planeswalker — Ajani', counters: { LOYALTY: 4 } })] : [];
  const fight = params.has('fight');
  const blocks = params.has('blocks');
  const altisaur = card({ attacking: fight || blocks, tapped: fight, attacking_player: fight ? 0 : undefined, ...(params.get('fight') === 'walker' ? { attacking_permanent: true, attacked_permanent: walker[0].id } : {}), name: 'Annoyed Altisaur', mana_cost: '{5}{G}{G}', types: 'Creature — Dinosaur', controller: 1, power: 6, toughness: 5, keywords: ['Reach', 'Trample'], blocked_by: blocks ? [gargoyle.id] : [] });
  const two = params.get('fight') === '2';
  const repurposer = card({ name: 'Eldrazi Repurposer', mana_cost: '{2}{G}', controller: 1, power: 3, toughness: 3, attacking: blocks || two, tapped: two, attacking_player: two ? 0 : undefined, blocked_by: blocks ? [twin.id] : [] });
  const insignificance = card({ name: 'Utter Insignificance', mana_cost: '{1}{U}', types: 'Enchantment — Aura', controller: 0, attached_to: altisaur.id });
  const axe = card({ name: "Inventor's Axe", mana_cost: '{1}{R}', types: 'Artifact — Equipment', controller: 1, attached_to: altisaur.id });
  const light = card({ name: 'Banishing Light', mana_cost: '{2}{W}', types: 'Enchantment', controller: 1, exiled_cards: [heldOwn.id] });

  const lands = (n: number, name: string, controller: number) => Array.from({ length: n }, (_, i) => card({ name, types: `Basic Land — ${name}`, controller, tapped: i % 2 === 1 }));
  const ownHand = [
    card({ name: 'Metastatic Evangel', mana_cost: '{2}{W}', types: 'Creature' }),
    card({ name: 'Plains', types: 'Basic Land — Plains' }),
    ...Array.from({ length: Math.max(0, Number(params.get('hand') ?? 2) - 2) }, () => card({ name: 'Riddle Gate Gargoyle', mana_cost: '{W}{U}' })),
  ];
  const ownPlayer = {
    seat: 0, name: 'You', life: 14, hand: ownHand, hand_size: ownHand.length, library_size: 24, graveyard_size: 0, graveyard: [],
    exile: [heldOwn], commanders: [], battlefield: [...walker, gargoyle, plain, twin, ...fish, slith, ram, umbra, prison, insignificance, ...lands(3, 'Plains', 0), ...lands(3, 'Island', 0)],
    pool: {}, pool_restrictions: [], lost: false, counters: params.has('counters') ? { ENERGY: 12, POISON: 3, EXPERIENCE: 4 } : { ENERGY: 5 },
  } as unknown as PlayerView;
  const oppPlayer = {
    seat: 1, name: 'Bot', life: 11, hand: [], hand_size: 4, library_size: 21, graveyard_size: 0, graveyard: [],
    exile: [held], commanders: [],
    battlefield: [altisaur, repurposer, axe, light, ...lands(4, 'Forest', 1), ...lands(3, 'Mountain', 1)],
    pool: {}, pool_restrictions: [], lost: false, counters: { ENERGY: 2, POISON: 3 },
  } as unknown as PlayerView;
  const crowd = params.get('crowd');
  if (crowd) {
    const big = crowd === 'big';
    const some = (names: string[], types: string, controller: number) => names.slice(0, big ? names.length : 2).map((name) => card({ name, types, controller, power: 3, toughness: 3 }));
    const kite = (controller: number) => card({ name: 'Mandibular Kite', types: 'Artifact — Equipment', controller, mana_cost: '{3}{W}' });
    const loose = (controller: number) => [kite(controller), ...(big ? some(['Static Prison', 'Banishing Light', 'Unholy Annex', 'Solemnity'], 'Enchantment', controller) : [])];
    const bodies = ['Glyph Elemental', 'Hexgold Slith', 'Riddle Gate Gargoyle', 'Eldrazi Repurposer', 'Annoyed Altisaur', 'Writhing Chrysalis', 'Dreamtide Whale', 'Horrid Shadowspinner', 'Boggart Trawler', 'Ondu Knotmaster', 'Marang River Regent'];
    const animated = card({ name: 'Restless Fortress', types: 'Land Creature — Nightmare', power: 1, toughness: 4 });
    ownPlayer.battlefield = [...some(bodies, 'Creature', 0), animated, ...loose(0), ...lands(3, 'Plains', 0), ...lands(3, 'Island', 0), ...(big ? lands(2, 'Swamp', 0) : [])];
    oppPlayer.battlefield = [...some(bodies.slice(2), 'Creature', 1), ...loose(1), ...lands(4, 'Forest', 1), ...lands(3, 'Mountain', 1)];
    ownPlayer.exile = [];
    oppPlayer.exile = [];
  }
  const landSet = params.get('lands');
  if (landSet) {
    const sets: Record<string, [string, number][][]> = {
      few: [[['Forest', 2], ['Island', 2], ['Evolving Wilds', 1]], [['Mountain', 2], ['Swamp', 1]]],
      some: [[['Forest', 4], ['Island', 3], ['Evolving Wilds', 1]], [['Mountain', 4], ['Swamp', 3], ['Snowfield Border', 1]]],
      many: [[['Forest', 9], ['Island', 7], ['Evolving Wilds', 2], ['Restless Fortress', 1]], [['Mountain', 8], ['Swamp', 6], ['Evolving Wilds', 1]]],
    };
    const basic = ['Plains', 'Island', 'Swamp', 'Mountain', 'Forest'];
    [ownPlayer, oppPlayer].forEach((p, seat) => {
      const all = sets[landSet][seat].flatMap(([name, n]) => Array.from({ length: n }, () => card({ name, controller: seat, power: 0, toughness: 0, types: basic.includes(name) ? `Basic Land — ${name}` : 'Land' })));
      all.forEach((c, i) => (c.tapped = i % 3 === 2));
      // Played in turn, not colour by colour.
      const played = all.filter((_, i) => i % 2 === 0).concat(all.filter((_, i) => i % 2 === 1));
      const artifacts = Array.from({ length: Number(params.get('others') ?? 0) }, (_, i) => card({ name: params.has('same') ? 'Mandibular Kite' : ['Mandibular Kite', "Inventor's Axe", 'Banishing Light'][i % 3], types: 'Artifact', controller: seat, summon_sick: params.has('same') && i === 2 }));
      p.battlefield = [card({ name: seat ? 'Annoyed Altisaur' : 'Glyph Elemental', controller: seat }), card({ name: 'Hexgold Slith', controller: seat }), ...played, ...artifacts];
      p.exile = [];
    });
  }
  const view = {
    viewer: 0, visibility: 'seat', turn: 7, round: 4, step: 'main1', phase: 'main1', active: 0, priority: 0,
    over: false, draw: false, winner: null, players: [ownPlayer, oppPlayer], stack: [],
  } as unknown as View;

  const seats: SeatInfo[] = [
    { seat: 0, name: 'You', colour: '#d4ad62', bot: false, human: true },
    { seat: 1, name: 'Bot', colour: '#4a8fd4', bot: true },
  ] as unknown as SeatInfo[];

  if (blocks) combatBoard.tags = declaredCombatTags(view);
  layoutStore.profile.panels.rail = 'hidden';
  if (params.has('beside')) layoutStore.profile.regions.lands.row = 0;
  // The other player's Aura target ask: the strip under a permanent is a target too.
  const offers = (c: CardView, kind: string, ...labels: string[]) => [c.id, labels.map((label, index) => ({ index, kind, label, obj: c.id, player: 0 }))] as const;
  const byObj = params.has('target')
    ? [offers(umbra, 'permanent', 'Dog Umbra'), offers(slith, 'permanent', 'Hexgold Slith')]
    : params.has('act')
      ? [offers(gargoyle, 'activate', 'First ability', 'Second ability'), offers(umbra, 'activate', 'First ability', 'Second ability')]
      : two
        ? [offers(gargoyle, 'block', 'Block Annoyed Altisaur', 'Block Eldrazi Repurposer')]
        : null;
  const setUp = (byObj ? { byObj: new Map(byObj), byPlayer: new Map(), picked: [], tone: 'initiative', post: () => {} } : null) as unknown as CardOptions | null;

  const respond = params.has('respond');
  const spell = { id: 900, kind: 'spell', name: 'Eldrazi Repurposer', controller: 1, card: card({ name: 'Eldrazi Repurposer', mana_cost: '{2}{G}', types: 'Creature — Eldrazi Drone', controller: 1, power: 3, toughness: 3 }), targets: [], optional: false, text: '' } as unknown as StackView;
  const altisaurTrigger = { ...spell, id: 901, kind: 'trigger', name: 'Annoyed Altisaur', card: altisaur, source: altisaur.id, text: 'Cascade' } as unknown as StackView;
  const ask = /^(\d|bottom)/.test(params.get('odd') ?? '') || ['ask', 'scry', 'counter', 'look', 'grave'].some((p) => params.has(p)) || fight || respond;
  const realFetch = window.fetch.bind(window);
  const trigger = {
    id: 900, kind: 'trigger', name: 'Riddle Gate Gargoyle', controller: 0, source: gargoyle.id, targets: [], optional: false,
    text: 'Whenever you attack, you may pay {E}{E}. When you do, target creature you control gains lifelink until end of turn.',
  } as unknown as StackView;
  const blockAsk = {
    seq: 8, player: 0, kind: 'blockers', min: 0, max: 2, prompt: 'Declare blockers',
    options: [plain, twin].flatMap((c) => (two ? [altisaur, repurposer] : [altisaur]).map((a) => ({ kind: 'block', label: `Block ${a.name}`, obj: c.id, attacker: a.id, player: 0 }))).map((o, index) => ({ ...o, index })),
  } as unknown as Decision;
  const priorityAsk = { seq: 9, player: 0, kind: 'priority', min: 1, max: 1, prompt: 'Priority', options: [{ index: 0, kind: 'pass', label: 'Pass', player: 0 }] } as unknown as Decision;
  // A phone's sheet at its tallest: a target choice with more names than fit.
  const targetAsk = {
    seq: 10, player: 0, kind: 'target', min: 0, max: 2, prompt: 'Choose up to two targets', source: gargoyle.id,
    options: Array.from({ length: 14 }, (_, index) => ({ index, kind: 'target', label: `Riddle Gate Gargoyle ${index}`, obj: gargoyle.id, player: 0 })),
  } as unknown as Decision;
  // Paying for a cast by hand, with a land tapped (?paying=land) or none yet.
  const payAsk = {
    seq: 11, player: 0, kind: 'choose', min: 1, max: 1, prompt: 'Pay for Hexgold Slith',
    options: [['autofill', 'Pay the Rest'], ['cancel_cast', 'Cancel'], ...(params.get('paying') === 'land' ? [['undo_tap', 'Undo']] : [])].map(([kind, label], index) => ({ index, kind, label, player: 0 })),
    mana_payment: { cost: { generic: 1, mana: [1, 0, 0, 0, 0, 0] }, owed: { generic: 1, mana: [0, 0, 0, 0, 0, 0] }, pool: [0, 0, 0, 0, 0, 0], autofill: [] },
  } as unknown as Decision;
  const visionary = card({ name: 'Serum Visionary', mana_cost: '{2}{U}', types: 'Creature — Vedalken Wizard' });
  const scryAsk = {
    seq: 12, player: 0, kind: 'arrange', min: 0, max: 2, prompt: 'Scry 2', source: visionary.id,
    options: ['Horrid Shadowspinner', 'Island'].map((label, index) => ({ index, kind: 'bottom', label, obj: 700 + index, player: 0 })),
  } as unknown as Decision;
  const counterAsk = {
    seq: 13, player: 0, kind: 'target', min: 1, max: 1, prompt: 'Choose a target', source: visionary.id,
    options: [
      { kind: 'permanent', label: 'Annoyed Altisaur', obj: altisaur.id }, { kind: 'spell', label: 'Eldrazi Repurposer', obj: 900 }, { kind: 'player', label: 'Bot', player: 1 },
    ].map((o, index) => ({ player: 0, ...o, index })),
  } as unknown as Decision;
  const lookAsk = {
    seq: 14, player: 0, kind: 'choose', min: 0, max: 1, prompt: 'Look at the top 3 card(s) of your library: put up to 1 matching card(s) into your hand', source: visionary.id,
    options: ['Horrid Shadowspinner', 'Hexgold Slith', 'Island'].map((name, index) => ({ index, kind: 'dig', label: `Put ${name} on bottom`, obj: 710 + index, player: 0 })),
  } as unknown as Decision;
  const buried = [card({ name: 'Horrid Shadowspinner', mana_cost: '{1}{U}{B}', types: 'Creature — Horror', power: 2, toughness: 3 }), card({ name: 'Hexgold Slith', mana_cost: '{1}{W}', types: 'Artifact Creature — Phyrexian Slith', power: 3, toughness: 1 })];
  if (params.has('grave')) Object.assign(ownPlayer, { graveyard: buried, graveyard_size: buried.length });
  if (params.has('both')) Object.assign(oppPlayer, { graveyard: [card({ name: 'Horrid Shadowspinner', mana_cost: '{1}{U}{B}', types: 'Creature — Horror', power: 2, toughness: 3, controller: 1 })], graveyard_size: 1 });
  if (params.has('both')) buried.push(oppPlayer.graveyard[0]);
  // Cards with more than one part, in the hand, in play and to choose from.
  const odd = params.has('odd') ? [
    card({ name: 'Boggart Trawler', mana_cost: '{2}{B}', types: 'Creature — Goblin', power: 3, toughness: 1 }),
    card({ name: 'Ondu Knotmaster', mana_cost: '{2}{W}{B}', types: 'Creature — Kor Rogue', power: 2, toughness: 2 }),
    card({ name: 'Tamiyo, Inquisitive Student', mana_cost: '{U}', types: 'Legendary Creature — Moonfolk Wizard', power: 0, toughness: 3 }),
    card({ name: 'Marang River Regent', mana_cost: '{4}{U}{U}', types: 'Creature — Dragon', power: 6, toughness: 7 }),
    card({ name: 'Fire', mana_cost: '{1}{R}', types: 'Instant', power: undefined, toughness: undefined }),
    card({ name: 'Bruna, the Fading Light', mana_cost: '{5}{W}{W}', types: 'Legendary Creature — Angel Horror', power: 5, toughness: 7 }),
  ] : [];
  if (['hand', 'bottom'].includes(params.get('odd') ?? '')) Object.assign(ownPlayer, { hand: odd, hand_size: odd.length });
  if (params.get('odd') === 'play') ownPlayer.battlefield.push(odd[0], { ...odd[2], name: 'Tamiyo, Seasoned Scholar', printing: { ...odd[2].printing, name: 'Tamiyo, Seasoned Scholar' }, types: 'Legendary Planeswalker — Tamiyo', counters: { LOYALTY: 4 }, tapped: params.has('live'), damage: params.has('live') ? 1 : 0 });
  // A mulligan's cards to put on the bottom.
  const bottomAsk = {
    seq: 18, player: 0, kind: 'mulligan', min: 2, max: 2, prompt: 'Put 2 cards on the bottom',
    options: odd.map((c, index) => ({ index, kind: 'bottom', label: c.name, obj: c.id, player: 0 })),
  } as unknown as Decision;
  const oddAsk = {
    seq: 17, player: 0, kind: 'choose', min: 1, max: 1, prompt: 'Choose a card', source: visionary.id,
    options: odd.slice(...(params.get('odd') ?? '0,3').split(',').map(Number)).map((c, index) => ({ index, kind: 'dig', label: c.name, obj: c.id, player: 0 })),
  } as unknown as Decision;
  const graveAsk = {
    seq: 15, player: 0, kind: 'target', min: 1, max: 1, prompt: 'Choose a target', source: visionary.id,
    options: buried.map((c, index) => ({ index, kind: 'permanent', label: c.name, obj: c.id, player: 0 })),
  } as unknown as Decision;
  if (['scry', 'counter', 'look', 'grave'].some((p) => params.has(p))) ownPlayer.battlefield.push(visionary);
  // Two triggers to order, one of them from the spell on the stack.
  const orderAsk = {
    seq: 16, player: 0, kind: 'trigger_order', min: 2, max: 2, prompt: 'Order your triggers',
    options: [['Eldrazi Repurposer', 900], ['Annoyed Altisaur', altisaur.id]].map(([label, obj], index) => ({ index, kind: 'trigger', label, obj, player: 0 })),
  } as unknown as Decision;
  const decision = params.get('odd') === 'bottom' ? bottomAsk : params.has('odd') ? oddAsk : params.has('order') ? orderAsk : params.has('scry') ? scryAsk : params.has('look') ? lookAsk : params.has('grave') ? graveAsk : params.has('counter') ? counterAsk : params.has('paying') ? payAsk : params.has('sheet') ? targetAsk : respond ? priorityAsk : fight ? blockAsk : {
    seq: 7, player: 0, kind: 'choose', min: 1, max: 1, prompt: 'Pay 2 energy?', source: gargoyle.id,
    options: [
      { index: 0, kind: 'trigger_cost_pay', label: 'Pay 2 energy', player: 0 },
      { index: 1, kind: 'trigger_cost_decline', label: "Don't pay", player: 0 },
    ],
  } as unknown as Decision;
  let stacked = $state(0);
  let board0 = $state.raw(ownPlayer.battlefield);
  Object.assign(window, {
    __lands: (name: string) => (board0 = [...board0, card({ name, types: `Basic Land — ${name}`, power: 0, toughness: 0 })]),
    __remove: (id: number) => (board0 = board0.filter((c) => c.id !== id)),
    __stack: (n: number) => (stacked = n),
    __tap: (id: number) => (board0 = board0.map((c) => (c.id === id ? { ...c, tapped: !c.tapped } : c))),
  });
  const live = $derived(landSet ? { ...view, players: [{ ...ownPlayer, battlefield: board0 }, oppPlayer], stack: Array.from({ length: stacked }, (_, i) => ({ ...trigger, id: 900 + i })) } : null);
  const shown = ask ? { ...view, ...(respond ? { active: 1 } : {}), decision, stack: params.has('counter') ? (params.has('trigger') ? [spell, altisaurTrigger] : [spell]) : fight ? [] : Array.from({ length: Number(params.get('stack') ?? 1) }, (_, i) => ({ ...trigger, id: 900 + i })) } : view;
  // No server behind the fixture: the prompt's own calls never answer.
  const posted: string[] = ((window as unknown as { __posted: string[] }).__posted = []);
  if (ask) window.fetch = async (input, init) => {
    if (/\/(art|cards)\//.test(String(input))) return realFetch(input, init);
    if (init?.method === 'POST') posted.push(`${String(input)} ${String(init.body ?? '')}`);
    return new Promise<Response>(() => {});
  };
  // Cards to cast from outside the hand, beside one in the graveyard that can't be.
  const away = [
    ['graveyard', card({ name: 'Think Twice', mana_cost: '{1}{U}', types: 'Instant' })],
    ['exile', card({ name: 'Dreamtide Whale', mana_cost: '{2}{U}', types: 'Creature — Whale' })],
    ['library', card({ name: 'Hexgold Slith', mana_cost: '{1}{W}', types: 'Artifact Creature — Phyrexian Slith' })],
  ] as const;
  const offHand = params.has('elsewhere') ? away.map(([zone, c]) => ({ zone, card: c })) : [];
  if (params.has('elsewhere')) {
    const dead = card({ name: 'Horrid Shadowspinner', mana_cost: '{1}{U}{B}', types: 'Creature — Horror' });
    Object.assign(ownPlayer, { graveyard: [dead, away[0][1]], graveyard_size: 2, exile: [away[1][1]], library_top: away[2][1] });
  }
  const awayOptions = params.has('elsewhere')
    ? ({ byObj: new Map(away.map(([, c], index) => [c.id, [{ index, kind: 'cast', label: `Cast ${c.name}`, obj: c.id, player: 0 }]])), byPlayer: new Map(), picked: [], tone: 'offered', elsewhere: new Map(away.map(([zone, c]) => [c.id, zone])), post: () => {} } as unknown as CardOptions)
    : null;
  const pile = params.get('pile');
  if (pile === 'graveyard' || pile === 'exile') pileOpener.open(0, pile, document.body, true);
  const ctx = { seat: 0, token: 'tok' };
  const seatState = new SeatPanelState('t1', 1, ctx, null, null);
  if (params.has('paying')) seatState.setNoManualMana(true);
  seatState.adoptView(ask ? decision : null);
  const options = params.has('counter')
    ? ({ byObj: optionsByObj(decision), byPlayer: optionsByPlayer(decision), picked: [], tone: 'initiative', targeting: overTargets(decision), post: (index) => seatState.click(index) } as CardOptions)
    : awayOptions ?? setUp;
  showAsking(ask ? decision : null);
  if (params.has('paused')) seatState.machinePaused = true;
</script>

{#snippet stackBox()}<FloatingStack inline view={shown} />{/snippet}
<div class="table rail-hidden" style="position:relative;width:100vw;height:100vh;background:#1c1915;overflow:hidden">
  <BoardStage
    view={live ?? shown}
    {seats}
    {options}
    seat={0}
    stops={{ yours: new Set(['main1', 'main2']), opponents: new Set(['end']) }}
    onToggle={() => {}}
    mulligan={false}
    controls={ask && decision !== bottomAsk ? { state: seatState, ctx, table: 't1', match: 1 } : null}
    controlsLive={ask}
    stack={respond || landSet ? stackBox : null}
  >
    {#snippet hand(fit)}
      <HandFan player={ownPlayer} {...fit} {options} {offHand} />
    {/snippet}
  </BoardStage>
  {#if respond && form.value === 'phone'}{@render stackBox()}{/if}
  {#if params.has('stack') || params.has('counter')}<FloatingStack inline={form.compact} view={shown} {options} viewerSeat={0} />{/if}
</div>
{#if params.get('odd') === 'zoom'}<ZoomCard card={odd[2]} onClose={() => {}} />{/if}
{#if decision === bottomAsk}<div style="position:fixed;inset:0;z-index:99;background:var(--felt)"><SeatPanel view={shown} {seats} ctx={{ seat: 0, token: 'fixture' }} table="fixture" match={1} state={seatState} /></div>
{:else if ask && !fight}<PromptDock view={shown} logic={seatState} seat={0} placement="table" />{/if}
{#if params.has('elsewhere')}<PileHost view={shown} {seats} {options} />{/if}
{#if blocks}<Arrows view={shown} {options} />{/if}
