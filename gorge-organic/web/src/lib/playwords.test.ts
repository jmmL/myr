import { describe, expect, it } from 'vitest';
import type { PotentialAction } from '../protocol';
import { inMenuOrder, needsRules, plannedOption, playWords, unpaidPlays, unpaidReason, type PlayOption } from './playwords';

const cast = (label: string, mode = '', alt = 0): PlayOption => ({ kind: 'cast', label, mode, alt_cost_index: alt, obj: 7 });
const ability = (label: string): PlayOption => ({ kind: 'ability', label, obj: 7 });
const text = (o: PlayOption, name: string, potential?: PotentialAction[], rules?: string) => playWords(o, name, potential, rules).text;

describe('playWords', () => {
  it('says Cast for a plain cast, however the server got there', () => {
    for (const mode of ['', 'mayplay', 'adventure_recast']) {
      expect(playWords(cast('Reef Worm (x)', mode), 'Reef Worm')).toEqual({ text: 'Cast Reef Worm', chip: 'Cast' });
    }
  });

  it('names a cast by the keyword on the card', () => {
    expect(playWords(cast('Burst Lightning (kicked)', 'kicked'), 'Burst Lightning')).toEqual({ text: 'Cast Burst Lightning with Kicker', chip: 'Kicker' });
    expect(text(cast('Nulldrifter (evoked)', 'evoked'), 'Nulldrifter')).toBe('Cast Nulldrifter with Evoke');
    expect(text(cast('Fangs of Kalonia (overloaded)', 'overloaded'), 'Fangs of Kalonia')).toBe('Cast Fangs of Kalonia with Overload');
  });

  it('tells two kickers apart by their costs, or by their order without the card text', () => {
    const name = 'Wastescape Battlemage';
    const rules = 'Kicker {G} and/or {1}{U}\nWhen you cast this spell, if it was kicked with its {G} kicker, exile target artifact.';
    expect(text(cast(`${name} (kicked1)`, 'kicked1'), name, [], rules)).toBe(`Cast ${name} with Kicker {G}`);
    expect(text(cast(`${name} (kicked2)`, 'kicked2'), name, [], rules)).toBe(`Cast ${name} with Kicker {1}{U}`);
    expect(text(cast(`${name} (kickedboth)`, 'kickedboth'), name, [], rules)).toBe(`Cast ${name} with Both Kickers`);
    expect(text(cast(`${name} (kicked2)`, 'kicked2'), name)).toBe(`Cast ${name} with Second Kicker`);
  });

  it('names the other half of a card by its own name', () => {
    const potential: PotentialAction[] = [
      { kind: 'cast', obj: 7, label: 'Cast Ondu Knotmaster' }, { kind: 'cast', obj: 7, mode: 'adventure_alt', label: 'Cast Throw a Line' },
    ];
    expect(playWords(cast('Ondu Knotmaster (adventure_alt)', 'adventure_alt'), 'Ondu Knotmaster', potential)).toEqual({ text: 'Cast Throw a Line', chip: 'Throw a Line' });
  });

  it('says what an alternative cost is when the card itself does', () => {
    const flare = "You may sacrifice a nontoken black creature rather than pay this spell's mana cost.\nEach opponent sacrifices a creature.";
    const o = cast('Flare of Malice (alternative cost)', '', 1);
    expect(text(o, 'Flare of Malice', [], flare)).toBe('Cast Flare of Malice: sacrifice a nontoken black creature');
    expect(text(o, 'Flare of Malice')).toBe('Cast Flare of Malice (alternative cost)');
  });

  it("keeps a second alternative cost, and another card's, apart from the card's own", () => {
    const own = "You may pay 1 life rather than pay this spell's mana cost.";
    expect(text(cast('A', '', 2), 'A', [], own)).toBe('Cast A (alternative cost 2)');
    expect(text(cast('A (mayplay)', 'mayplay', 1), 'A')).toBe('Cast A (alternative cost)');
  });

  it('names squad, replicate and multikicker, which the engine sends as kicked', () => {
    expect(text(cast('A (kicked)', 'kicked'), 'A', [], 'Flying\nSquad {2} (As an additional cost)')).toBe('Cast A with Squad');
  });

  it('names an emerge cast, which the engine sends under another word', () => {
    expect(text(cast('Twisted Riddlekeeper (mayflash)', 'mayflash'), 'Twisted Riddlekeeper', [], 'Emerge {5}{C}{U} (You may cast this)')).toBe('Cast Twisted Riddlekeeper with Emerge');
  });

  it('drops the card name before an ability and puts its mana in symbols', () => {
    expect(text(ability('Angel of the Ruins: Plainscycling 2'), 'Angel of the Ruins')).toBe('Plainscycling {2}');
    expect(text(ability('Perilous Landscape: Cycling U R W'), 'Perilous Landscape')).toBe('Cycling {U}{R}{W}');
    expect(text(ability('Fowl Strike: Reinforce 2—2 G'), 'Fowl Strike')).toBe('Reinforce 2 {2}{G}');
    expect(text(ability('Walking Ballista: Remove a +1/+1 counter: it deals 1 damage.'), 'Walking Ballista')).toBe('Remove a +1/+1 counter: it deals 1 damage.');
  });

  it('says Play for a land, once', () => {
    expect(text({ kind: 'play_land', label: 'Perilous Landscape' }, 'Perilous Landscape')).toBe('Play Perilous Landscape');
    expect(text({ kind: 'play_land', label: 'Play Boggart Bog', mode: 'modal_land' }, 'Boggart Trawler')).toBe('Play Boggart Bog');
  });

  it("keeps the server's label for a way it does not know", () => {
    expect(text(cast('Odd Card (squadded)', 'squadded'), 'Odd Card')).toBe('Odd Card (squadded)');
  });
});

it('needsRules asks for the printed text only where it names a play better', () => {
  expect(needsRules(cast('A', 'kicked1'))).toBe(true);
  expect(needsRules(cast('A', '', 1))).toBe(true);
  expect(needsRules(cast('A', 'evoked'))).toBe(false);
});

it('inMenuOrder lists the cast first, then the land, then the abilities', () => {
  expect(inMenuOrder([{ kind: 'ability' }, { kind: 'play_land' }, { kind: 'cast' }]).map((o) => o.kind)).toEqual(['cast', 'play_land', 'ability']);
});

describe('plannedOption', () => {
  const planned = (label: string) => plannedOption({ label, cast: { object: 7, face: 0, origin: 'hand' } });
  it('reads the way of a planned cast off its label', () => {
    expect(playWords(planned('Nulldrifter'), 'Nulldrifter').chip).toBe('Cast');
    expect(playWords(planned('Cast Nulldrifter'), 'Nulldrifter').chip).toBe('Cast');
    expect(playWords(planned('Nulldrifter (evoked)'), 'Nulldrifter')).toEqual({ text: 'Cast Nulldrifter with Evoke', chip: 'Evoke' });
    expect(planned('Flare of Malice (alternative cost)')).toMatchObject({ mode: '', alt_cost_index: 1 });
    expect(planned('Flare of Malice (alternative cost 2)').alt_cost_index).toBe(2);
  });
});

describe('ways that cannot be paid for', () => {
  const way = (more: Partial<PotentialAction>): PotentialAction => ({ kind: 'cast', obj: 7, payable: false, cost: '3 W W', ...more });
  it('takes only this card, and only a way whose cost is known to be the reason', () => {
    const list = [way({}), way({ obj: 8 }), way({ payable: undefined }), way({ cost: '' }), way({ cost: '', alt_cost_index: 1 })];
    expect(unpaidPlays(list, 7)).toEqual([list[0], list[4]]);
  });
  it('gives the reason in a few words', () => {
    expect(unpaidReason(way({ missing: '1' }))).toBe('{3}{W}{W} Needs 1 More Mana');
    expect(unpaidReason(way({ missing: '1 W/B', cost: '3 W/B' }))).toBe('{3}{W/B} Needs {1}{W/B} More');
    expect(unpaidReason(way({ cost: 'X G' }))).toBe("{X}{G} Can't Pay");
    expect(unpaidReason(way({ kind: 'ability', missing: '2' }))).toBe('Needs 2 More Mana');
    expect(unpaidReason(way({ cost: '', alt_cost_index: 1 }))).toBe("Can't Pay");
  });
});
