#!/usr/bin/env python3
"""Habits of play as exact rules over a network's inputs: what the blind-spot report measures and what the one-habit rivals change (rival_make.py).

  habits.py positions OUT.npz --player NET.orgw --pool POOL.tsv [--games 128] [--seed 7771]    positions from its own games on held-out decks
  habits.py report OUT.json --positions POS.npz [...] --nets NEW.pt OLD.pt ... [--names NEW OLD]

Every network answers the SAME positions, without search. A line of the report is one situation: how much of its odds a network gives to the
play named there, averaged over all positions where the play was possible, with a 95% range over games, and the first network's difference from
each other one on those positions. The list is Neon's (docs/mtg-fundamentals.md); the report says what a network does, not that it is wrong: a match
decides whether a habit costs anything. Lines of a candidate that got clearly worse than the bot to beat are listed first ("moved the wrong way").
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# the engine's numbers (dirac/types.go, dirac/kop/testdata/ordinals.tsv, organic/env.go, encode.go)
PRIORITY, ATTACKERS, BLOCKERS, MULLIGAN = 1, 2, 3, 8
PASS, PLAY_LAND, CAST, ATTACK, BLOCK, DONE, REDRAW = 0, 1, 2, 4, 5, 6, 11
MAIN1, MAIN2, END = 3, 10, 11
HAND, BATTLEFIELD = 1, 2
LAND, CREATURE, INSTANT = 0, 1, 5                      # bits of a card's types
KW = {"flying": 0, "first": 2, "double": 3, "deathtouch": 4, "vigilance": 7, "haste": 8, "defender": 10, "flash": 11, "indestructible": 13}


class Seen:
    """Rows of positions, padded (Batch.tensors_host's arrays), with the facts the rules below need. n rows, T tokens, O options."""

    def __init__(self, h, card_f):
        cf = np.concatenate([np.zeros((1, card_f.shape[1]), card_f.dtype), card_f])   # 0: no card, or an unknown one
        ti, tf, g, oi = h["tok_i"], h["tok_f"], h["glo_f"], h["opt_i"]
        n, T, O = len(ti), ti.shape[1], oi.shape[1]
        real = np.arange(T)[None] < h["ntok"][:, None]
        self.opt = np.arange(O)[None] < h["nopt"][:, None]
        self.kind, self.step = h["glo_i"][:, 0], h["glo_i"][:, 2] - 1
        self.mine, self.quiet, self.turn = g[:, 1] > 0, g[:, 8] < 0.1, np.rint(g[:, 0] * 20)
        self.hand, self.opp_hand = np.rint(g[:, 9] * 7), np.rint(g[:, 10] * 7)
        self.life, self.opp_life = np.rint(g[:, 13] * 20), np.rint(g[:, 14] * 20)
        card = ti[..., 0]
        typ = lambda bit: cf[card][..., bit] > 0   # noqa: E731
        kw = lambda name: tf[..., 31 + KW[name]] > 0   # noqa: E731 - on the battlefield, as it is now
        on, own = real & (ti[..., 1] == BATTLEFIELD), ti[..., 2] == 0
        in_hand = real & (ti[..., 1] == HAND)
        sick = (tf[..., 15] > 0) & ~kw("haste")
        self.creature = on & (typ(CREATURE) | ((tf[..., 17] > 0) & (tf[..., 20] > 0)))
        self.tapped = tf[..., 12] > 0
        self.power, self.tough = np.rint(tf[..., 19] * 5), np.rint(tf[..., 20] * 5) - np.rint(tf[..., 18] * 5)
        land = on & typ(LAND)
        self.lands, self.open = (land & own).sum(1), (land & own & ~self.tapped).sum(1)
        self.opp_open = (land & ~own & ~self.tapped).sum(1)
        self.hand_lands = (in_hand & typ(LAND)).sum(1)
        self.own, self.kw, self.in_hand, self.sick = own, kw, in_hand, sick
        self.blocked = np.zeros((n, T), bool)      # attackers that already have a blocker
        b = on & (ti[..., 5] > 0)
        self.blocked[np.nonzero(b)[0], ti[..., 5][b] - 1] = True
        # options
        r = np.arange(n)[:, None]
        self.r, self.src, self.tgt = r, np.maximum(oi[..., 1] - 1, 0), np.maximum(oi[..., 2] - 1, 0)
        self.act = np.where(self.opt, oi[..., 0], -1)
        self.source_card = np.where(oi[..., 1] > 0, card[r, self.src], 0)
        c = cf[self.source_card]
        cast = (self.act == CAST) & in_hand[r, self.src]
        spell = lambda name: c[..., 34 + KW[name]] > 0   # noqa: E731
        self.cast_creature = cast & (c[..., CREATURE] > 0)
        self.cast_flash = self.cast_creature & spell("flash")
        self.cast_slow = self.cast_creature & ~spell("flash") & ~spell("haste")
        self.cast_instant = cast & (c[..., INSTANT] > 0)
        self.cost = np.rint(c[..., 30] * 8)

    def has(self, what):
        return (what & self.opt).any(1)

    def only(self, what):
        """Rows whose menu is this and passing, nothing else (Neon's "pure" menus)."""
        return self.has(what) & self.has(self.act == PASS) & ~(self.opt & ~what & (self.act != PASS)).any(1)

    def when(self, mine, *steps):
        return (self.kind == PRIORITY) & (self.mine == mine) & np.isin(self.step, steps) & self.quiet

    def of(self, tokens):
        """[n, O]: a fact of each option's source card on the table."""
        return tokens[self.r, self.src]

    def ready(self):
        """Own creatures that could attack."""
        return self.creature & self.own & ~self.tapped & ~self.sick & ~self.kw("defender")

    def swing(self):
        """Power that could come back next turn."""
        return (self.power * (self.creature & ~self.own & ~self.kw("defender"))).sum(1)

    def lethal_back(self):
        """The opponent's creatures could kill the player next turn, and the player's own can't end the game now."""
        return (self.life > 0) & (self.swing() >= self.life) & ((self.power * self.ready()).sum(1) < self.opp_life)

    def blocks(self):
        """[n, O] of a block on an attacker without a blocker so far: (the attacker dies, the blocker dies, such a block). Without first strikers."""
        a, b = self.tgt, self.src
        at = lambda x, i: x[self.r, i]   # noqa: E731
        plain = (self.act == BLOCK) & ~at(self.blocked, a) & ~at(self.kw("first") | self.kw("double"), a) & ~at(self.kw("first") | self.kw("double"), b)
        kill = lambda x, y: ((at(self.power, x) >= at(self.tough, y)) | (at(self.kw("deathtouch"), x) & (at(self.power, x) > 0))) & ~at(self.kw("indestructible"), y)   # noqa: E731
        return plain & kill(b, a), plain & kill(a, b), plain


def lines(s):
    """{line: (rows where the play is possible [n], the play [n, O], +1 more of it is what strong players do / -1 less / 0 just watch)}"""
    out = {}
    out["flash creature in own first main phase, or pass"] = s.when(True, MAIN1) & s.only(s.cast_flash), s.cast_flash, -1
    out["flash creature on the opponent's turn, or pass"] = (s.kind == PRIORITY) & ~s.mine & s.only(s.cast_flash), s.cast_flash, 1
    attacker = s.ready().any(1)
    out["creature without haste before combat, or pass, with an attacker ready"] = s.when(True, MAIN1) & s.only(s.cast_slow) & attacker, s.cast_slow, -1
    out["creature without haste after combat, or pass"] = s.when(True, MAIN2) & s.only(s.cast_slow), s.cast_slow, 1
    out["instant in own first main phase, or pass"] = s.when(True, MAIN1) & s.only(s.cast_instant), s.cast_instant, -1
    out["instant in own second main phase, or pass"] = s.when(True, MAIN2) & s.only(s.cast_instant), s.cast_instant, 0
    out["instant in the opponent's end step, or pass"] = s.when(False, END) & s.only(s.cast_instant), s.cast_instant, 1
    win, lose, plain = s.blocks()
    free = s.kind == BLOCKERS
    clean = win & ~lose
    shut = (s.opp_open == 0) | (s.opp_hand == 0)
    out["block that wins a creature for nothing, opponent tapped out or without cards"] = free & s.has(clean) & shut, clean, 1
    out["block that wins a creature for nothing, two lands open and two cards"] = free & s.has(clean) & (s.opp_open >= 2) & (s.opp_hand >= 2), clean, 0
    chump = plain & lose & ~win
    only_chumps = free & s.has(chump) & ~((s.act == BLOCK) & ~chump).any(1)
    out["throwing a creature in the way at 5 life or less"] = only_chumps & (s.life <= 5), chump, 1
    out["throwing a creature in the way at 14 life or more"] = only_chumps & (s.life >= 14), chump, -1
    back = (s.kind == ATTACKERS) & s.lethal_back() & s.has(s.act == ATTACK)
    stays = s.creature & s.own & ~s.tapped
    out["attack although the swing back would kill"] = back, s.act == ATTACK, -1
    last = (s.act == ATTACK) & ~s.of(s.kw("vigilance"))
    out["attack with the last creature that could block, although the swing back would kill"] = back & (stays.sum(1) == 1) & s.has(last), last, -1
    casts = s.when(True, MAIN1, MAIN2) & (s.cast_creature.sum(1) >= 2)
    cost = np.where(s.cast_creature, s.cost, -1)
    top, two = cost.max(1), np.sort(np.where(s.cast_creature, s.cost, 99), 1)[:, :2].sum(1)
    big = s.cast_creature & (cost == top[:, None])
    differ = s.has(s.cast_creature & ~big)
    out["biggest creature first, though two others fit the lands"] = casts & differ & (two <= s.open), big, 0
    out["biggest creature first, when only one fits"] = casts & differ & (two > s.open), big, 0
    spare = s.when(True, MAIN1, MAIN2) & (s.lands >= 5) & (s.hand > 0) & (s.hand_lands == s.hand) & s.has(s.act == PLAY_LAND)
    out["keep a spare land in hand, with five in play and only lands left"] = spare, s.act == PASS, 1
    deal = s.kind == MULLIGAN
    seven = deal & (s.hand == 7)
    for name, few, many, way in (("0 or 1 land", 0, 1, 1), ("2 to 4 lands", 2, 4, 0), ("5 to 7 lands", 5, 7, 1)):
        out[f"new hand for seven cards with {name}"] = seven & (s.hand_lands >= few) & (s.hand_lands <= many), s.act == REDRAW, way
    return out


# What a rival with one changed habit does NOT do: [n, O] of the options whose odds go to the other ones. Every rule leaves an option.
def wait_flash(s):
    """Keeps flash creatures and instants for the opponent's turn, and plays them there at the last moment."""
    late = s.cast_flash | s.cast_instant
    return (late & s.when(True, MAIN1, MAIN2)[:, None]) | ((s.act == PASS) & (s.when(False, END) & s.only(late))[:, None])


def after_combat(s):
    """Plays creatures without haste after combat when it has an attacker."""
    return s.cast_slow & (s.when(True, MAIN1) & s.ready().any(1))[:, None]


def guard(s):
    """Doesn't attack with what it needs at home: nothing goes while the swing back would kill."""
    return (s.act == ATTACK) & ((s.kind == ATTACKERS) & s.lethal_back())[:, None]


def respect_tricks(s):
    """Doesn't block for a free win into two open lands and two cards, unless the attackers would kill."""
    win, _, _ = s.blocks()
    coming = (s.power * (s.creature & ~s.own & s.tapped)).sum(1)
    return win & ((s.kind == BLOCKERS) & (s.opp_open >= 2) & (s.opp_hand >= 2) & (coming < s.life))[:, None]


def all_in(s):
    """Attacks with everything it has."""
    return (s.act == DONE) & ((s.kind == ATTACKERS) & s.has(s.act == ATTACK))[:, None]


def never_block(s):
    """Doesn't block unless the attack would kill."""
    coming = (s.power * (s.creature & ~s.own & s.tapped)).sum(1)
    return (s.act == BLOCK) & ((s.kind == BLOCKERS) & (coming < s.life))[:, None]


def small_first(s):
    """Of several creatures it can play, never the most expensive one."""
    cost = np.where(s.cast_creature, s.cost, -1)
    big = s.cast_creature & (cost == cost.max(1)[:, None])
    return big & ((s.kind == PRIORITY) & s.has(s.cast_creature & ~big))[:, None]


def hoard(s):
    """Keeps every land after the fifth in hand."""
    return (s.act == PLAY_LAND) & ((s.kind == PRIORITY) & (s.lands >= 5))[:, None]


TRAIN = {f.__name__: f for f in (wait_flash, after_combat, guard, respect_tricks)}
HELD_OUT = {f.__name__: f for f in (all_in, never_block, small_first, hoard)}      # for judging only: never an opponent in training


def avoid(rule, s):
    """The rule's options, never all of a row's."""
    a = rule(s) & s.opt
    a[a.sum(1) >= s.opt.sum(1)] = False
    return a


# ---- positions ----

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def without_sealed(decks):
    """The decks kept for deciding matches are for nothing else: Foundations' by name (sealed.py), another set's by their cards (sealed_lists.py)."""
    import formats
    import sealed
    import sealed_lists
    if not sealed.sealed_names():
        raise SystemExit(f"no list of Foundations' sealed decks at {sealed.MANIFEST}")
    shape = lambda cards: frozenset((n.split(" // ")[0], k) for n, k in cards)   # noqa: E731
    lists = {shape(r["list"].items()) for s, f in formats.FORMATS.items() if "lists" in f.get("sealed", {}) for r in sealed_lists.read(s)}
    return [d for d in sealed.drop(decks) if shape((c["name"], c["count"]) for c in json.loads(Path(d).read_text())["cards"]) not in lists]


def play_positions(net, pool, games, seed, extra, slots=64, splits=("eval", "held")):
    """(Batch, Env): every decision with a choice in the first `games` games that the network plays against itself."""
    from env import OPP_SELF, Env
    import deck_lists
    deck_lists.check_pool(pool)
    decks = [Path(pool).parent / "decks" / f"{x[0]}.json" for x in (ln.split("\t") for ln in Path(pool).read_text().splitlines()[1:]) if x[1] in splits]
    decks = without_sealed(decks)
    if len(decks) < 16:
        raise SystemExit(f"[habits] {pool} has {len(decks)} decks marked {splits}")
    env = Env([str(d) for d in decks], batch=slots, seed=seed, opp=OPP_SELF,
              extra={"search": True, "record": True, "go_net": [str(net)] * 2, "go_threads": int(os.environ.get("CORES") or os.cpu_count()), "split_seats": False, **extra})
    env.bind_search()
    env.bind_record()
    env.bind_record_act()
    env.search_reset()
    parts, begun, ended = [], set(), set()
    keep = []
    while len(keep) < games or not ended.issuperset(keep):   # the first to begin, not the first to end: those would be the short ones
        rows, ends = env.search_rounds(16)
        if rows is not None:
            parts.append(rows)
            begun |= set(rows["game"].tolist())
        ended |= set(ends[0].tolist())
        keep = sorted(begun | ended)[:games]
    a = join(parts)
    env.close()
    return a.select(np.isin(a.a["game"], keep)), env


def join(parts):
    from rollout import Batch
    return Batch({k: np.concatenate([p[k] for p in parts]) for k in parts[0]})


def load_positions(files):
    """One Batch of all the files, games numbered apart, and which file each row is from."""
    from rollout import Batch
    parts, part, metas = [], [], []
    for i, f in enumerate(files):
        z = np.load(f, allow_pickle=False)
        metas.append(json.loads(str(z["meta"])))
        a = {k: z[k] for k in z.files if k != "meta"}
        a["game"] = a["game"] + (i << 48)
        parts.append(a)
        part += [i] * len(a["game"])
    return Batch({k: np.concatenate([p[k] for p in parts]) for k in parts[0]}), np.array(part), metas


def answers(model, batch, rows=512):
    """The network's odds for every option (flat, as the options are stored) and its win chance."""
    import torch
    device = next(model.parameters()).device
    odds, value = np.zeros(int(batch.opt_off[-1]), np.float32), np.zeros(batch.n, np.float32)
    order = np.argsort(batch.a["ntok"], kind="stable")
    with torch.no_grad():
        for i in range(0, batch.n, rows):
            at = np.sort(order[i:i + rows])
            logits, v = model(batch.tensors(at, device))
            p = logits.float().softmax(-1).cpu().numpy()
            n = batch.a["nopt"][at].astype(int)
            odds[np.concatenate([np.arange(batch.opt_off[r], batch.opt_off[r + 1]) for r in at])] = p[np.arange(p.shape[1])[None] < n[:, None]]
            value[at] = (v.float().reshape(-1).cpu().numpy() + 1) / 2
    return odds, value


def network(path, probe, device="cpu"):
    """A .pt of the trainer, or a bot's .orgw."""
    if Path(path).suffix == ".orgw":
        from value_213 import OrgwNet
        return OrgwNet.load(path, device).eval()
    from model import load
    return load(path, probe.spec, probe.cards(), device).eval()


def pad(flat, batch, rows, width):
    out = np.zeros((len(rows), width), np.float32)
    n = batch.a["nopt"][rows].astype(int)
    out[np.arange(width)[None] < n[:, None]] = np.concatenate([flat[batch.opt_off[r]:batch.opt_off[r + 1]] for r in rows])
    return out


def mean_over_games(x, game):
    """Mean of x and its 95% half-width, games being independent and not rows."""
    if not len(x):
        return None, None
    m = float(x.mean())
    _, g = np.unique(game, return_inverse=True)
    s = np.bincount(g, weights=x - m)
    k = len(s)
    return m, float(1.96 * np.sqrt((s ** 2).sum() * k / max(k - 1, 1)) / len(x)) if k > 1 else None


def slopes(s, win, game):
    """What the network's win chance (in points) adds for one more of each thing, in own first main phases from turn 2 (as Neon's table)."""
    on = s.when(True, MAIN1) & (s.turn >= 2)
    side = lambda x: (x * (s.creature & s.own)).sum(1) - (x * (s.creature & ~s.own)).sum(1)   # noqa: E731
    names = ("life up to 10", "life above 10", "opponent's life", "power on the table", "creatures", "cards in hand")
    X = np.stack([np.ones(len(on)), np.minimum(s.life, 10), np.maximum(s.life - 10, 0), s.opp_life, side(s.power), side(np.ones_like(s.power)), s.hand - s.opp_hand], 1)[on]
    if len(X) < 50 or np.linalg.matrix_rank(X) < X.shape[1]:
        return {"positions": int(on.sum())}
    b = np.linalg.lstsq(X, win[on] * 100, rcond=None)[0]
    return {"positions": int(on.sum()), **{k: round(float(v), 2) for k, v in zip(names, b[1:])}}


CHUNK = 2048


def measure(batch, part, sets, card_f, got, names):
    """got: {name: (odds, value)} for each network. A dict of the lines for each set."""
    acc = {}
    facts = {x: [] for x in sets}
    for i in range(0, batch.n, CHUNK):
        rows = np.arange(i, min(i + CHUNK, batch.n))
        s = Seen(batch.tensors_host(rows), card_f)
        width = s.opt.shape[1]
        p = {n: pad(got[n][0], batch, rows, width) for n in names}
        for line, (when, do, way) in lines(s).items():
            for r in np.flatnonzero(when):
                acc.setdefault((sets[part[rows[r]]], line, way), []).append((batch.a["game"][rows[r]], *(float(p[n][r][do[r]].sum()) for n in names)))
        for k, x in enumerate(sets):
            facts[x].append((s, part[rows] == k, rows))
    out = {}
    for x in sets:
        table = {}
        for (y, line, way), v in acc.items():
            if y != x:
                continue
            v = np.array(v, np.float64)
            row = {"positions": len(v), "games": len(np.unique(v[:, 0])), "better": {1: "more", -1: "less", 0: "watch"}[way]}
            for j, n in enumerate(names):
                m, h = mean_over_games(v[:, 1 + j], v[:, 0])
                row[n] = [round(100 * m, 1), None if h is None else round(100 * h, 1)]
                if j:
                    m, h = mean_over_games(v[:, 1] - v[:, 1 + j], v[:, 0])
                    row[f"{names[0]} - {n}"] = [round(100 * m, 1), None if h is None else round(100 * h, 1)]
            table[line] = row
        out[x] = {"lines": table, "win chance": {n: joined_slopes(facts[x], got[n][1], batch) for n in names}}
    return out


def joined_slopes(parts, value, batch):
    class All:
        pass
    keep = [(s, m & s.when(True, MAIN1), rows) for s, m, rows in parts]
    s = All()
    for k in ("turn", "life", "opp_life", "hand", "opp_hand"):
        setattr(s, k, np.concatenate([getattr(x, k)[m] for x, m, _ in keep]))
    T = max(x.power.shape[1] for x, _, _ in keep)
    for k in ("power", "creature", "own"):
        setattr(s, k, np.concatenate([np.pad(getattr(x, k)[m], ((0, 0), (0, T - x.power.shape[1]))) for x, m, _ in keep]))
    s.when = lambda *_: np.ones(len(s.turn), bool)
    rows = np.concatenate([r[m] for _, m, r in keep])
    return slopes(s, value[rows], batch.a["game"][rows])


def wrong_way(report, new, old, least=30):
    """Lines where the new network is on the worse side of the old one, beyond a 99% range: with some 25 lines, a 95% one would often be luck."""
    out = []
    for x, r in report.items():
        for line, row in r["lines"].items():
            d = row.get(f"{new} - {old}")
            if d and d[1] is not None and row["better"] != "watch" and row["positions"] >= least:
                sign = 1 if row["better"] == "more" else -1
                if sign * d[0] + d[1] * 2.576 / 1.96 < 0:
                    out.append(f"{x}: {line}: {row[new][0]}% against {row[old][0]}% ({d[0]:+} points, range {d[1]})")
    return out


def show(report, names):
    text = []
    for x, r in report.items():
        text.append(f"\n{x}\n{'positions':>9} {'better':>6} " + " ".join(f"{n[:16]:>16}" for n in names) + "  play")
        for line, row in r["lines"].items():
            text.append(f"{row['positions']:>9} {row['better']:>6} " + " ".join(f"{row[n][0]:>9}% ±{'?' if row[n][1] is None else row[n][1]:>4}" for n in names) + f"  {line}")
        for n in names:
            text.append(f"  {n}: points of win chance for one more: {r['win chance'][n]}")
    return "\n".join(text)


def main():
    import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=("positions", "report"))
    ap.add_argument("out")
    ap.add_argument("--player")
    ap.add_argument("--pool")
    ap.add_argument("--train-decks", action="store_true", help="positions for making a rival: on the training decks, not the held-out ones")
    ap.add_argument("--set", help="name of the pool's set in the report (its folder's name)")
    ap.add_argument("--games", type=int, default=128)
    ap.add_argument("--seed", type=int, default=7771)
    ap.add_argument("--extra", type=json.loads, default={"all_options": True, "keep_hand": [True, True], "opp_all_options": True}, help="the engine's settings")
    ap.add_argument("--positions", nargs="+", default=[])
    ap.add_argument("--nets", nargs="+", default=[], help="the candidate first, then what it is compared with (the bot to beat last trained)")
    ap.add_argument("--names", nargs="+", default=[])
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if a.do == "positions":
        if not (a.player and a.pool):
            ap.error("--player and --pool")
        batch, _ = play_positions(a.player, a.pool, a.games, a.seed, a.extra, splits=("train",) if a.train_decks else ("eval", "held"))
        meta = {"decks": "train" if a.train_decks else "held out", "set": a.set or Path(a.pool).parent.name, "player": sha(a.player), "pool": sha(a.pool), "games": a.games, "seed": a.seed, "rows": batch.n, "extra": a.extra}
        np.savez(out, meta=json.dumps(meta), **batch.a)
        print("[habits]", json.dumps(meta), flush=True)
        os._exit(0)   # the engine's threads
    if not (a.positions and a.nets) or a.names and len(a.names) != len(a.nets):
        ap.error("--positions and --nets, and a name for each net or none")
    import torch
    import card_rows
    torch.set_num_threads(int(os.environ.get("CORES") or os.cpu_count()))
    probe = card_rows.probe()
    batch, part, metas = load_positions(a.positions)
    names = a.names or [Path(n).stem if Path(n).stem not in ("final", "last") else Path(n).parent.name for n in a.nets]
    if len(set(names)) != len(names):
        ap.error("two nets have one name: use --names")
    got = {n: answers(network(f, probe, a.device), batch) for n, f in zip(names, a.nets)}
    report = measure(batch, part, [m["set"] for m in metas], probe.cards()["card_f"], got, names)
    worse = {n: wrong_way(report, names[0], n) for n in names[1:]}
    out.write_text(json.dumps({"nets": {n: sha(f) for n, f in zip(names, a.nets)}, "positions": metas, "moved the wrong way": worse, "report": report}, indent=1))
    for n, w in worse.items():
        print(f"\nMoved the wrong way against {n}:", *(w or ["nothing clear"]), sep="\n  ")
    print(show(report, names), flush=True)


if __name__ == "__main__":
    main()
