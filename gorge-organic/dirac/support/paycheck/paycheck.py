#!/usr/bin/env python3
"""Which plays are legal, and what may they cost? Worked out from the printed text, without gorge or dirac.

  paycheck.py make  OUT.json [N] [SEED]    positions for payprobe: random boards around cards with unusual costs
  paycheck.py selftest PROBES.json OUT.jsonl  spoils accepted lines and counts the ones the judge still accepts
  paycheck.py small OUT.json PART PARTS K [EXACT]   every board of 1 to K (or exactly EXACT) permanents from a list of
                                           mana sources, for every card with an unusual cost
  paycheck.py standing PAYPROBE [N] [K]    the standing test: N random boards of each set (3,000) and every small one (K = 1),
                                           judged on all cores against known.txt; fails on a fault that is not in it
  make and small deal Modern Horizons 3 boards, with --fdn Foundations boards
  paycheck.py judge PROBES.json OUT.jsonl  what payprobe (dirac/oracle/cmd/payprobe) reported, against the rules here

The cards below are written by hand from their printed text, never from the engines' card scripts. For each position the
judge lists every legal way to make each play (alternative and additional costs, kickers, X, sacrifices, exiled cards,
targets, life paid for Phyrexian mana, which sources make which mana) and checks dirac's menu for a trained bot:
  MISSING  a legal play, or a legal choice in it, that no line of dirac makes
  ILLEGAL  a line of dirac that no legal way explains: too little or too much paid, a wrong sacrifice, exile or target,
           or a change on the board that is no part of the payment; or two plays that pay for the same way (a kicked cast
           at the unkicked price), or one that the menu's own number for it says is another way (SAYS, ABILITIES)
  CRASH    the engine panics or stops on an answer it offered
  ASKED AGAIN  the engine poses another question, or panics, when a copy of the position is asked a second time
  DEAD PLAY  a play on the menu that no answers complete
  COSTLY   a legal line whose mana sacrificed a creature though a cheaper one, not its target, was there to sacrifice
  WASTE    a legal line that taps or sacrifices more mana sources than it needs
COSTLY and WASTE are legal, so only the others make the run fail. What is not judged is counted by name. Not looked at:
how damage is divided among targets, which of two chosen modes a target is for when it fits both (Kozilek's Command's two players), land drops, special actions, what a play does once it resolves, and whether power, tapped and summoning-sick are right.
A card in a position that is not written here stops the judge.
"""
import collections, concurrent.futures, contextlib, io, itertools, json, os, random, re, subprocess, sys, tempfile, types

W, U, B, R, G, C = range(6)
SYM = {s: i for i, s in enumerate("WUBRGC")}


# ---- cards ----------------------------------------------------------------------------------------------------------
class Card:
    def __init__(s, types, cost="", sub="", colors=None, nonbasic=False):
        s.types, s.sub, s.cost = set(types.split()), set(sub.split()), cost
        s.colors = {c for c in "WUBRG" if c in cost} if colors is None else set(colors)
        s.mv = sum(int(p) if p.isdigit() else 0 if p == "X" else 1 for p in cost.split())
        s.sources, s.specs = [], []


CARDS = {}


def card(name, types, cost="", sub="", colors=None):
    CARDS[name] = Card(types, cost, sub, colors)
    return CARDS[name]


class Src:
    """A mana ability: tap itself?, sacrifice itself?, sacrifice another matching permanent, pay energy; the
    pools it can make (a list, or a function of the position); the damage it deals its controller; the mana its own cost
    asks for; the plays its mana may be spent on, a function (spec, me)."""
    def __init__(s, makes, tap=True, sac=False, sac_other=None, energy=0, cond=None, hurts=0, fee=None, only=None):
        s.makes = makes if callable(makes) else [tuple(m) for m in makes]
        s.tap, s.sac, s.sac_other, s.energy, s.cond, s.hurts, s.fee, s.only = tap, sac, sac_other, energy, cond, hurts, fee, only

    def pools(s, pos): return [tuple(m) for m in s.makes(pos)] if callable(s.makes) else s.makes


ANY = "WUBRG"
for n, c in zip(("Plains", "Island", "Swamp", "Mountain", "Forest"), "WUBRG"):
    card(n, "Land Basic", sub=n).sources = [Src([c])]
card("Wastes", "Land Basic").sources = [Src(["C"])]
for n, cs in {"Jungle Hollow": "BG", "Rugged Highlands": "RG", "Swiftwater Cliffs": "UR", "Scoured Barrens": "WB"}.items():
    card(n, "Land").sources = [Src(list(cs))]
is_creature = lambda pos, x: "Creature" in x.types
card("Phyrexian Tower", "Land Legendary").sources = [Src(["C"]), Src(["BB"], sac_other=is_creature)]
card("Worn Powerstone", "Artifact", "3").sources = [Src(["CC"])]
card("Solar Transformer", "Artifact", "2").sources = [Src(["C"]), Src(list(ANY), energy=1)]
card("Fanatic of Rhonas", "Creature", "1 G", "Snake Druid").sources = [
    Src(["G"]), Src(["GGGG"], cond=lambda pos: any(is_creature(pos, y) and y.power >= 4 for y in pos.mine))]
card("Eldrazi Spawn Token", "Creature", sub="Eldrazi Spawn", colors="").sources = [Src(["C"], tap=False, sac=True)]
card("Treasure Token", "Artifact", sub="Treasure").sources = [Src(list(ANY), sac=True)]
card("Goblin Token", "Creature", sub="Goblin", colors="R")
card("Path of Annihilation", "Enchantment", "3 G", colors="")
for n, c in {"Pearl": "W", "Sapphire": "U", "Jet": "B", "Ruby": "R", "Emerald": "G"}.items():
    card(n + " Medallion", "Artifact", "2")
card("Barbarian Ring", "Land").sources = [Src(["R"], hurts=1)]
card("Spymaster's Vault", "Land").sources = [Src(["B"])]
# plain bodies and graveyard cards
for n, c, sub in (("Grizzly Bears", "1 G", "Bear"), ("Hill Giant", "3 R", "Giant"), ("Vampire Nighthawk", "1 B B", "Vampire Shaman"),
                  ("Serra Angel", "3 W W", "Angel"), ("Wind Drake", "2 U", "Drake"), ("Savannah Lions", "W", "Cat"), ("Craw Wurm", "4 G G", "Wurm")):
    card(n, "Creature", c, sub)
card("Ornithopter", "Artifact Creature", "0", "Thopter")
card("Lightning Bolt", "Instant", "R")
card("Divination", "Sorcery", "2 U")
card("Pacifism", "Enchantment", "1 W", "Aura")
card("Short Sword", "Artifact", "1", "Equipment")


# ---- plays ----------------------------------------------------------------------------------------------------------
class Spec:
    """One way to make a play. cost: printed mana. comps: other parts of the cost, each a function (pos, me) -> list of
    options, an option being a dict of what it moves and pays (sac, exile, discard, life, energy, less). targets: a
    function (pos, me, option) -> the legal single targets, or None for a play without one that this file judges. one_play:
    the same word on ways that are one play on the menu, their prices told apart inside it. aims: for modes and for more than one target, see choose() and upto(). target_tapped: the target is a creature of mine that was tapped for mana first (CR 605.3a)."""
    def __init__(s, name, cost, zone="hand", kind="cast", instant=False, comps=(), targets=None, reduce=None, improvise=False,
                 affinity=False, tap_self=False, to="stack", aims=None, spell=True, less=None, one_play=None, target_tapped=False):
        s.name, s.cost, s.zone, s.kind, s.instant, s.comps, s.targets = name, cost, zone, kind, instant, list(comps), targets
        s.reduce, s.improvise, s.affinity, s.tap_self, s.to, s.aims, s.spell, s.less = reduce, improvise, affinity, tap_self, to, aims, spell, less
        s.one_play, s.target_tapped = one_play or id(s), target_tapped


def play(name, *specs):
    CARDS[name].specs += specs


def opt(**k): return {"key": "", "sac": (), "exile": (), "discard": (), "tap": (), "life": 0, "energy": 0, "less": 0, "extra": "", "x": 0, "ret": False, "bounce": (), **k}


def sac(pred, n=1, other=False, emerge=False):
    def f(pos, me):
        xs = [x for x in pos.mine if pred(pos, x) and not (other and x.ref == me.ref)]
        return [opt(key="sacrifice " + "+".join(map(str, sorted(x.ref for x in c))), sac=tuple(sorted(x.ref for x in c)), less=sum(x.mv for x in c) if emerge else 0)
                for c in itertools.combinations(xs, n)]
    return f


def discard(test):
    return lambda pos, me: [opt(key=f"discard {x.ref}", discard=(x.ref,)) for x in pos.hand if x.ref != me.ref and test(x)]


def exile_hand(color):
    return lambda pos, me: [opt(key=f"exile {x.ref}", exile=(x.ref,)) for x in pos.hand if x.ref != me.ref and color in x.colors]


def exile_grave(test, exact=None):
    def f(pos, me):
        xs = [x for x in pos.grave if x.ref != me.ref]
        ns = [exact] if exact else range(1, len(xs) + 1)
        return [opt(key="exile " + "+".join(str(x.ref) for x in c), exile=tuple(sorted(x.ref for x in c))) for n in ns for c in itertools.combinations(xs, n) if test(c)]
    return f


def crew(n):
    def f(pos, me):
        xs = [x for x in pos.mine if "Creature" in x.types and not x.tapped and x.ref != me.ref]
        return [opt(key="tap " + "+".join(str(x.ref) for x in c), tap=tuple(x.ref for x in c)) for k in range(1, len(xs) + 1) for c in itertools.combinations(xs, k) if sum(x.power for x in c) >= n]
    return f


class Aim(tuple):
    """What a play is aimed at, where that is more than one target: (its modes by their place on the card, or None; its targets, sorted)."""


one = lambda xs: [(str(x),) for x in xs]
upto = lambda xs, n, least=0: [tuple(map(str, c)) for k in range(least, min(n, len(xs)) + 1) for c in itertools.combinations(xs, k)]
aim = lambda modes, targets: Aim((modes, tuple(sorted(targets))))


class Aims:
    """f(pos, me, choice, gone) -> the legal Aims. on_cast: they are those of the card's "when you cast this spell" abilities, chosen
    after the costs are paid (CR 603.3), so never something in gone, and without any the spell is still cast (CR 603.3d)."""
    def __init__(s, f, on_cast=False): s.f, s.on_cast = f, on_cast

    def __call__(s, pos, me, o, gone=()):
        got = list(dict.fromkeys(s.f(pos, me, o, set(gone) if s.on_cast else set())))
        return got or [aim(None, ())] * s.on_cast


def plain(f, **k): return Aims(lambda *a: [aim(None, t) for t in f(*a)], **k)


def choose(n, *modes, **k):
    """n(choice) different modes; modes: each a function like Aims' that lists the sets of targets it can have (CR 700.2)."""
    def f(pos, me, o, gone):
        lists = [m(pos, me, o, gone) for m in modes]
        return [aim(c, sum(ts, ())) for c in itertools.combinations(range(len(modes)), n(o)) for ts in itertools.product(*(lists[i] for i in c))]
    return Aims(f, **k)


def of_field(*types, mine=None):
    return lambda pos, me, o, gone: [x.ref for x in pos.field if (not types or x.types & set(types)) and x.ref not in gone and (mine is None or (x.ctrl == pos.seat) == mine)]


def a_target(f): return lambda *a: one(f(*a))


a_player = lambda *a: one(("p0", "p1"))
kicked = lambda o: "kicked" in o["key"]


# abilities that are not written here: a position with the card in that zone stops the judge
UNWRITTEN = {("Fanatic of Rhonas", "graveyard"): "eternalize", ("Furnace Hellkite", "battlefield"): "{R}: +1/+0", ("Primal Prayers", "battlefield"): "{E} for spells"}
KINDS = {"Artifact", "Battle", "Creature", "Enchantment", "Instant", "Kindred", "Land", "Planeswalker", "Sorcery"}
pay_life = lambda n: lambda pos, me: [opt(life=n)] if pos.life >= n else []
life_x = lambda pos, me: [opt(key=f"X={n}", life=n) for n in range(0, pos.life + 1)]
pay_energy = lambda n: lambda pos, me: [opt(energy=n)] if pos.energy >= n else []


def kicker(*costs):
    """Each kicker once or not at all."""
    return lambda pos, me: [opt(key="kicked " + ",".join(c) if c else "", extra=" ".join(c)) for n in range(len(costs) + 1) for c in itertools.combinations(costs, n)]


def times_energy(n): return lambda pos, me: [opt(key=f"x{k}", energy=n * k) for k in range(pos.energy // n + 1)]


def x_mana(pos, me): return [opt(key=f"X={n}", x=n) for n in range(0, 26)]


creatures = lambda pos, me, o: [x.ref for x in pos.field if "Creature" in x.types]
my_creatures = lambda pos, me, o: [x.ref for x in pos.mine if "Creature" in x.types]
players = lambda pos, me, o: ["p0", "p1"]
opponent = lambda pos, me, o: [f"p{1 - pos.seat}"]
nonland = lambda pos, me, o: [x.ref for x in pos.field if "Land" not in x.types]
any_target = lambda pos, me, o: creatures(pos, me, o) + ["p0", "p1"]
art_or_creature = lambda pos, x: bool(x.types & {"Artifact", "Creature"})
artifact = lambda pos, x: "Artifact" in x.types
nontoken = lambda color: lambda pos, x: "Creature" in x.types and not x.token and color in x.colors


def spell(name, types, cost, sub="", colors=None, **k):
    """A card with its plain cast; its other ways are added with play()."""
    c = card(name, types, cost, sub, colors)
    c.specs.append(Spec("cast", cost, instant="Instant" in types or k.pop("flash", False), **k))


for n in ("Grizzly Bears", "Hill Giant", "Vampire Nighthawk", "Serra Angel", "Wind Drake", "Savannah Lions", "Craw Wurm", "Ornithopter", "Short Sword",
          "Worn Powerstone", "Solar Transformer", "Fanatic of Rhonas", *(m + " Medallion" for m in ("Pearl", "Sapphire", "Jet", "Ruby", "Emerald"))):
    play(n, Spec("cast", CARDS[n].cost))
play("Pacifism", Spec("cast", "1 W", targets=creatures))

play("Short Sword", Spec("equip {1}", "1", zone="battlefield", kind="activate", to="battlefield", targets=my_creatures, spell=False))
spell("Dismember", "Instant", "1 B/P B/P", colors="B", targets=creatures)
for n, t, c, col in (("Flare of Malice", "Instant", "2 B B", "B"), ("Flare of Cultivation", "Sorcery", "1 G G", "G"), ("Flare of Fortitude", "Instant", "2 W W", "W")):
    spell(n, t, c)
    play(n, Spec("sacrifice a nontoken creature instead", "0", instant=t == "Instant", comps=[sac(nontoken(col))]))
for n, c, col, fl in (("Fury", "3 R R", "R", False), ("Solitude", "3 W W", "W", True), ("Subtlety", "2 U U", "U", True), ("Grief", "2 B B", "B", False), ("Endurance", "1 G G", "G", True)):
    spell(n, "Creature", c, "Elemental Incarnation", flash=fl)
    play(n, Spec("evoke", "0", instant=fl, comps=[exile_hand(col)]))
spell("Crabomination", "Creature", "4 B B", "Crab Demon")
play("Crabomination", Spec("emerge from artifact", "5 B B", comps=[sac(artifact, emerge=True)]))
two_permanents = plain(lambda *a: upto(of_field()(*a), 2), on_cast=True)
spell("Twisted Riddlekeeper", "Creature", "8", "Eldrazi Sphinx", aims=two_permanents)
play("Twisted Riddlekeeper", Spec("emerge", "5 C U", comps=[sac(is_creature, emerge=True)], aims=two_permanents))
spell("Kappa Cannoneer", "Artifact Creature", "5 U", "Turtle Warrior", improvise=True)
spell("Nethergoyf", "Creature", "B", "Lhurgoyf")
play("Nethergoyf", Spec("escape", "2 B", zone="graveyard", comps=[exile_grave(lambda xs: len(set().union(*(x.types for x in xs)) & KINDS) >= 4)]))
spell("Phlage, Titan of Fire's Fury", "Creature Legendary", "1 R W", "Elder Giant")
play("Phlage, Titan of Fire's Fury", Spec("escape", "R R W W", zone="graveyard", comps=[exile_grave(lambda xs: True, exact=5)]))
spell("Eviscerator's Insight", "Instant", "1 B", comps=[sac(art_or_creature)])
play("Eviscerator's Insight", Spec("flashback", "4 B", zone="graveyard", instant=True, comps=[sac(art_or_creature)]))
spell("Lethal Throwdown", "Sorcery", "B", comps=[sac(is_creature)], targets=creatures)
spell("Toxic Deluge", "Sorcery", "2 B", comps=[life_x])
spell("Deep Analysis", "Sorcery", "3 U", targets=players)
play("Deep Analysis", Spec("flashback", "1 U", zone="graveyard", comps=[pay_life(3)], targets=players))
cheap_dead = lambda pos, me, o: [x.ref for x in pos.grave if x.mv <= 3 and not x.types & {"Instant", "Sorcery"}]
spell("Sevinne's Reclamation", "Sorcery", "2 W", targets=cheap_dead)
play("Sevinne's Reclamation", Spec("flashback", "4 W", zone="graveyard", targets=cheap_dead))
spell("Voidpouncer", "Creature", "1 R", "Eldrazi", colors="", comps=[kicker("2 C")])
small = lambda pos, me, o: [x.ref for x in pos.field if "Creature" in x.types and (o["key"] or x.mv <= 3)]
spell("Expel the Unworthy", "Sorcery", "1 W", comps=[kicker("2 W")], targets=small)
spell("Wastescape Battlemage", "Creature", "1 C", "Eldrazi Wizard", comps=[kicker("G", "1 U")], aims=plain(on_cast=True, f=lambda pos, me, o, gone: [
    a + b for a in ("G" in o["extra"].split() and one(of_field("Artifact", "Enchantment", mine=False)(pos, me, o, gone)) or [()])
    for b in ("U" in o["extra"].split() and one(of_field("Creature", mine=False)(pos, me, o, gone)) or [()])]))
spell("Sowing Mycospawn", "Creature", "3 G", "Eldrazi Fungus", colors="", comps=[kicker("1 C")],
      aims=plain(lambda pos, me, o, gone: one(of_field("Land")(pos, me, o, gone)) if kicked(o) else [()], on_cast=True))
spell("Reiterating Bolt", "Sorcery", "1 R", comps=[times_energy(3)], targets=creatures)
spell("Nulldrifter", "Creature", "7", "Eldrazi Elemental")
play("Nulldrifter", Spec("evoke", "2 U"))
spell("Frogmyr Enforcer", "Artifact Creature", "7", "Frog Myr", affinity=True)
play("Frogmyr Enforcer", Spec("prototype", "3 R", affinity=True, reduce="R"))
spell("Refurbished Familiar", "Artifact Creature", "3 B", "Zombie Rat", affinity=True)
spell("Furnace Hellkite", "Artifact Creature", "5 R R", "Dragon", affinity=True)
spell("Imskir Iron-Eater", "Creature Legendary", "6 B R", "Demon", affinity=True)
play("Imskir Iron-Eater", Spec("{3}{R}, sacrifice an artifact", "3 R", zone="battlefield", kind="activate", instant=True, to="battlefield", comps=[sac(artifact)], targets=any_target, spell=False))
evidence = exile_grave(lambda xs: sum(x.mv for x in xs) >= 6)
spell("Detective's Phoenix", "Enchantment Creature", "2 R", "Phoenix")
play("Detective's Phoenix", *(Spec("bestow from " + z, "R", zone=z, comps=[evidence], targets=creatures) for z in ("hand", "graveyard")))
for n, c, b, s in (("Nyxborn Unicorn", "1 W", "3 W", "Unicorn"), ("Indebted Spirit", "W", "2 W", "Spirit"), ("Triton Wavebreaker", "U", "1 U", "Merfolk Wizard"), ("Trickster's Elk", "2 G", "1 G", "Elk")):
    spell(n, "Enchantment Creature", c, s)
    play(n, Spec("bestow", b, targets=creatures))
spell("Nyxborn Hydra", "Enchantment Creature", "X G", "Hydra", comps=[x_mana])
play("Nyxborn Hydra", Spec("bestow", "X G G", comps=[x_mana], targets=creatures))
for n, c in (("Sheltering Landscape", "R G W"), ("Bountiful Landscape", "G U R"), ("Twisted Landscape", "B R G")):
    card(n, "Land").sources = [Src(["C"])]
    play(n, Spec("cycling", c, kind="activate", instant=True, to="graveyard", spell=False),
         Spec("{T}, sacrifice: search", "0", zone="battlefield", kind="activate", instant=True, tap_self=True, to="graveyard", spell=False))
spell("Eldrazi Ravager", "Creature", "5 C", "Eldrazi")
play("Eldrazi Ravager", Spec("cycling", "2", kind="activate", instant=True, to="graveyard", spell=False),
     Spec("sacrifice two Eldrazi: return", "0", zone="graveyard", kind="activate", instant=True, to="graveyard", comps=[sac(lambda pos, x: "Eldrazi" in x.sub, 2)], spell=False))


def nightmare(pos, me):
    return [opt(key=f"X={x} " + o["key"], energy=x, sac=o["sac"], ret=True, x=x) for x in range(pos.energy + 1) for o in sac(is_creature)(pos, me)]


spell("Chthonian Nightmare", "Enchantment", "1 B")
play("Chthonian Nightmare", Spec("pay X energy, sacrifice, return it", "0", zone="battlefield", kind="activate", to="hand", comps=[nightmare],
                                 targets=lambda pos, me, o: [x.ref for x in pos.grave if "Creature" in x.types and x.mv == o["x"]], spell=False))
spell("Warren Soultrader", "Creature", "2 B", "Zombie Goblin Wizard")
play("Warren Soultrader", Spec("pay 1 life, sacrifice another creature", "0", zone="battlefield", kind="activate", instant=True, to="battlefield",
                               comps=[pay_life(1), sac(is_creature, other=True)], spell=False))
card("Dreadmobile", "Artifact", "2 B", "Vehicle").specs = [Spec("cast", "2 B"), Spec("{1}, sacrifice another", "1", zone="battlefield", kind="activate", instant=True, to="battlefield", comps=[sac(art_or_creature, other=True)], spell=False),
    Spec("crew 1", "0", zone="battlefield", kind="activate", instant=True, to="battlefield", comps=[crew(1)], spell=False)]
spell("K'rrik, Son of Yawgmoth", "Creature Legendary", "4 B/P B/P B/P", "Phyrexian Horror Minion", colors="B")
spell("Fangs of Kalonia", "Sorcery", "1 G", targets=my_creatures)
play("Fangs of Kalonia", Spec("overload", "4 G G"))
spell("Etherium Pteramander", "Artifact Creature", "B", "Salamander Drake")
play("Etherium Pteramander", Spec("adapt", "6 B", zone="battlefield", kind="activate", instant=True, to="battlefield", spell=False,
                                  comps=[lambda pos, me: [opt(less=sum("Artifact" in x.types for x in pos.mine if x.ref != me.ref))]]))
spell("Primal Prayers", "Enchantment", "2 G G")
spell("Orim's Chant", "Instant", "W", comps=[kicker("W")], targets=players)
spell("Abstruse Appropriation", "Instant", "2 W B", colors="", targets=nonland)
spell("Spawn-Gang Commander", "Creature", "3 R R", "Eldrazi Goblin", colors="")
play("Spawn-Gang Commander", Spec("{1}{C}, sacrifice an Eldrazi", "1 C", zone="battlefield", kind="activate", instant=True, to="battlefield",
                                  comps=[sac(lambda pos, x: "Eldrazi" in x.sub)], targets=any_target, spell=False))
spell("Breya, Etherium Shaper", "Artifact Creature Legendary", "W U B R", "Human")
play("Breya, Etherium Shaper", Spec("{2}, sacrifice two artifacts", "2", zone="battlefield", kind="activate", instant=True, to="battlefield", comps=[sac(artifact, 2)], spell=False,
                                    aims=choose(lambda o: 1, lambda *a: a_player() + one(of_field("Planeswalker")(*a)), a_target(of_field("Creature")), lambda *a: [()])))
spell("Wight of the Reliquary", "Creature", "B G", "Zombie Knight")
play("Wight of the Reliquary", Spec("{T}, sacrifice another creature", "0", zone="battlefield", kind="activate", instant=True, tap_self=True, to="battlefield", comps=[sac(is_creature, other=True)], spell=False))
spell("Sylvan Safekeeper", "Creature", "G", "Human Wizard")
play("Sylvan Safekeeper", Spec("sacrifice a land", "0", zone="battlefield", kind="activate", instant=True, to="battlefield", comps=[sac(lambda pos, x: "Land" in x.types)], targets=my_creatures, spell=False))
CARDS["Path of Annihilation"].specs.append(Spec("cast", "3 G"))
spell("Propagator Drone", "Creature", "1 G", "Eldrazi Drone", colors="")
play("Propagator Drone", Spec("{3}{G}: a Spawn", "3 G", zone="battlefield", kind="activate", instant=True, to="battlefield", spell=False))


# ---- the rest of Modern Horizons 3's unusual costs ------------------------------------------------------------------
def ability(name, way, cost, *comps, instant=True, tap=False, dies=False, zone="battlefield", to=None, **k):
    play(name, Spec(way, cost, zone=zone, kind="activate", instant=instant, tap_self=tap, comps=comps, spell=False,
                    to=to or ("graveyard" if dies or zone != "battlefield" else "battlefield"), **k))


def cycling(name, cost, way="cycling"): ability(name, way, cost, zone="hand")


def adapt(name, cost): ability(name, "adapt", cost)


def equip(name, cost, *comps): ability(name, "equip", cost, *comps, instant=False, targets=my_creatures)


def bounce(pred):
    return lambda pos, me: [opt(key=f"return {x.ref}", bounce=(x.ref,)) for x in pos.mine if pred(pos, x)]


def tap_others(n):
    """Tap n untapped creatures: no {T}, so summoning-sick ones too (CR 302.6)."""
    return lambda pos, me: [opt(key="tap " + "+".join(str(x.ref) for x in c), tap=tuple(x.ref for x in c))
                            for c in itertools.combinations([x for x in pos.mine if "Creature" in x.types and not x.tapped and x.ref != me.ref], n)]


def when(test): return lambda pos, me: [opt()] if test(pos) else []


def escalate(cost, modes):
    """A mode more for each time the cost is paid."""
    return lambda pos, me: [opt(key=f"{n + 1} modes", extra=" ".join([cost] * n)) for n in range(modes)]


devoid = {"colors": ""}
# mana
for n, c in {"Snow-Covered Wastes": "C", "Nesting Grounds": "C", "Deserted Temple": "C", "Ugin's Labyrinth": "C", "Urza's Cave": "C", "Monumental Henge": "W",
             "Shifting Woodland": "G", "Archway of Innovation": "U"}.items():
    card(n, "Land").sources = [Src([c])]
card("Cephalid Coliseum", "Land").sources = [Src(["U"], hurts=1)]
card("Arena of Glory", "Land").sources = [Src(["R"]), Src(["RR"], fee="R")]
spell("Nightshade Dryad", "Creature", "1 G", "Dryad")
CARDS["Nightshade Dryad"].sources = [Src(["C"]), Src(list(ANY))]
spell("Snapping Voidcraw", "Creature", "1 G U", "Eldrazi Turtle", **devoid)
CARDS["Snapping Voidcraw"].sources = [Src(["CC"])]
spell("Cursed Mirror", "Artifact", "2 R")
CARDS["Cursed Mirror"].sources = [Src(["R"])]
spell("Priest of Titania", "Creature", "1 G", "Elf Druid")
CARDS["Priest of Titania"].sources = [Src(lambda pos: ["G" * sum("Elf" in x.sub for x in pos.field)])]
spell("Bloom Tender", "Creature", "1 G", "Elf Druid")
CARDS["Bloom Tender"].sources = [Src(lambda pos: ["".join(c for c in ANY if any(c in x.colors for x in pos.mine))])]
spell("Sage of the Unknowable", "Creature", "1 U", "Human Wizard")
CARDS["Sage of the Unknowable"].sources = [Src(["C"], only=lambda spec, me: not spec.spell or not me.colors and "prototype" not in spec.name)]  # a prototyped spell has the colour of its prototype cost (CR 719.3b)
# what makes spells cheaper or dearer (Charitable Levy: prices)
spell("It That Heralds the End", "Creature", "1 C", "Eldrazi Drone")
spell("Golden-Tail Trainer", "Creature", "1 G W", "Fox Samurai")
spell("Ral, Monsoon Mage", "Creature Legendary", "1 R", "Human Wizard")
spell("Pearl-Ear, Imperial Advisor", "Creature Legendary", "1 W W", "Fox Advisor")
spell("Charitable Levy", "Enchantment", "1 W")
REDUCERS = {  # x: the permanent; X: what was chosen for it (CR 202.3e)
    "It That Heralds the End": lambda pos, me, x, spec, X: int(not me.colors and me.mv + X * spec.cost.split().count("X") >= 7 and not spec.reduce),
    "Golden-Tail Trainer": lambda pos, me, x, spec, X: x.power if spec.name.startswith("bestow") or me.sub & {"Aura", "Equipment"} else 0,
    "Ral, Monsoon Mage": lambda pos, me, x, spec, X: int(bool(me.types & {"Instant", "Sorcery"})),
    "Pearl-Ear, Imperial Advisor": lambda pos, me, x, spec, X: sum("Aura" in y.sub for y in pos.mine) if "Enchantment" in me.types else 0,
}
spell("Ghostfire Slice", "Instant", "2 R", targets=any_target, less=lambda pos: 2 * any(len(x.colors) > 1 for x in pos.theirs), **devoid)
spell("Deem Inferior", "Sorcery", "3 U", targets=nonland)
# hybrid symbols
spell("Drowner of Truth", "Creature", "5 G/U G/U", "Eldrazi", **devoid)
spell("Legion Leadership", "Instant", "1 R/W", targets=creatures)
spell("Suppression Ray", "Sorcery", "3 W/U W/U", targets=players)
spell("Strength of the Harvest", "Enchantment", "2 G/W", "Aura", targets=creatures)
spell("Glasswing Grace", "Enchantment", "3 W/B W/B", "Aura", targets=creatures)
spell("Stump Stomp", "Sorcery", "1 R/G", aims=plain(lambda *a: [x + y for x in one(of_field("Creature", mine=True)(*a)) for y in one(of_field("Creature", "Planeswalker", mine=False)(*a))]))
spell("Revitalizing Repast", "Instant", "B/G", targets=creatures)
spell("Bloodsoaked Insight", "Sorcery", "5 B/R B/R", targets=opponent)
spell("Rush of Inspiration", "Instant", "1 U/R U/R")
spell("Waterlogged Teachings", "Instant", "3 U/B")
spell("Omo, Queen of Vesuva", "Creature Legendary", "2 G/U", "Shapeshifter Noble")
spell("Ulalek, Fused Atrocity", "Creature Legendary", "C/W C/U C/B C/R C/G", "Eldrazi", **devoid)
# modes, copies and kickers
spell("Collective Resistance", "Instant", "1 G", comps=[escalate("G", 3)],
      aims=choose(lambda o: int(o["key"][0]), a_target(of_field("Artifact")), a_target(of_field("Enchantment")), a_target(of_field("Creature"))))
spell("Gravedig", "Sorcery", "1 B", comps=[lambda pos, me: [opt(), opt(key="entwined", extra="2")]],
      aims=choose(lambda o: 2 if o["key"] else 1, a_player, lambda pos, me, o, gone: one(x.ref for x in pos.grave if "Creature" in x.types)))
spell("Depth Defiler", "Creature", "3 U U", "Eldrazi", comps=[kicker("C")], aims=choose(lambda o: 1 + kicked(o), a_target(of_field("Creature")), a_player, on_cast=True), **devoid)
spell("Wrath of the Skies", "Sorcery", "X W W", comps=[x_mana])
spell("Kozilek's Command", "Instant Kindred", "X C C", "Eldrazi", comps=[x_mana], aims=choose(
    lambda o: 2, a_player, a_player, lambda pos, me, o, gone: one(x.ref for x in pos.field if "Creature" in x.types and x.mv <= o["x"]),
    lambda pos, me, o, gone: upto([x.ref for x in pos.all.values() if x.zone == "graveyard"], o["x"])))
spell("Decree of Justice", "Sorcery", "X X 2 W W", comps=[x_mana])
cycling("Decree of Justice", "2 W")
spell("Wildwood Scourge", "Creature", "X G", "Hydra", comps=[x_mana])
spell("Goblin Negotiation", "Sorcery", "X R R", comps=[x_mana], targets=creatures)
# lands
for n, c in (("Perilous Landscape", "U R W"), ("Tranquil Landscape", "G W U"), ("Shattered Landscape", "R W B"), ("Seething Landscape", "U B R"),
             ("Contaminated Landscape", "W U B"), ("Foreboding Landscape", "B G U"), ("Deceptive Landscape", "W B G")):
    card(n, "Land").sources = [Src(["C"])]
    cycling(n, c)
    ability(n, "{T}, sacrifice: search", "0", tap=True, dies=True)
for n in ("Wooded Foothills", "Flooded Strand", "Windswept Heath", "Polluted Delta", "Bloodstained Mire"):
    card(n, "Land")
    ability(n, "fetch", "0", pay_life(1), tap=True, dies=True)
ability("Cephalid Coliseum", "threshold: draw three", "U", when(lambda pos: len(pos.grave) >= 7), tap=True, dies=True, targets=players)
ability("Urza's Cave", "{3}, {T}, sacrifice: search", "3", tap=True, dies=True)
ability("Monumental Henge", "{2}{W}{W}, {T}", "2 W W", tap=True)
ability("Shifting Woodland", "delirium: copy", "2 G G", when(lambda pos: len(set().union(*(x.types for x in pos.grave)) & KINDS) >= 4),
        targets=lambda pos, me, o: [x.ref for x in pos.grave if not x.types & {"Instant", "Sorcery"}])
ability("Archway of Innovation", "{U}, {T}: improvise", "U", tap=True)
ability("Deserted Temple", "{1}, {T}: untap a land", "1", tap=True, targets=lambda pos, me, o: [x.ref for x in pos.field if "Land" in x.types])
UNWRITTEN["Nesting Grounds", "battlefield"] = "{1}, {T}: move a counter"
UNWRITTEN["Ugin's Labyrinth", "battlefield"] = "{T}: return the exiled card"
# cycling, reinforce and the graveyard
for n, c, t, sub, cy in (("Warped Tusker", "7", "Creature", "Eldrazi Boar Beast", "2 G"), ("Drownyard Lurker", "7", "Creature", "Eldrazi Trilobite", "2 U"),
                         ("Angel of the Ruins", "5 W W", "Artifact Creature", "Angel", "2")):
    spell(n, t, c, sub)
    cycling(n, cy)
FLIERS = {"Angel of the Ruins", "Detective's Phoenix", "Etherium Pteramander", "Furnace Hellkite", "Herigast, Erupting Nullkite", "Nulldrifter",
          "Ornithopter", "Refurbished Familiar", "Serra Angel", "Shilgengar, Sire of Famine", "Subtlety", "Twisted Riddlekeeper",
          "Vampire Nighthawk", "Wind Drake"}
spell("Jolted Awake", "Sorcery", "W", aims=plain(lambda pos, me, o, gone: upto([x.ref for x in pos.grave if x.types & {"Artifact", "Creature"}], 1)))
cycling("Jolted Awake", "2")
spell("Fowl Strike", "Instant", "1 G", targets=lambda pos, me, o: [x.ref for x in pos.field if x.name in FLIERS])
ability("Fowl Strike", "reinforce", "2 G", zone="hand", targets=creatures)
spell("Wither and Bloom", "Instant", "1 B", targets=creatures)
ability("Wither and Bloom", "{1}{B}, exile it: a counter", "1 B", zone="graveyard", to="exile", instant=False, targets=my_creatures)
spell("Retrofitted Transmogrant", "Artifact Creature", "B", "Zombie")
ability("Retrofitted Transmogrant", "{3}{B}: return", "3 B", zone="graveyard")
spell("Molten Gatekeeper", "Artifact Creature", "2 R", "Golem")
ability("Molten Gatekeeper", "unearth", "R", zone="graveyard", instant=False)
# adapt, outlast, equip
for n, c, a, sub in (("Basking Broodscale", "1 G", "1 G", "Eldrazi Lizard"), ("Evolution Witness", "2 G", "1 G", "Elf Shaman Mutant"), ("Temperamental Oozewagg", "3 G", "2 G", "Ooze Brushwagg"),
                     ("Dreamdrinker Vampire", "1 B", "1 B", "Vampire"), ("Fetid Gargantua", "4 B", "2 B", "Horror"), ("Expanding Ooze", "1 B G", "B G", "Ooze"),
                     ("Hydra Trainer", "1 G", "2 G", "Human Warrior"), ("Cursed Wombat", "B G", "2 B G", "Nightmare Wombat"), ("Emperor of Bones", "1 B", "1 B", "Skeleton Noble")):
    spell(n, "Creature", c, sub, colors="" if "Eldrazi" in sub else None)
    adapt(n, a)
spell("Envoy of the Ancestors", "Creature", "2 W", "Human Cleric")
ability("Envoy of the Ancestors", "outlast", "W", tap=True, instant=False)
for n, c, e in (("Mandibular Kite", "W", "3 W"), ("Colossal Dreadmask", "4 G G", "3 G G"), ("Drossclaw", "1 B", "2"), ("Cranial Ram", "B R", "2"), ("Meteoric Mace", "4 R R", "4")):
    spell(n, "Artifact", c, "Equipment")
    equip(n, e)
spell("Inventor's Axe", "Artifact", "R", "Equipment", flash=True)
equip("Inventor's Axe", "0", pay_energy(2))
# mana, {T} and sacrifices
ability("Snapping Voidcraw", "{3}{C}, {T}: draw", "3 C", tap=True)
spell("Idol of False Gods", "Artifact Kindred", "2", "Eldrazi")
ability("Idol of False Gods", "{1}{C}, {T}: a Spawn", "1 C", tap=True)
spell("Kami of Jealous Thirst", "Creature", "2 B", "Spirit")
ability("Kami of Jealous Thirst", "{4}{B}: drain", "4 B")
spell("Sarpadian Simulacrum", "Artifact Creature", "R", "Goblin")
ability("Sarpadian Simulacrum", "{3}{R}, sacrifice it", "3 R", dies=True, targets=creatures)
spell("Distinguished Conjurer", "Creature", "1 W", "Human Wizard")
ability("Distinguished Conjurer", "{4}{W}, {T}: blink", "4 W", tap=True, targets=lambda pos, me, o: [r for r in my_creatures(pos, me, o) if r != me.ref])
spell("Genku, Future Shaper", "Creature Legendary", "2 W U", "Moonfolk Wizard")
ability("Genku, Future Shaper", "{3}{W}{U}: counters", "3 W U")
spell("Azlask, the Swelling Scourge", "Creature Legendary", "3", "Eldrazi")
ability("Azlask, the Swelling Scourge", "{W}{U}{B}{R}{G}", "W U B R G")
spell("Quest for the Necropolis", "Enchantment", "B")
ability("Quest for the Necropolis", "{5}{B}, sacrifice it", "5 B", dies=True, instant=False, targets=lambda pos, me, o: [x.ref for x in pos.all.values() if x.zone == "graveyard" and "Creature" in x.types])
spell("Vexing Bauble", "Artifact", "1")
ability("Vexing Bauble", "{1}, {T}, sacrifice it", "1", tap=True, dies=True)
spell("Utter Insignificance", "Enchantment", "1 U", "Aura", flash=True, targets=creatures)
UNWRITTEN["Utter Insignificance", "battlefield"] = "{2}{C}: exile the creature"
spell("Mogg Mob", "Creature", "R R R", "Goblin")
ability("Mogg Mob", "sacrifice it: 3 damage", "0", dies=True, aims=plain(lambda pos, me, o, gone: upto(any_target(pos, me, o), 3, least=1)))
spell("Shilgengar, Sire of Famine", "Creature Legendary", "3 B B", "Elder Demon")
ability("Shilgengar, Sire of Famine", "sacrifice another creature", "0", sac(is_creature, other=True))
spell("Psychic Frog", "Creature", "U B", "Frog")
ability("Psychic Frog", "discard a card", "0", discard(lambda x: True))
ability("Psychic Frog", "exile three cards", "0", exile_grave(lambda xs: True, exact=3))
spell("Eladamri, Korvecdal", "Creature Legendary", "1 G G", "Elf Warrior")
UNWRITTEN["Eladamri, Korvecdal", "battlefield"] = "casts from the library"
spell("Wirewood Symbiote", "Creature", "G", "Insect")
ability("Wirewood Symbiote", "return an Elf", "0", bounce(lambda pos, x: "Elf" in x.sub), targets=creatures)
spell("Skoa, Embermage", "Creature Legendary", "4 R R", "Goblin Wizard")
ability("Skoa, Embermage", "grandeur", "0", discard(lambda x: x.name == "Skoa, Embermage"), sac(lambda pos, x: "Mountain" in x.sub, 2), targets=any_target)
# energy
spell("Solstice Zealot", "Creature", "2 W", "Rhino Cleric")
ability("Solstice Zealot", "{T}, {E}: tap", "0", pay_energy(1), tap=True, targets=creatures)
spell("Tempest Harvester", "Creature", "1 U", "Merfolk Wizard")
ability("Tempest Harvester", "{T}, {E}: loot", "0", pay_energy(1), tap=True)
spell("Unstable Amulet", "Artifact", "1 R")
ability("Unstable Amulet", "{T}, {E}{E}: exile the top card", "0", pay_energy(2), tap=True)
spell("Phyrexian Ironworks", "Artifact", "2 R")
ability("Phyrexian Ironworks", "{T}, {E}{E}{E}: a Golem", "0", pay_energy(3), tap=True, instant=False)
spell("Scurry of Gremlins", "Enchantment", "2 R W")
ability("Scurry of Gremlins", "{E}{E}{E}{E}", "0", pay_energy(4))
spell("Emissary of Soulfire", "Creature", "1 W U", "Djinn Monk")
ability("Emissary of Soulfire", "{E}{E}: exalted", "0", pay_energy(2), instant=False, targets=my_creatures)
spell("Bespoke Battlewagon", "Artifact", "3 U", "Vehicle")
ability("Bespoke Battlewagon", "{T}: energy", "0", tap=True)
ability("Bespoke Battlewagon", "{T}, {E}{E}: tap a creature", "0", pay_energy(2), tap=True, targets=creatures)
ability("Bespoke Battlewagon", "{T}, {E}{E}{E}: draw", "0", pay_energy(3), tap=True)
ability("Bespoke Battlewagon", "{E}{E}{E}{E}: animate", "0", pay_energy(4))
ability("Bespoke Battlewagon", "crew 4", "0", crew(4))
spell("Springheart Nantuko", "Enchantment Creature", "1 G", "Insect Monk")
play("Springheart Nantuko", Spec("bestow", "1 G", targets=creatures))
spell("Glyph Elemental", "Enchantment Creature", "1 W", "Elemental")
play("Glyph Elemental", Spec("bestow", "1 W", targets=creatures))
# makers of tokens, only ever cast in a prelude
for n in ("Dragon Fodder", "Strike It Rich", "Malevolent Rumble"):
    card(n, "Sorcery", {"Dragon Fodder": "1 R", "Strike It Rich": "R", "Malevolent Rumble": "1 G"}[n])
play("Barbarian Ring", Spec("threshold: 2 damage", "R", zone="battlefield", kind="activate", instant=True, tap_self=True, to="graveyard", targets=any_target, spell=False,
                            comps=[lambda pos, me: [opt()] if len(pos.grave) >= 7 else []]))
play("Spymaster's Vault", Spec("connive", "B", zone="battlefield", kind="activate", instant=True, tap_self=True, to="battlefield", targets=my_creatures, spell=False))
spell("Meltdown", "Sorcery", "X R", comps=[x_mana])
spell("Prismatic Ending", "Sorcery", "X W", comps=[x_mana], targets=nonland)
spell("Six", "Creature Legendary", "2 G", "Treefolk")
spell("Herigast, Erupting Nullkite", "Creature Legendary", "9", "Eldrazi Dragon")
play("Herigast, Erupting Nullkite", Spec("emerge", "6 R R", comps=[sac(is_creature, emerge=True)]))
play("Strike It Rich", Spec("flashback", "2 R", zone="graveyard"))


# ---- Foundations ----------------------------------------------------------------------------------------------------
MH3 = set(CARDS)  # and the plain helpers


def cats(pos): return sum("Cat" in x.sub for x in pos.mine)


# mana
for n, c in {"Bloodfell Caves": "BR", "Blossoming Sands": "GW", "Dismal Backwater": "UB", "Thornwood Falls": "GU", "Tranquil Cove": "WU", "Wind-Scarred Crag": "RW"}.items():
    card(n, "Land").sources = [Src(list(c))]
for n in ("Rogue's Passage", "Soulstone Sanctuary"): card(n, "Land").sources = [Src(["C"])]
ability("Rogue's Passage", "{4}, {T}: unblockable", "4", tap=True, targets=creatures)
ability("Soulstone Sanctuary", "{4}: becomes a creature", "4")
card("Evolving Wilds", "Land")
ability("Evolving Wilds", "{T}, sacrifice: search", "0", tap=True, dies=True)
spell("Llanowar Elves", "Creature", "G", "Elf Druid")
CARDS["Llanowar Elves"].sources = [Src(["G"])]
spell("Elvish Archdruid", "Creature", "1 G G", "Elf Druid")
CARDS["Elvish Archdruid"].sources = [Src(lambda pos: ["G" * sum("Elf" in x.sub for x in pos.mine)])]
spell("Paradise Druid", "Creature", "1 G", "Elf Druid")
CARDS["Paradise Druid"].sources = [Src(list(ANY))]
spell("Ruby, Daring Tracker", "Creature Legendary", "R G", "Human Scout")
CARDS["Ruby, Daring Tracker"].sources = [Src(["R", "G"])]
spell("Giada, Font of Hope", "Creature Legendary", "1 W", "Angel")
CARDS["Giada, Font of Hope"].sources = [Src(["W"], only=lambda spec, me: spec.spell and "Angel" in me.sub)]
# plain bodies and graveyard cards
for n, t, c, sub in (("Healer's Hawk", "Creature", "W", "Bird"), ("Ajani's Pridemate", "Creature", "1 W", "Cat Soldier"), ("Juggernaut", "Artifact Creature", "4", "Juggernaut"),
                     ("Gleaming Barrier", "Artifact Creature", "2", "Wall"), ("Quakestrider Ceratops", "Creature", "3 G G G", "Dinosaur"), ("Phyrexian Arena", "Enchantment", "1 B B", ""),
                     ("Overrun", "Sorcery", "2 G G G", ""), ("Day of Judgment", "Sorcery", "2 W W", "")):
    spell(n, t, c, sub)
spell("Stab", "Instant", "B", targets=creatures)
# what makes spells cheaper, free or castable at another time or from the graveyard (Omniscience and Muldrotha: grants; High Fae Trickster: timely)
spell("Archmage of Runes", "Creature", "3 U U", "Giant Wizard")
spell("Mocking Sprite", "Creature", "2 U", "Faerie Rogue")
for n in ("Archmage of Runes", "Mocking Sprite"): REDUCERS[n] = REDUCERS["Ral, Monsoon Mage"]
spell("High Fae Trickster", "Creature", "3 U", "Faerie Wizard", flash=True)
spell("Omniscience", "Enchantment", "7 U U U")
spell("Muldrotha, the Gravetide", "Creature Legendary", "3 B G U", "Elemental Avatar")
spell("Arcane Epiphany", "Instant", "3 U U", less=lambda pos: any("Wizard" in x.sub for x in pos.mine))
spell("Claws Out", "Instant", "3 W W", less=cats)
spell("Ghalta, Primal Hunger", "Creature Legendary", "10 G G", "Elder Dinosaur", less=lambda pos: max(0, sum(x.power for x in pos.mine if "Creature" in x.types)))
spell("Tolarian Terror", "Creature", "6 U", "Serpent", less=lambda pos: sum(bool(x.types & {"Instant", "Sorcery"}) for x in pos.grave))
card("Luminous Rebuke", "Instant", "4 W")
play("Luminous Rebuke", *(Spec("cast at " + n, c, instant=True, one_play="Luminous Rebuke", targets=lambda pos, me, o, t=t: [r for r in creatures(pos, me, o) if pos.all[r].tapped == t])
                          for n, c, t in (("an untapped creature", "4 W", False), ("a tapped creature", "1 W", True))),
     Spec("cast at a creature tapped for mana first", "1 W", instant=True, one_play="Luminous Rebuke", target_tapped=True,
          targets=lambda pos, me, o: [x.ref for x in pos.mine if "Creature" in x.types and not x.tapped and x.d.sources]))
# another way to pay, another cost
spell("Blasphemous Edict", "Sorcery", "3 B B")
play("Blasphemous Edict", Spec("{B} with thirteen creatures", "B", comps=[when(lambda pos: sum("Creature" in x.types for x in pos.field) >= 13)]))
spell("Arbiter of Woe", "Creature", "4 B B", "Demon", comps=[sac(is_creature)])
spell("Eaten Alive", "Sorcery", "B", comps=[lambda pos, me: sac(is_creature)(pos, me) + [opt(key="or pay {3}{B}", extra="3 B")]], targets=creatures)
spell("Thrill of Possibility", "Instant", "1 R", comps=[discard(lambda x: True)])
spell("Exsanguinate", "Sorcery", "X B B", comps=[x_mana])
spell("Genesis Wave", "Sorcery", "X G G G", comps=[x_mana])
spell("Embercleave", "Artifact Legendary", "4 R R", "Equipment", flash=True)
equip("Embercleave", "3")
# kicker
spell("Burst Lightning", "Instant", "R", comps=[kicker("4")], targets=any_target)
spell("Divine Resilience", "Instant", "W", comps=[kicker("2 W")],
      aims=plain(lambda pos, me, o, gone: upto(my_creatures(pos, me, o), 99) if kicked(o) else one(my_creatures(pos, me, o))))
spell("Gnarlid Colony", "Creature", "1 G", "Beast", comps=[kicker("2 G")])
spell("Goblin Bushwhacker", "Creature", "R", "Goblin Warrior", comps=[kicker("R")])
spell("Grow from the Ashes", "Sorcery", "2 G", comps=[kicker("2")])
spell("Sun-Blessed Healer", "Creature", "1 W", "Human Cleric", comps=[kicker("1 W")])
# flashback
for n, t, c, f, tg in (("Bulk Up", "Instant", "1 R", "4 R R", creatures), ("Electroduplicate", "Sorcery", "2 R", "2 R R", my_creatures), ("Inspiration from Beyond", "Sorcery", "2 U", "5 U U", None),
                       ("Revenge of the Rats", "Sorcery", "2 B B", "2 B B", None), ("Self-Reflection", "Sorcery", "4 U U", "3 U", my_creatures), ("Think Twice", "Instant", "1 U", "2 U", None)):
    spell(n, t, c, targets=tg)
    play(n, Spec("flashback", f, zone="graveyard", instant=t == "Instant", targets=tg))
# sacrifices
spell("Fiend Artisan", "Creature", "B/G B/G", "Nightmare", colors="BG")
ability("Fiend Artisan", "{X}{B/G}, {T}, sacrifice another creature", "X B/G", x_mana, sac(is_creature, other=True), tap=True, instant=False)
spell("Burnished Hart", "Artifact Creature", "3", "Elk")
ability("Burnished Hart", "{3}, sacrifice it", "3", dies=True)
spell("Cathar Commando", "Creature", "1 W", "Human Soldier", flash=True)
ability("Cathar Commando", "{1}, sacrifice it", "1", dies=True, targets=lambda pos, me, o: [x.ref for x in pos.field if x.types & {"Artifact", "Enchantment"}])
spell("Fanatical Firebrand", "Creature", "R", "Goblin Pirate")
ability("Fanatical Firebrand", "{T}, sacrifice it", "0", tap=True, dies=True, targets=any_target)
spell("Heartfire Immolator", "Creature", "1 R", "Human Wizard")
ability("Heartfire Immolator", "{R}, sacrifice it", "R", dies=True, targets=creatures)
spell("Hungry Ghoul", "Creature", "1 B", "Zombie")
ability("Hungry Ghoul", "{1}, sacrifice another creature", "1", sac(is_creature, other=True))
spell("Midnight Snack", "Enchantment", "2 B")
ability("Midnight Snack", "{2}{B}, sacrifice it", "2 B", dies=True, targets=opponent)
spell("Ravenous Amulet", "Artifact", "2")
ability("Ravenous Amulet", "{1}, {T}, sacrifice a creature", "1", sac(is_creature), tap=True, instant=False)
ability("Ravenous Amulet", "{4}, {T}, sacrifice it", "4", tap=True, dies=True)
# equipment
for n, c, e in (("Adventuring Gear", "1", "1"), ("Fishing Pole", "1", "2"), ("Goldvein Pick", "2", "1"), ("Leyline Axe", "4", "3"), ("Quick-Draw Katana", "2", "2"), ("Swiftfoot Boots", "2", "1")):
    spell(n, "Artifact", c, "Equipment")
    equip(n, e)
spell("Celestial Armor", "Artifact", "2 W", "Equipment", flash=True)
equip("Celestial Armor", "3 W")
# the other activated abilities
spell("Axgard Cavalry", "Creature", "1 R", "Dwarf Berserker")
ability("Axgard Cavalry", "{T}: haste", "0", tap=True, targets=creatures)
spell("Kellan, Planar Trailblazer", "Creature Legendary", "R", "Human Faerie Scout")
ability("Kellan, Planar Trailblazer", "{1}{R}", "1 R")
ability("Kellan, Planar Trailblazer", "{2}{R}", "2 R")
spell("Krenko, Mob Boss", "Creature Legendary", "2 R R", "Goblin Warrior")
ability("Krenko, Mob Boss", "{T}: Goblins", "0", tap=True)
spell("Loot, Exuberant Explorer", "Creature Legendary", "2 G", "Beast Noble")
ability("Loot, Exuberant Explorer", "{4}{G}{G}, {T}", "4 G G", tap=True)
spell("Mild-Mannered Librarian", "Creature", "G", "Human")
ability("Mild-Mannered Librarian", "{3}{G}", "3 G")
spell("Reassembling Skeleton", "Creature", "1 B", "Skeleton Warrior")
ability("Reassembling Skeleton", "{1}{B}: return", "1 B", zone="graveyard")
spell("Rune-Sealed Wall", "Artifact Creature", "2 U", "Wall")
ability("Rune-Sealed Wall", "{T}: surveil", "0", tap=True)
spell("Scavenging Ooze", "Creature", "1 G", "Ooze")
ability("Scavenging Ooze", "{G}: exile a card", "G", targets=lambda pos, me, o: [x.ref for x in pos.all.values() if x.zone == "graveyard"])
spell("Shivan Dragon", "Creature", "4 R R", "Dragon")
ability("Shivan Dragon", "{R}: +1/+0", "R")
spell("Sower of Chaos", "Creature", "3 R", "Devil")
ability("Sower of Chaos", "{2}{R}", "2 R", targets=creatures)
spell("Spectral Sailor", "Creature", "U", "Spirit Pirate", flash=True)
ability("Spectral Sailor", "{3}{U}: draw", "3 U")
spell("Sphinx's Tutelage", "Enchantment", "2 U")
ability("Sphinx's Tutelage", "{5}{U}: loot", "5 U")
spell("Squad Rallier", "Creature", "3 W", "Human Scout")
ability("Squad Rallier", "{2}{W}", "2 W")
spell("Strix Lookout", "Creature", "1 U", "Bird")
ability("Strix Lookout", "{1}{U}, {T}: loot", "1 U", tap=True)
spell("Tinybones, Bauble Burglar", "Creature Legendary", "1 B", "Skeleton Rogue")
ability("Tinybones, Bauble Burglar", "{3}{B}, {T}: discard", "3 B", tap=True, instant=False)
spell("Treetop Snarespinner", "Creature", "3 G", "Spider")
ability("Treetop Snarespinner", "{2}{G}: a counter", "2 G", instant=False, targets=my_creatures)
spell("Zimone, Paradox Sculptor", "Creature Legendary", "2 G U", "Human Wizard")
ability("Zimone, Paradox Sculptor", "{G}{U}, {T}", "G U", tap=True, aims=plain(lambda *a: upto(of_field("Artifact", "Creature", mine=True)(*a), 2)))
spell("Zul Ashur, Lich Lord", "Creature Legendary", "1 B", "Zombie Warlock")
ability("Zul Ashur, Lich Lord", "{T}: cast a Zombie", "0", tap=True, targets=lambda pos, me, o: [x.ref for x in pos.grave if "Creature" in x.types and "Zombie" in x.sub])
FDN = {n for n in CARDS if n not in MH3} | {"Bloom Tender", "Goblin Negotiation", "Wildwood Scourge"}


# ---- position -------------------------------------------------------------------------------------------------------
class Obj:
    def __init__(s, c):
        d = CARDS.get(c["name"])
        if d is None:
            raise SystemExit(f"{c['name']} is not written in paycheck.py")
        s.ref, s.name, s.d, s.token = c["ref"], c["name"], d, c.get("token", False)
        s.types, s.sub, s.colors, s.mv = d.types, d.sub, d.colors, d.mv
        s.tapped, s.sick, s.power, s.zone, s.ctrl, s.owner = c.get("tapped", False), c.get("sick", False), c.get("power", 0), c["zone"], c["ctrl"], c["owner"]


class Pos:
    def __init__(s, p, seat, active):
        s.seat, s.active, s.known = seat, active, {}
        s.all = {c["ref"]: Obj(c) for c in p["cards"]}
        xs = list(s.all.values())
        for x in xs:
            if (x.name, x.zone) in UNWRITTEN and x.owner == seat: raise SystemExit(f"{x.name} in the {x.zone} is not written in paycheck.py: {UNWRITTEN[x.name, x.zone]}")
        s.field = [x for x in xs if x.zone == "battlefield"]
        s.mine = [x for x in s.field if x.ctrl == seat]
        s.hand = [x for x in xs if x.zone == "hand" and x.owner == seat]
        s.grave = [x for x in xs if x.zone == "graveyard" and x.owner == seat]
        s.life, s.energy = p["life"][seat], p["energy"][seat]
        s.has = {x.name for x in s.mine}
        s.theirs = [x for x in s.field if x.ctrl != seat]
        s.without = None  # the name of a source whose mana is left out (needs)

    def sources(s, x):
        out = [m for m in x.d.sources if m.cond is None or m.cond(s)]
        if "Path of Annihilation" in s.has and "Eldrazi" in x.sub:
            out = out + [Src(list(ANY))]
        if x.name == s.without: out = [m for m in out if not m.sac_other] if any(m.sac_other for m in out) else []
        return [m for m in out if not (m.tap and (x.tapped or x.sick and "Creature" in x.types))]


# ---- mana -----------------------------------------------------------------------------------------------------------
def parse(cost, x=0):
    gen, pips, phy, hyb = 0, [0] * 6, [], []
    for p in cost.split():
        if p.isdigit(): gen += int(p)
        elif p == "X": gen += x
        elif "/P" in p: phy.append(SYM[p[0]])
        elif "/" in p: hyb.append((SYM[p[0]], SYM[p[2]]))
        else: pips[SYM[p]] += 1
    return gen, pips, phy, hyb


def prices(pos, me, spec, o):
    """The mana costs the play can come to: (generic, pips, life for Phyrexian mana, their count)."""
    gen, pips, phy, hyb = parse(spec.cost + " " + o["extra"], o["x"])
    if "K'rrik, Son of Yawgmoth" in pos.has:
        phy, pips = phy + [B] * pips[B], [0 if i == B else n for i, n in enumerate(pips)]
    less = o["less"]
    if spec.affinity: less += sum("Artifact" in x.types for x in pos.mine)
    if spec.spell:
        cols = me.colors | (set(spec.reduce) if spec.reduce else set())
        less += sum(1 for n, c in (("Pearl", "W"), ("Sapphire", "U"), ("Jet", "B"), ("Ruby", "R"), ("Emerald", "G")) if c in cols for x in pos.mine if x.name == n + " Medallion")
        aura = spec.name.startswith("bestow")  # an Aura spell, not a creature spell (CR 702.103b)
        less += sum(r(pos, me, x, spec, o["x"]) for x in pos.mine for n, r in REDUCERS.items() if x.name == n)
        gen += sum(x.name == "Charitable Levy" for x in pos.field if aura or "Creature" not in me.types)
    if spec.less: less += spec.less(pos)
    gen = max(0, gen - less)
    if hyb:  # a hybrid symbol is paid as either half (CR 107.4e); K'rrik's life can stand for a {B} chosen so (his ruling of 2019-08-23)
        life_b = "K'rrik, Son of Yawgmoth" in pos.has
        out = set()
        for pick in set(tuple(sorted(c)) for c in itertools.product(*hyb)):
            bs = [c for c in pick if c == B and life_b]
            out |= {(gen, tuple(q), 2 * n) for n, q in lives(phy + bs, [p + (0 if bs and i == B else pick.count(i)) for i, p in enumerate(pips)])}
        return sorted(out)
    return [(gen, tuple(q), 2 * n) for n, q in lives(phy, pips)]


def lives(phy, pips):
    for n in range(len(phy) + 1):  # n of the Phyrexian pips paid with life; which ones only matters by colour
        for kept in set(itertools.combinations(phy, len(phy) - n)):
            q = list(pips)
            for c in kept: q[c] += 1
            yield n, q


def pays(pool, gen, pips):
    """The mana left after pool (WUBRGC + improvise) pays, or None. Leftovers are one count per kind; generic takes any split."""
    left = [pool[i] - pips[i] for i in range(6)]
    if min(left) < 0 or pool[6] > gen: return None
    return left, gen - pool[6]


def leftovers(pool, gen, pips):
    r = pays(pool, gen, pips)
    if r is None or sum(r[0]) < r[1]: return set()
    left, need = r
    out = {()}
    acc = {(): need}
    outs = [((), need)]
    for i in range(6):
        outs = [(t + (left[i] - k,), n - k) for t, n in outs for k in range(min(left[i], n) + 1)]
    return {t for t, n in outs if n == 0}


def tappings(pos, me, spec, o, only=None):
    """_tappings, remembered: the value of X and the target don't change them."""
    k = (me.ref, id(spec), o["sac"], o["tap"], o["energy"], only)
    if k not in pos.known: pos.known[k] = _tappings(pos, me, spec, o, only)
    return pos.known[k]


def _tappings(pos, me, spec, o, only):
    """Every way to use mana sources (and improvise): states (pool, tapped, sacrificed, energy, damage). only: (tapped, sacrificed)
    that must be used exactly. A permanent sacrificed as a part of the cost may be tapped for mana before."""
    if spec.tap_self and (me.tapped or me.sick and "Creature" in me.types): return []
    gone = set(o["sac"]) | ({me.ref} if spec.to == "graveyard" and spec.zone == "battlefield" else set())
    states = {((0,) * 7, frozenset(), frozenset(), 0, 0)}
    xs = sorted((x for x in pos.mine if not (spec.tap_self and x.ref == me.ref) and x.ref not in o["tap"]), key=lambda x: (any(m.sac_other for m in pos.sources(x)), any(m.fee for m in pos.sources(x))))
    for x in xs:
        ms = [m for m in pos.sources(x) if m.only is None or m.only(spec, me)]
        if only is not None and x.ref not in only[0] and x.ref not in only[1] and x.ref not in gone: continue
        taps = [None] + [m for m in ms if m.tap and not m.sac]
        if spec.improvise and "Artifact" in x.types and not x.tapped: taps.append("improvise")
        sacs = [None] + [m for m in ms if m.sac]
        new = set()
        for pool, tp, sc, en, hu in states:
            for t, k in itertools.product(taps, sacs):
                if t is not None and k is not None and k.tap: continue
                if k is not None and (x.ref in gone or x.ref in sc): continue
                sts = [(pool, tp, sc, en, hu)]
                for m in (t, k):
                    if m is None: continue
                    if m == "improvise":
                        sts = [(p[:6] + (p[6] + 1,), a | {x.ref}, b, e, h) for p, a, b, e, h in sts]
                        continue
                    others = [None] if not m.sac_other else [y.ref for y in pos.mine if y.ref != x.ref and m.sac_other(pos, y)]
                    nxt = []
                    for p, a, b, e, h in sts:
                        if e + m.energy + o["energy"] > pos.energy: continue
                        for y in others:
                            if y is not None and (y in b or y in gone): continue
                            for mk in m.pools(pos):
                                q = list(p)
                                if m.fee:
                                    if not q[SYM[m.fee]]: continue
                                    q[SYM[m.fee]] -= 1
                                for s_ in mk: q[SYM[s_]] += 1
                                nxt.append((tuple(q), a | ({x.ref} if m.tap else set()), b | ({x.ref} if m.sac else set()) | ({y} if y is not None else set()), e + m.energy, h + m.hurts))
                    sts = nxt
                new.update(sts)
        states = new
    if only is not None:
        # a source sacrificed for mana may also have been tapped for it; the board no longer shows that
        states = {s for s in states if s[1] - s[2] - gone == only[0] and s[2] == only[1]}
    return states


def choices(pos, me, spec):
    """The legal choices of the parts of the cost that are not mana, merged over the parts."""
    opts = [opt()]
    for f in spec.comps:
        new = []
        for a in opts:
            for b in f(pos, me):
                if set(a["sac"]) & set(b["sac"]): continue
                new.append({"key": (a["key"] + " " + b["key"]).strip(), "sac": a["sac"] + b["sac"], "exile": a["exile"] + b["exile"], "discard": a["discard"] + b["discard"], "tap": a["tap"] + b["tap"],
                            "life": a["life"] + b["life"], "energy": a["energy"] + b["energy"], "less": a["less"] + b["less"],
                            "extra": (a["extra"] + " " + b["extra"]).strip(), "x": a["x"] + b["x"], "ret": a["ret"] or b["ret"], "bounce": a["bounce"] + b["bounce"]})
        opts = new
    return [o for o in opts if o["life"] <= pos.life and o["energy"] <= pos.energy]


def timely(pos, spec):
    return spec.instant or pos.active == pos.seat or spec.spell and "High Fae Trickster" in pos.has


PERMANENT = {"Artifact", "Battle", "Creature", "Enchantment", "Planeswalker"}
granted = {}


def grants(pos, me):
    """The ways to cast me that permanents on the battlefield add: retrace from Six, emerge from Herigast, free with
    Omniscience, from the graveyard with Muldrotha."""
    six = "Six" in pos.has and pos.active == pos.seat and me.types & PERMANENT and "Land" not in me.types
    herigast = "Herigast, Erupting Nullkite" in pos.has and "Creature" in me.types
    casts = [s for s in me.d.specs if s.kind == "cast" and s.zone == "hand"]

    def more(s, name, zone, comp=None, cost=None):
        k = (me.name, s.name, name)
        if k not in granted:
            granted[k] = Spec(name if s.name == "cast" else f"{s.name}, {name}", cost or s.cost, zone=zone, instant=s.instant,
                              comps=[c for c in s.comps if cost is None or c is not x_mana] + [comp] * (comp is not None), targets=s.targets, reduce=s.reduce,
                              improvise=s.improvise, affinity=s.affinity, aims=s.aims, less=s.less,
                              one_play=None if s.one_play == id(s) else f"{s.one_play}, {name}")
        return granted[k]
    if herigast:
        casts += [more(s, "emerge (Herigast)", "hand", sac(is_creature, emerge=True)) for s in casts if s.name in ("cast", "prototype")]
    yield from [s for s in casts if "Herigast" in s.name]
    if six:  # an additional cost, so beside bestow, evoke and emerge too (CR 702.81a)
        yield from (more(s, "retrace (Six)", "graveyard", discard(lambda x: "Land" in x.types)) for s in casts)
    if "Omniscience" in pos.has:  # X is 0 (CR 107.3b), kickers and other additional costs are paid (CR 118.9d), no other alternative cost (CR 118.9a)
        yield from (more(s, "free (Omniscience)", "hand", cost="0") for s in casts if s.name.startswith("cast"))
    if "Muldrotha, the Gravetide" in pos.has and pos.active == pos.seat and me.types & PERMANENT and "Land" not in me.types:
        yield from (more(s, "from the graveyard (Muldrotha)", "graveyard") for s in casts)


def legal(pos, me):
    """[(spec, choice, target, life for Phyrexian mana, only by sacrificing its own target or dying)] for every legal way to
    make a play of me, tappings aside."""
    out = []
    for spec in [*me.d.specs, *grants(pos, me)]:
        if me.zone != spec.zone or not timely(pos, spec): continue
        for o in choices(pos, me, spec):
            tg = [None] if spec.targets is None else spec.targets(pos, me, o)
            if not tg: continue
            pr = prices(pos, me, spec, o)
            taps = tappings(pos, me, spec, o)
            if not taps: continue
            # life is paid after mana is made (CR 601.2g-h), so with what a source's damage has left (CR 119.4)
            def ok(states):
                best = {}  # pool -> least damage
                for s_ in states: best[s_[0]] = min(s_[4], best.get(s_[0], 999))
                return {lf for gen, pips, lf in pr if any(h + lf + o["life"] <= pos.life and leftovers(p, gen, pips) for p, h in best.items())}
            lives = ok(taps)
            safe = {lf for lf in ok([(*s_[:4], s_[4] + 1 if s_[4] else 0) for s_ in taps]) if lf in lives}  # not with damage down to 0
            if not lives: continue
            if spec.aims: tg = spec.aims(pos, me, o, o["sac"])
            kept = {}  # my permanents aimed at -> the prices that can be paid without sacrificing them
            for t in tg:
                keep = lives
                own = frozenset(r for r in refs(t) if r in pos.all and pos.all[r].ctrl == pos.seat)
                if spec.target_tapped:
                    keep = ok([s_ for s_ in taps if t in s_[1]])
                    if keep: out += [(spec, o, t, lf, False) for lf in sorted(keep)]
                    continue
                if own and any(m.sac or m.sac_other for x in pos.mine for m in x.d.sources):
                    if own not in kept: kept[own] = ok([s_ for s_ in taps if not own & s_[2]])
                    keep = kept[own]
                out += [(spec, o, t, lf, lf not in keep & safe) for lf in sorted(lives)]
    cheap = {(w[0].one_play, w[2]) for w in out if w[0].target_tapped}  # then the dearer way needn't be offered
    return [w if w[0].target_tapped or (w[0].one_play, w[2]) not in cheap else (*w[:4], True) for w in out]


def refs(t):
    """The cards among a way's targets."""
    return [int(x) for x in t[1] if x.isdigit()] if isinstance(t, Aim) else [t] if isinstance(t, int) else []


def aim_of(pos, me, ln, spec, o, ways):
    """The legal Aim that a line's modes and targets are, or None. The engine numbers the modes that can be chosen in this position, in
    the card's order; every one of them must be written in the line."""
    if spec.aims.on_cast: legal_aims = set(spec.aims(pos, me, o, map(int, ln.get("moved") or {})))
    else: legal_aims = {w[2] for w in ways if w[0] is spec and w[1]["key"] == o["key"]}
    picked = [int(m[1] or 0) for m in (re.fullmatch(r"mode(?:\(-,-,(\d+)\))?", a) for a in ln.get("answers") or ()) if m]
    there = sorted({i for t in (legal_aims if spec.aims.on_cast else {w[2] for w in ways if w[0] is spec}) for i in t[0] or ()})
    if any(i >= len(there) for i in picked) or len(set(picked)) != len(picked): return None
    t = aim(tuple(sorted(there[i] for i in picked)) if there else None if not picked else (), ln.get("targets") or ())
    return t if t in legal_aims else None


def explain(pos, me, ln, ways, said=None):
    """The legal ways that line ln is, and whether each could tap less. said(spec, choice): whether the menu's line says it is that way."""
    moved = {int(k): v for k, v in (ln.get("moved") or {}).items()}
    tapped = frozenset(ln.get("tapped") or ())
    targets, aimed = [str(t) for t in ln.get("targets") or ()], {}
    xs = [int(m[1] or 0) for m in (re.fullmatch(r"choose:x(?:\(-,-,(\d+)\))?", a) for a in ln.get("answers") or ()) if m]
    found = []
    for spec, o, t, lf, _ in ways:
        if said and not said(spec, o): continue
        if [k for k in o["key"].split() if k.startswith("X=")] != [f"X={x}" for x in xs]: continue
        if spec.aims:
            k = (id(spec), o["key"], lf)
            if k in aimed: continue  # every way of one price and choice is tried as the line's own aim, once
            aimed[k] = t = aim_of(pos, me, ln, spec, o, ways)
            if t is None: continue
        elif any(a.startswith("mode") for a in ln.get("answers") or ()) and not ("Genku, Future Shaper" in pos.has and ln["stack"] > 1): continue  # (Genku's own trigger)
        elif targets != ([] if t is None else [str(t)]): continue
        want = {}
        if spec.to != "battlefield": want[me.ref] = spec.to
        elif o["ret"]: want[me.ref] = "hand"
        for r in o["exile"]: want[r] = "exile"
        for r in o["discard"]: want[r] = "graveyard"
        for r in o["bounce"]: want[r] = "hand"
        for r in o["sac"]: want[r] = "" if pos.all[r].token else "graveyard"
        if spec.to == "graveyard" and spec.zone == "graveyard": want.pop(me.ref)
        if any(moved.get(k, "?") != v for k, v in want.items()): continue
        rest = {k: v for k, v in moved.items() if k not in want}
        if any(pos.all.get(k) is None or k not in {x.ref for x in pos.mine} or v != ("" if pos.all[k].token else "graveyard") for k, v in rest.items()): continue
        if not set(o["tap"]) <= tapped: continue
        if spec.target_tapped and t not in tapped: continue
        tp = tapped - ({me.ref} if spec.tap_self else set()) - set(o["tap"])
        if spec.tap_self and spec.to == "battlefield" and me.ref not in tapped: continue
        hurt = -ln["life"][pos.seat] - o["life"] - lf
        if hurt < 0 or ln["life"][1 - pos.seat] or ln["energy"][1 - pos.seat] or -ln["life"][pos.seat] > pos.life or ln["stack"] < 1: continue
        used = -ln["energy"][pos.seat] - o["energy"]
        for gen, pips, l2 in prices(pos, me, spec, o):
            if l2 != lf: continue
            hit = [s for s in tappings(pos, me, spec, o, (tp, frozenset(rest)))
                   if s[3] == used and s[4] == hurt and tuple(ln["pool"]) in leftovers(s[0], gen, pips)]
            if hit:
                waste = False
                if sum(ln["pool"]):
                    n = len(tp) + len(rest)
                    waste = any(len(s[1]) + len(s[2]) < n and s[1] <= tp | set(rest) and s[2] <= set(rest) and leftovers(s[0], gen, pips) for s in tappings(pos, me, spec, o))
                found.append((spec, o, t, lf, waste))
                break
    return found


def mana_only(pos, me, p):
    """A mana ability with a cost of its own used as a play (Phyrexian Tower, Arena of Glory): every line taps the source,
    makes one of its pools and gives up what the ability asks for."""
    ms = [m for m in me.d.sources if m.sac_other or m.fee]
    def ok(ln):
        moved = [pos.all.get(int(r)) for r in ln.get("moved") or {}]
        if ln.get("failed") or ln["stack"] and "Genku, Future Shaper" not in pos.has or me.ref not in (ln.get("tapped") or []): return False
        for m in ms:
            lost = [x for x in moved if x is not None and x in pos.mine and x is not me and m.sac_other and m.sac_other(pos, x)]
            if m.sac_other and not lost: continue
            extra = [x for x in moved if x not in lost[:1]]
            if any(x is None or not any(q.sac for q in x.d.sources) for x in extra): continue
            if any(all(a >= b for a, b in zip(ln["pool"], [mk.count(c) for c in "WUBRGC"])) for mk in m.pools(pos)): return True
        return False
    return bool(ms) and all(ok(ln) for ln in p["lines"])


# ---- judge ----------------------------------------------------------------------------------------------------------
def died_for_mana(pos, ln, ways):
    """Whether a source that sacrifices another permanent (Phyrexian Tower) was tapped and more of my permanents are gone
    than the play itself sacrifices."""
    tapped = [pos.all[r] for r in ln.get("tapped") or [] if r in pos.all]
    gone = [r for r in ln.get("moved") or {} if int(r) in pos.all and pos.all[int(r)] in pos.mine and not any(m.sac for m in pos.all[int(r)].d.sources)]
    return any(m.sac_other for x in tapped for m in x.d.sources) and len(gone) > min((len(w[1]["sac"]) for w in ways), default=0)


# What the menu's number for a way to cast says (dirac/types.go's modes), checked against the way that the line pays for. An ability's
# number is its place among the card's activated abilities, mana abilities included.
FROM_GRAVE = "from the graveyard (Muldrotha)"
base = lambda s: s.name in ("cast", "cast at an untapped creature", "cast at a tapped creature", "cast at a creature tapped for mana first")
free = lambda s: "free (Omniscience)" in s.name or s.name.endswith("instead") or s.name == "{B} with thirteen creatures"
extra = lambda o: kicked(o) or o["key"] == "entwined" or re.fullmatch(r"x[1-9]\d*", o["key"])  # (or replicated)
SAYS = {
    ("cast", 0): lambda s, o: base(s) and not extra(o),
    ("cast", 1): lambda s, o: base(s) and kicked(o),
    ("cast", 2): lambda s, o: s.name == "flashback",
    ("cast", 3): lambda s, o: s.name == FROM_GRAVE,
    ("cast", 6): lambda s, o: s.name.startswith("bestow"),
    ("cast", 9): lambda s, o: s.name == "evoke",
    ("cast", 15): lambda s, o: s.name in ("emerge", "emerge from artifact", "escape", "overload", "retrace (Six)") or o["key"] == "entwined",
    ("cast", 16): lambda s, o: free(s) and not extra(o),
    ("cast", 17): lambda s, o: free(s) and kicked(o),
    ("cast", 131): lambda s, o: s.name == FROM_GRAVE,  # as an artifact
    ("cast", 147): lambda s, o: s.name == FROM_GRAVE,  # as a creature
    ("cast", 239): lambda s, o: s.name.startswith("emerge (Herigast)") and not extra(o),
    ("cast", 209): lambda s, o: s.name.startswith("emerge (Herigast)") and kicked(o),
    ("castface", 64): lambda s, o: s.name == "prototype, emerge (Herigast)",
    ("castface", 32): lambda s, o: s.name == "prototype",
    ("kind24", 1): lambda s, o: base(s) and o["key"] == "kicked G",  # Wastescape Battlemage's two kickers
    ("kind24", 2): lambda s, o: base(s) and o["key"] == "kicked 1 U",
    ("kind24", 3): lambda s, o: base(s) and o["key"] == "kicked G,1 U",
    **{("kind24", 208 + n): lambda s, o, e=e: s.name.startswith("emerge (Herigast)") and o["extra"] == e for n, e in ((1, "G"), (2, "1 U"), (3, "G 1 U"))},
}
ABILITIES = {  # of the cards with more than one here
    **{n: {1: "{T}, sacrifice: search", 2: "cycling"} for n in CARDS if n.endswith(" Landscape")},
    "Eldrazi Ravager": {0: "sacrifice two Eldrazi: return", 1: "cycling"},
    "Dreadmobile": {0: "{1}, sacrifice another", 1: "crew 1"},
    "Psychic Frog": {0: "discard a card", 1: "exile three cards"},
    "Bespoke Battlewagon": {0: "{T}: energy", 1: "{T}, {E}{E}: tap a creature", 2: "{T}, {E}{E}{E}: draw", 3: "{E}{E}{E}{E}: animate", 4: "crew 4"},
    "Ravenous Amulet": {0: "{1}, {T}, sacrifice a creature", 1: "{4}, {T}, sacrifice it"},
    "Kellan, Planar Trailblazer": {0: "{1}{R}", 1: "{2}{R}"},
}
for n, c in CARDS.items():  # every such card is written there, by the names of its ways
    many = {s.name for s in c.specs if s.kind == "activate"}
    if len(many) > 1 and many != set(ABILITIES.get(n, {}).values()): raise SystemExit(f"the numbers of the abilities of {n} are not written: {many}")


def says(me, p):
    """What the menu's line p says it is, as a test for explain."""
    if p["kind"] == "activate":
        if me.name in ABILITIES: return lambda s, o: s.name == ABILITIES[me.name].get(p["mode"])
        # one ability here: it comes after a spell's own effect and the mana abilities
        return lambda s, o: p["mode"] == bool(me.types & {"Instant", "Sorcery"}) + len(me.d.sources)
    if me.name == "Reiterating Bolt" and p["mode"] == 1: return lambda s, o: base(s)  # replicated, any number of times
    return SAYS.get((p["code"].split("(")[0], p["mode"]), lambda s, o: False)


def needs(pos, me, w):
    """The names of my mana sources without which way w can't be paid; of a source that sacrifices another permanent, that ability alone."""
    out = []
    for n in sorted({x.name for x in pos.mine if pos.sources(x)}):
        k = ("without", me.ref, n)
        if k not in pos.known:
            keep, pos.known, pos.without = pos.known, {}, n
            ways = {(id(v[0]), v[1]["key"], str(v[2]), v[3]) for v in legal(pos, me)}
            pos.known, pos.without = keep, None
            pos.known[k] = ways
        if (id(w[0]), w[1]["key"], str(w[2]), w[3]) not in pos.known[k]: out.append(n)
    return out


def cause(pos, me, w):
    """A missing way in words, for known.txt to name exactly."""
    spec, o, t, lf, _ = w
    paid = o["life"] + lf
    black = "K'rrik, Son of Yawgmoth" in pos.has or "B/P" in spec.cost
    life_b = black and any(l2 > lf for _, _, l2 in prices(pos, me, spec, o))
    return ", ".join(filter(None, (o["key"], life_b and "mana for a {B} that life can pay", paid and f"{paid} life" + (" (all of it)" if paid == pos.life else ""), needs(pos, me, w) and "only with " + " + ".join(needs(pos, me, w)))))


FAULTS = ("MISSING", "ILLEGAL", "CRASH", "ASKED AGAIN", "DEAD PLAY", "REFUSED")


def payable(pr):
    """Whether the first prelude of a set-up, a plain cast, can be paid there."""
    p0 = pr["setup"]["p0"]
    name = pr["prelude"][0].split(":")[2]
    cards = [(name, "hand"), *((c, "battlefield") for c in p0.get("battlefield", []))]
    pos = Pos({"cards": [{"ref": i, "name": n, "zone": z, "owner": 0, "ctrl": 0} for i, (n, z) in enumerate(cards)], "life": [20, 20], "energy": [0, 0]}, 0, 0)
    me, spec = pos.all[0], Spec("cast", CARDS[name].cost)
    pools = [s_[0] for s_ in tappings(pos, me, spec, opt())]
    return any(leftovers(q, gen, pips) for gen, pips, _ in prices(pos, me, spec, opt()) for q in pools)


def judge(probes, results, show=6):
    if len(probes) != len(results): raise SystemExit(f"{len(probes)} positions but {len(results)} results: payprobe stopped early")
    count, shown, ex = collections.Counter(), collections.Counter(), []
    plays = collections.Counter()
    for pr, res in zip(probes, results):
        assert pr["name"] == res["name"]
        if res.get("error"):
            count["REFUSED"] += 1
            if re.match(r"prelude cast:p0:[^:]* is not offered", res["error"]) and not payable(pr): res["error"] = "the prelude can't be paid"
            ex.append((("REFUSED", "", "set-up"), pr["name"], res["error"], "mine: " + ", ".join(map(str, pr.get("setup", {}).get("p0", {}).get("battlefield", []))), res["error"]))
            shown["REFUSED", "", "set-up"] += 1
            continue
        count["positions"] += 1
        if pr.get("step", "main1") != "main1": raise SystemExit("only positions in the first main phase are judged")
        pos = Pos(res["position"], pr["seat"], pr.get("active", 0))
        board = lambda: "; ".join(f"{z}: " + ", ".join(f"{x.name}#{x.ref}" + ("(tapped)" if x.tapped else "") for x in xs) for z, xs in
                                  (("mine", pos.mine), ("theirs", [x for x in pos.field if x.ctrl != pos.seat]), ("hand", pos.hand), ("graveyard", pos.grave)) if xs) + f"; life {pos.life}, energy {pos.energy}" + ("" if pos.active == pos.seat else "; opponent's turn")

        def report(kind, me, what):
            k = (kind, me.name, what[0])
            count[kind] += 1
            shown[k] += 1
            if shown[k] <= show: ex.append((k, pr["name"], what[1], board(), what[2] if len(what) > 2 else ""))
        by = collections.defaultdict(list)
        for p in res["plays"] or []:
            if p["kind"] in ("cast", "activate"): by[p["ref"], p["kind"]].append(p)
        for me in pos.hand + pos.mine + pos.grave:
            ways = legal(pos, me)
            for kind in ("cast", "activate"):
                mine = [w for w in ways if w[0].kind == kind]
                hit = set()
                cut = False
                one_way = {}  # the way (spec and kickers) that every line of a play is, to the play
                for p in by.pop((me.ref, kind), []):
                    if kind == "activate" and mana_only(pos, me, p):
                        count["mana abilities offered as a play"] += 1
                        continue
                    cut |= p.get("cut", False)
                    good, common, again, said = 0, None, 0, says(me, p)
                    for ln in p["lines"]:
                        if (ln.get("failed") or "").startswith("crash"):
                            report("CRASH", me, (p["code"].split("(")[0], json.dumps(ln)))
                            continue
                        if (ln.get("failed") or "").startswith("asked again"):
                            again += 1
                            if again == 1: report("ASKED AGAIN", me, (p["code"].split("(")[0], json.dumps(ln)))
                            continue
                        if ln.get("failed") and ln["failed"] != "reversed":
                            report("CRASH", me, (p["code"].split("(")[0] + " stops", json.dumps(ln)))
                            continue
                        if ln.get("failed"):
                            count[f"lines dirac takes back: {me.name}"] += 1
                            continue
                        count["lines"] += 1
                        good += 1
                        fs = explain(pos, me, ln, mine, said)
                        aimable = {r for w in mine for r in refs(w[2])}
                        used = [pos.all.get(int(k)) for k, v in (ln.get("moved") or {}).items() if v == "exile"] + [pos.all.get(int(t)) for t in ln.get("targets") or () if t.isdigit() and int(t) not in aimable]
                        most = max((w[1]["life"] + w[3] for w in mine), default=0) + sum(max((m.hurts for m in x.d.sources), default=0) for x in pos.mine)
                        could = not mine or any((not said or said(w[0], w[1])) and -ln["energy"][pos.seat] <= w[1]["energy"] + sum(max((m.energy for m in pos.sources(x)), default=0) for x in pos.mine) for w in mine)
                        if not fs and could and -ln["life"][pos.seat] <= most and died_for_mana(pos, ln, mine) and any(x is not None and x.zone == "battlefield" and str(x.ref) in (ln.get("moved") or {}) and not x.token for x in used):
                            count[f"lines not judged, they exile or target a card that died for the mana: {me.name}"] += 1
                            continue
                        if not fs:
                            report("ILLEGAL", me, (p["code"].split("(")[0] + f" mode {p['mode']}", json.dumps({k: v for k, v in ln.items() if v})))
                            continue
                        tags = {(f[0].one_play, "" if re.search("modes|or pay", f[1]["key"]) else f[1]["extra"]) for f in fs}  # (modes and an "or" are chosen inside the play)
                        common = tags if common is None else common & tags
                        hit.update((id(f[0]), f[1]["key"], str(f[2]), f[3]) for f in fs)
                        paid = [pos.all[int(r)] for r in ln.get("moved") or {} if int(r) in pos.all and pos.all[int(r)] in pos.mine and int(r) != me.ref
                                and all(int(r) not in f[1]["sac"] and int(r) not in f[1]["exile"] for f in fs) and not pos.all[int(r)].d.sources]
                        worth = lambda x: (not x.token, x.mv)
                        if paid and any("Creature" in y.types and worth(y) < worth(x) for x in paid for y in pos.mine
                                        if str(y.ref) not in ln["moved"] and str(y.ref) not in (ln.get("targets") or []) and y is not me):
                            report("COSTLY", me, (fs[0][0].name, json.dumps({k: v for k, v in ln.items() if v})))
                        if all(f[4] for f in fs):
                            report("WASTE", me, (fs[0][0].name, json.dumps({k: v for k, v in ln.items() if v})))
                    if common is not None and not common:
                        report("ILLEGAL", me, (p["code"].split("(")[0] + f" mode {p['mode']}, its lines pay for different ways to make the play", p["code"]))
                    if common and len(common) == 1:
                        w = next(iter(common))
                        if w in one_way and me.name != "Reiterating Bolt" and not (me.zone == "graveyard" and "Muldrotha, the Gravetide" in pos.has and len(me.types & PERMANENT) > 1):
                            # Reiterating Bolt's replicate play may replicate no times; Muldrotha asks which type's permission is used
                            report("ILLEGAL", me, ("two plays pay for the same way", one_way[w] + " and " + p["code"]))
                        one_way[w] = p["code"]
                    if not good: report("DEAD PLAY", me, (p["code"].split("(")[0], json.dumps(p["lines"][:2])))
                miss = {}
                for spec, o, t, lf, own in mine:
                    count["legal ways"] += 1
                    plays[me.name + ": " + spec.name] += 1
                    if (id(spec), o["key"], str(t), lf) not in hit:
                        if own: count["legal ways not offered whose mana needs their own target or the last life, or that have a cheaper twin"] += 1; continue
                        miss.setdefault(spec.name, []).append((spec, o, t, lf, own))
                if cut: count[f"plays with too many ways to list, so not checked for missing ones: {me.name}"] += 1; miss = {}
                for sn, ms in miss.items():
                    whole = len(ms) == sum(w[0].name == sn for w in mine)
                    say = lambda w: (w[1]["key"], w[2], w[3])
                    if whole: report("MISSING", me, (sn + ": the play", f"{len(ms)} ways, e.g. (choice, target, life for Phyrexian mana) {[say(w) for w in ms[:4]]}"))
                    else:  # each cause a fault of its own, so that a known one hides no other
                        by_cause = collections.defaultdict(list)
                        for w in ms: by_cause[cause(pos, me, w)].append(w)
                        for c, ws in by_cause.items(): report("MISSING", me, (sn + ": a choice", f"{c or 'no special cost'}: {len(ws)} ways, e.g. (choice, target, life for Phyrexian mana) {[say(w) for w in ws[:4]]}", c))
        for (ref, kind), ps in by.items():
            x = pos.all.get(ref)
            for p in ps: report("ILLEGAL", x or types.SimpleNamespace(name="no card"), (f"{kind} of nothing in my zones", p["code"]))
    for k, n in count.most_common(): print(f"{n:7d}  {k}")
    print(f"{len(plays)} different plays judged; fewest: {plays.most_common()[-8:]}")
    never = [f"{n}: {s.name}" for n, c in CARDS.items() for s in c.specs if not plays[f"{n}: {s.name}"]]
    print("never legal in these positions:", never)
    for k, n in sorted(shown.items()): print(f"\n== {k[0]} {k[1]}, {k[2]}: {n}\n" + "\n".join(f"   [{e[1]}] {e[2][:700]}\n      {e[3]}" for e in ex if e[0] == k))
    if not count["positions"]: raise SystemExit("no position was judged")
    judge.found = {k: [e for e in ex if e[0] == k] for k in shown if k[0] in FAULTS}
    faults = sum(n for k, n in count.items() if k in FAULTS)
    if faults != sum(n for k, n in shown.items() if k[0] in FAULTS): raise SystemExit("a fault was counted and not reported")
    return faults


def selftest(probes, results):
    """Spoils lines that the judge accepts, in six ways, and counts the spoiled ones it still accepts: a few are another
    legal payment. Fails when more than a tenth are accepted."""
    if len(probes) != len(results): raise SystemExit(f"{len(probes)} positions but {len(results)} results: payprobe stopped early")
    rng, tried, passed = random.Random(1), collections.Counter(), collections.Counter()
    for pr, res in zip(probes, results):
        if res.get("error"): continue
        pos = Pos(res["position"], pr["seat"], pr.get("active", 0))
        for p in res["plays"] or []:
            me = pos.all.get(p["ref"])
            lines = [ln for ln in p.get("lines") or [] if not ln.get("failed")]
            if me is None or not lines: continue
            ways = [w for w in legal(pos, me) if w[0].kind == p["kind"]]
            ln = rng.choice(lines)
            fs = explain(pos, me, ln, ways)
            if not fs or sum(ln["pool"]): continue
            moved, tapped = ln.get("moved") or {}, ln.get("tapped") or []
            bad = {"one life more": {**ln, "life": [v - (i == pos.seat) for i, v in enumerate(ln["life"])]},
                   "an energy more": {**ln, "energy": [v - (i == pos.seat) for i, v in enumerate(ln["energy"])]}}
            free = [x for x in pos.mine if not x.d.sources and str(x.ref) not in moved and x is not me]
            if free: bad["another permanent lost"] = {**ln, "moved": {**moved, str(free[0].ref): "" if free[0].token else "graveyard"}}
            if tapped and not fs[0][1]["tap"] and not any(m.sac_other for x in pos.mine for m in x.d.sources): bad["a tapped source left out"] = {**ln, "tapped": tapped[1:]}
            if ln.get("targets"): bad["another target"] = {**ln, "targets": ["99"]}
            for k in [*ABILITIES.get(me.name, {})] if p["kind"] == "activate" else [m for c, m in SAYS if c == p["code"].split("(")[0]]:
                if k != p["mode"] and k % 128 != p["mode"] % 128:
                    tried["another way's number"] += 1
                    if explain(pos, me, ln, ways, says(me, {**p, "mode": k})): passed["another way's number"] += 1
            for k, b in bad.items():
                tried[k] += 1
                if explain(pos, me, b, ways): passed[k] += 1
    for k, n in tried.items(): print(f"{k}: {n} spoiled lines, {passed[k]} accepted")
    if len(tried) < 6: raise SystemExit(f"only {len(tried)} of the 6 ways to spoil a line were tried")
    return any(passed[k] > n / 10 for k, n in tried.items())


# ---- positions ------------------------------------------------------------------------------------------------------
LANDS = ["Plains", "Island", "Swamp", "Mountain", "Forest"]
BODIES = ["Grizzly Bears", "Hill Giant", "Vampire Nighthawk", "Serra Angel", "Wind Drake", "Savannah Lions", "Ornithopter", "Short Sword"]
ODD = ["Phyrexian Tower", "Worn Powerstone", "Solar Transformer", "Fanatic of Rhonas", "Path of Annihilation", "Wastes", "Jungle Hollow", "Rugged Highlands",
       "Swiftwater Cliffs", "Scoured Barrens", "Pearl Medallion", "Sapphire Medallion", "Jet Medallion", "Ruby Medallion", "Emerald Medallion", "K'rrik, Son of Yawgmoth", "Barbarian Ring", "Spymaster's Vault", "Six", "Herigast, Erupting Nullkite",
       "Arena of Glory", "Nightshade Dryad", "Snapping Voidcraw", "Priest of Titania", "Sage of the Unknowable", "Cephalid Coliseum", "It That Heralds the End",
       "Golden-Tail Trainer", "Ral, Monsoon Mage", "Pearl-Ear, Imperial Advisor", "Charitable Levy", "Bloom Tender"]
DEAD = ["Lightning Bolt", "Divination", "Pacifism", "Short Sword", "Grizzly Bears", "Craw Wurm", "Ornithopter", "Forest", "Serra Angel"]
TOKENS = {"Dragon Fodder": ["Mountain", "Mountain"], "Strike It Rich": ["Mountain"], "Malevolent Rumble": ["Forest", "Forest"]}


TOKENS_FDN = {k: TOKENS[k] for k in ("Dragon Fodder", "Strike It Rich")}  # no Foundations cards: they only make the Goblins and the Treasure
BODIES_FDN = ["Savannah Lions", "Serra Angel", "Vampire Nighthawk", "Healer's Hawk", "Ajani's Pridemate", "Juggernaut", "Gleaming Barrier", "Quakestrider Ceratops"]
ODD_FDN = ["Llanowar Elves", "Elvish Archdruid", "Paradise Druid", "Ruby, Daring Tracker", "Giada, Font of Hope", "Bloom Tender", "Rogue's Passage", "Soulstone Sanctuary", "Evolving Wilds",
           "Jungle Hollow", "Rugged Highlands", "Swiftwater Cliffs", "Scoured Barrens", "Bloodfell Caves", "Blossoming Sands", "Dismal Backwater", "Thornwood Falls", "Tranquil Cove", "Wind-Scarred Crag",
           "Archmage of Runes", "Mocking Sprite", "High Fae Trickster", "Omniscience", "Muldrotha, the Gravetide"]
NOT_IN_HAND = {"Leyline Axe"}  # it may start on the battlefield, a question the set-up can't answer: only its equip is tried
DEAD_FDN = ["Stab", "Day of Judgment", "Overrun", "Think Twice", "Juggernaut", "Serra Angel", "Savannah Lions", "Goldvein Pick", "Phyrexian Arena", "Forest", "Hungry Ghoul"]


def focus(): return [n for n, c in CARDS.items() if n in MH3 and any(s.name != "cast" or s.comps or s.affinity or s.improvise or "/" in s.cost for s in c.specs) and n not in TOKENS] + ["Orim's Chant", "Dismember", "Primal Prayers", "Abstruse Appropriation"]


def make(n, seed):
    rng, out, fs = random.Random(seed), [], sorted(set(focus()))
    for i in range(n):
        f = fs[i % len(fs)]
        d = CARDS[f]
        spec = rng.choice(d.specs)
        need = [SYM_LAND[c] for c in "".join(spec.cost.split()) + "".join(c for c in d.colors) if c in SYM_LAND]
        lands = need[:rng.randint(0, len(need))] + rng.choices(LANDS, k=rng.randint(0, 4))
        rng.shuffle(lands)
        field = lands[:6] + rng.sample(BODIES, rng.randint(0, 2)) + rng.sample(ODD, rng.choice((0, 1, 1, 2)))
        p0 = {"hand": [], "battlefield": field, "graveyard": rng.sample(DEAD, rng.randint(0, 6))}
        p0[spec.zone].append(f)
        g = rng.choice(fs)
        if g != f and rng.random() < .5: p0["hand"].append(g)
        q = {"name": f"{i}", "card": f, "seat": 0}
        if rng.random() < .35:
            t = rng.choice(sorted(TOKENS))
            p0["hand"].append(t)
            field += TOKENS[t]
            q["prelude"] = [f"cast:p0:{t}"]
        elif rng.random() < .15: q["active"] = 1
        if len(field) > 9: field[:] = field[-9:]
        p0["battlefield"] = field if spec.zone != "battlefield" or f in field else field + [f]
        e = rng.choice((0, 0, 1, 3, 4))
        if e: p0["player_counters"] = [{"kind": "ENERGY", "n": e}]
        if rng.random() < .3: p0["life"] = rng.choice((1, 2, 3, 5))
        q["setup"] = {"p0": p0, "p1": {"battlefield": rng.sample(BODIES[:7], rng.randint(0, 2))}}
        out.append(q)
    return out


def make_fdn(n, seed):
    """Random boards of Foundations cards alone: a set only ever plays itself."""
    rng, out, fs = random.Random(seed), [], sorted(n for n in FDN if CARDS[n].specs)
    for i in range(n):
        f = fs[i % len(fs)]
        d = CARDS[f]
        spec = rng.choice([s for s in d.specs if f not in NOT_IN_HAND or s.zone == "battlefield"])
        generic, pips, _, hyb = parse(spec.cost)
        need = [LANDS[c] for c in range(5) for _ in range(pips[c])] + [LANDS[rng.choice(h)] for h in hyb]
        lands = need[:rng.choice((len(need), len(need), rng.randint(0, len(need))))] + rng.choices(LANDS, k=rng.randint(0, 2 + min(generic, 5)))
        rng.shuffle(lands)
        extra = rng.sample(BODIES_FDN, rng.randint(0, 2)) + rng.sample(ODD_FDN, rng.choice((0, 1, 1, 2, 2)))
        p0 = {"hand": [], "graveyard": rng.sample(DEAD_FDN, rng.randint(0, 5))}
        q = {"name": f"f{i}", "card": f, "seat": 0}
        g = rng.choice(fs)
        if g != f and g not in NOT_IN_HAND and rng.random() < .5: p0["hand"].append(g)
        if spec.zone == "battlefield": extra = [x for x in extra if x != f] + [f]
        else: p0[spec.zone].append(f)
        if rng.random() < .25:
            t = rng.choice(sorted(TOKENS_FDN))
            p0["hand"].append(t)
            extra += TOKENS_FDN[t]
            q["prelude"] = [f"cast:p0:{t}"]
        elif rng.random() < .15: q["active"] = 1
        p0["battlefield"] = lands[:max(0, 10 - len(extra))] + extra
        theirs = rng.sample(BODIES_FDN[:7], rng.randint(0, 2))
        q["setup"] = {"p0": p0, "p1": {"battlefield": theirs, "tapped": [x for x in theirs if rng.random() < .5 and not q.get("active")]}}
        out.append(q)
    return out


SMALL_FDN = ["Plains", "Island", "Swamp", "Mountain", "Forest", "Paradise Druid", "Elvish Archdruid", "Bloom Tender", "Ruby, Daring Tracker", "Giada, Font of Hope", "Rogue's Passage",
             "Archmage of Runes", "Omniscience", "Muldrotha, the Gravetide", "Savannah Lions"]
SMALL = ["Plains", "Island", "Swamp", "Forest", "Solar Transformer", "Worn Powerstone", "Fanatic of Rhonas", "Path of Annihilation", "K'rrik, Son of Yawgmoth",
         "Barbarian Ring", "Herigast, Erupting Nullkite", "Grizzly Bears", "Arena of Glory", "Phyrexian Tower"]


def small(part, parts, k, exact=None, fdn=False):
    """Every multiset of 1 to k (or of exact) permanents of SMALL (SMALL_FDN) beside every card with an unusual cost, with and
    without the spells of a prelude that make tokens."""
    out, i = [], 0
    pool, tokens = (SMALL_FDN, TOKENS_FDN) if fdn else (SMALL, TOKENS)
    for f in sorted(n for n in FDN if CARDS[n].specs) if fdn else sorted(set(focus())):
        if f in ("Herigast, Erupting Nullkite", "Phyrexian Tower", "Arena of Glory"): continue
        for zone in sorted({s.zone for s in CARDS[f].specs} - {"battlefield"} - ({"hand"} if f in NOT_IN_HAND else set())):
            for n in [exact] if exact else range(1, k + 1):
                for c in itertools.combinations_with_replacement(pool, n):
                    if any(c.count(o) > 1 and "Legendary" in CARDS[o].types for o in set(c)): continue
                    for pre in (None, "Strike It Rich", "Dragon Fodder" if fdn else "Malevolent Rumble"):
                        i += 1
                        if i % parts != part: continue
                        p0 = {"hand": [], "battlefield": [*c, *tokens.get(pre, [])], "graveyard": (["Serra Angel", "Stab"] if fdn else ["Craw Wurm", "Lightning Bolt"]) if zone == "graveyard" else [],
                              "player_counters": [{"kind": "ENERGY", "n": 0 if fdn else 2}]}
                        p0[zone].append(f)
                        q = {"name": f"{'fs' if fdn else 's'}{i}", "card": f, "seat": 0, "setup": {"p0": p0, "p1": {"battlefield": ["Serra Angel" if fdn else "Hill Giant"]}}}
                        if pre:
                            p0["hand"].append(pre)
                            q["prelude"] = ["cast:p0:" + pre]
                        out.append(q)
    return out


def kept():
    """Boards of faults once found and fixed, tried on every standing run."""
    return [{"name": n, "card": c, "seat": 0, "setup": {"p0": {"hand": [c], "battlefield": field, **more}, "p1": {"battlefield": ["Serra Angel"]}}} for n, c, field, more in (
        ("k1", "Eaten Alive", ["Swamp", "Swamp", "Mocking Sprite", "Bloom Tender"], {}),  # {3}{B} was missing: only Bloom Tender's two mana pay it
        ("k2", "Eaten Alive", ["Swamp", "Swamp", "Forest", "Forest", "Bloom Tender"], {}),
        ("k3", "Toxic Deluge", ["Swamp", "Forest", "Mountain", "Bloom Tender"], {"life": 5}))]  # X was offered up to 255


def judged(payprobe, probes):
    """What the judge says of probes: (the faults, its text)."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "probes.json")
        with open(path, "w") as f: json.dump(probes, f)
        r = subprocess.run([payprobe, path], capture_output=True, text=True)
    if r.returncode: return {}, r.stderr[-2000:] or "payprobe stopped"
    text = io.StringIO()
    with contextlib.redirect_stdout(text): judge(probes, [json.loads(ln) for ln in r.stdout.splitlines()], show=10**6)
    return judge.found, ""


def standing(payprobe, n, k):
    """The faults of n random boards and of every board of up to k permanents that known.txt does not name."""
    cores = os.cpu_count() or 1
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "known.txt")) as f:
        known = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    jobs = [g(n // cores, 1000 + i) for g in (make, make_fdn) for i in range(cores) if n >= cores] + [small(i, cores, k, fdn=f) for f in (False, True) for i in range(cores) if k] + [kept()]
    new, used = collections.defaultdict(list), collections.Counter()

    def excused(line, board):
        mine = board.split("; ")[0]
        for p in known:
            what, _, beside = p.partition(" @ ")
            if re.fullmatch(what, line) and all(b in mine for b in beside.split(" + ")): return p

    with concurrent.futures.ProcessPoolExecutor(cores) as ex:
        for found, stopped in ex.map(judged, [payprobe] * len(jobs), jobs):
            if stopped: new["CRASH payprobe"].append(("", "", stopped, ""))
            for key, es in found.items():
                line = f"{key[0]} {key[1]}, {key[2]}"
                for e in es:
                    p = excused(line + (f": {e[4]}" if e[4] else ""), e[3])
                    if p: used[p] += 1
                    else: new[line].append(e)
    for line, es in sorted(new.items()): print(f"NEW {line}: {len(es)}\n" + "\n".join(f"   [{e[1]}] {e[2][:700]}\n      {e[3]}" for e in es[:4]))
    print(f"{sum(map(len, jobs))} boards, {sum(map(len, new.values()))} new faults; the known ones:")
    for p in known: print(f"{used[p]:7d}  {p}" + ("" if used[p] else "  (NOT SEEN: take it out if its fault is fixed)"))
    return new


SYM_LAND = dict(zip("WUBRG", LANDS))

if __name__ == "__main__":
    fdn = "--fdn" in sys.argv
    sys.argv = [a for a in sys.argv if a != "--fdn"]
    if odd := [a for a in sys.argv[1:] if a.startswith("-")]: sys.exit(f"unknown: {odd}")
    if len(sys.argv) >= 3 and sys.argv[1] == "make":
        n, seed = int(sys.argv[3]) if len(sys.argv) > 3 else 600, int(sys.argv[4]) if len(sys.argv) > 4 else 1
        json.dump((make_fdn if fdn else make)(n, seed), open(sys.argv[2], "w"))
    elif len(sys.argv) in (6, 7) and sys.argv[1] == "small":
        json.dump(small(*map(int, sys.argv[3:]), fdn=fdn), open(sys.argv[2], "w"))
    elif len(sys.argv) in (3, 4, 5) and sys.argv[1] == "standing":
        sys.exit(1 if standing(sys.argv[2], *([int(a) for a in sys.argv[3:]] + [3000, 1][len(sys.argv) - 3:])) else 0)
    elif len(sys.argv) == 4 and sys.argv[1] == "judge":
        sys.exit(1 if judge(json.load(open(sys.argv[2])), [json.loads(l) for l in open(sys.argv[3])]) else 0)
    elif len(sys.argv) == 4 and sys.argv[1] == "selftest":
        sys.exit(1 if selftest(json.load(open(sys.argv[2])), [json.loads(l) for l in open(sys.argv[3])]) else 0)
    else:
        sys.exit(__doc__)
