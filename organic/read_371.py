"""Exp 371's reading, fixed before the main run (experiments/2026-12-28_371_before-or-after-combat.md, section 3).

  python3 organic/read_371.py ROWS.jsonl ... [--out result.json]

Every number is win chance x 100: casting the card after combat minus casting it before, as c1 chose. `per cast` is the mean over
positions; `per game` the sum over one player's positions in a game: what that player would gain by moving each such cast behind combat.
S (search plays the rest of the turn, then the network finishes) decides; F (the network alone) is more precise but leans to casting now.
`both` is the plain average of the two sets. Ranges resample whole source games, each set by itself; a kind's strict range allows for all kinds."""
import argparse
import collections
import json

import numpy as np

from after_371 import KINDS

SETS = ("fdn", "mh3")
MIN_GAMES = 50   # a kind seen in fewer games of both sets together can't pass
B = 20000


def load(files):
    """{set: ({game: end row}, [positions of whole games])}"""
    out = {k: ({}, []) for k in SETS}
    if len({f.split("/")[-1] for f in files}) < len(files):
        raise SystemExit("the same rows file is named twice")
    for f in files:
        name = f.split("/")[-1]
        games, rows = out[next(k for k in SETS if f"{k}-" in name)]
        done = set()
        with open(f) as fh:
            for ln in fh:
                try:
                    r = json.loads(ln)
                except json.JSONDecodeError:
                    continue   # cut off by the session's end
                g = (name, r["deal"])
                if "elig" in r:   # the engine's own line for a finished game
                    done.add(g)
                elif r.get("end"):
                    games[g] = r
                else:
                    rows.append({**r, "g": g})
        for g in [g for g in games if g[0] == name and g not in done]:   # stopped by a crash
            del games[g]
    return {k: (g, [r for r in rows if r["g"] in g]) for k, (g, rows) in out.items()}


def gain(r, part, a="after", half=None):
    """One position's estimate of way a minus now, scaled up for the positions and deals that weren't drawn."""
    d = r.get(part)
    if not d:
        return 0.0
    x = np.array(d[a]["r"] or []) - np.array(d["now"]["r"] or [])
    if half is not None:
        x = x[half::2]
    if not len(x):
        return 0.0
    return float(x.mean()) * (r["ns"] / r["lam"] if part == "s" else 1.0) / r["w"]   # deals lost to a crash are made up by the others


class Ranges:
    """Estimates with ranges from the same resampled games throughout, so that sets and kinds can be added up."""

    def __init__(self, games, seed):
        self.ix = {g: i for i, g in enumerate(games)}
        n = len(self.ix)
        rng = np.random.default_rng(seed)
        self.w = np.concatenate([rng.multinomial(n, np.full(n, 1 / n), size=1000).astype(np.float32) for _ in range(B // 1000)]) if n else None

    def sums(self, rows, val):
        s, n = np.zeros(len(self.ix)), np.zeros(len(self.ix))
        for r in rows:
            v = val(r)
            if v is not None:
                s[self.ix[r["g"]]] += 100 * v
                n[self.ix[r["g"]]] += 1 / r["w"]
        return s, n

    def get(self, rows, val):
        """(per game, its draws), (per cast, its draws)"""
        s, n = self.sums(rows, val)
        bs, bn = self.w @ s, self.w @ n
        k = 2 * len(self.ix)
        return (s.sum() / k, bs / k), (s.sum() / max(n.sum(), 1e-9), bs / np.maximum(bn, 1e-9))


def show(x, tail=2.5):
    return {"est": round(float(x[0]), 2), "range": [round(float(v), 2) for v in np.percentile(x[1], [tail, 100 - tail])]}


def mean(xs):
    return np.mean([m for m, _ in xs]), np.mean([b for _, b in xs], axis=0)


def verdict(k, m):
    """The rule for a kind, fixed before the run. k: S per cast with the strict range, F per game, and games seen."""
    if k["games"] < MIN_GAMES:
        return "too few to say"
    if k["s_strict"][0] > 0 and k["s_game"]["est"] >= m:
        return "wait: earns a match"
    if k["s_strict"][0] > 0:
        return "wait, but a small gain: see together"
    if k["s_strict"][1] < 0:
        return "cast before combat"
    if k["s_game"]["range"][1] < m:
        return "no gain worth a match"
    return "unclear"


WORTH = 0.5   # points a game: the smallest gain worth a match


def habit(games):
    """How c1 casts: share before combat of its sorcery-speed casts in its own two main phases."""
    out = {}
    for name, ok in (("turns with an attack", lambda c: c["a"]), ("a creature could attack", lambda c: c["r"]), ("all turns", lambda c: True)):
        for kind in (*KINDS, None):
            per = []
            for g in games.values():
                cs = [c for c in g["casts"] or [] if ok(c) and c["p"] in (3, 10) and kind in (None, c["k"])]
                per.append((sum(c["p"] == 3 for c in cs), len(cs)))
            a = np.array(per, float).reshape(-1, 2)
            n = a[:, 1].sum()
            if n:
                p = a[:, 0].sum() / n
                e = 1.96 * np.sqrt(((a[:, 0] - p * a[:, 1]) ** 2).sum()) / n
                out.setdefault(name, {})[KINDS.get(kind, "all")] = {"before_combat_pct": round(100 * p, 1), "+-": round(100 * e, 1), "casts": int(n), "a_player_a_game": round(n / 2 / len(a), 2)}
    return out


def played(q):
    """What the seat did, for one kind and set. A held seat should attack about as much with plain creatures: else it isn't timing that is measured."""
    if not q:
        return None
    use = collections.Counter(u for d in q for u in d["after"]["use"])
    n = sum(use.values())
    out = {"held_card": {"after_combat": round(use[1] / n, 3), "later_turn": round(use[2] / n, 3), "never": round(use[-1] / n, 3), "left": round(sum(d["after"].get("skip", 0) for d in q) / n, 3)}}
    for w in ("now", "after"):
        out[w] = {"attackers": round(float(np.mean([np.mean(d[w]["atk"]) for d in q])), 2), "other_casts_before": round(float(np.mean([d[w]["pre"] / len(d[w]["r"]) for d in q])), 2)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    data, out, R = load(a.files), {}, {}
    for i, s in enumerate(SETS):
        games, rows = data[s]
        R[s] = Ranges(games, 371 + i)
        out[s] = {"games": len(games), "positions": len(rows), "bad_deals": sum(r.get("bad", 0) for r in rows), "s_deals": sum(r["ns"] for r in rows),
                  "left_out_mana_floating": sum(g.get("pool", 0) for g in games.values()), "hours": round(sum(g["sec"] for g in games.values()) / 3600, 1), "habit": habit(games),
                  "play": {name: {part: played([r[part] for r in rows if r["kind"] == k and r.get(part) and r[part]["now"]["r"]]) for part in "fs"} for k, name in KINDS.items()}}
    both = [s for s in SETS if data[s][0]]
    tail = 2.5 / len(KINDS)

    def every(pick, tail=2.5):
        """S and F for the positions pick wants, on each set and on average."""
        e = {}
        for part, way in (("s", "after"), ("f", "after"), ("f", "free")):
            name = part if way == "after" else "f_free"
            got = [R[s].get([r for r in data[s][1] if pick(r)], lambda r: gain(r, part, way)) for s in both]
            for s, (g, c) in zip(both, got):
                e[f"{name}_game_{s}"], e[f"{name}_cast_{s}"] = show(g), show(c)
            g = mean([x[0] for x in got])
            e[f"{name}_game"] = show(g)
            if part == "s":
                e["s_strict"] = show(g, tail)["range"]
            n = [R[s].sums([r for r in data[s][1] if pick(r)], lambda r: 0.0)[1].sum() / 2 / len(R[s].ix) for s in both]
            e["casts_a_game"] = round(float(np.mean(n)), 2)
        e["games"] = sum(len({r["g"] for r in data[s][1] if pick(r)}) for s in both)
        return e

    out["all"] = every(lambda r: True)
    out["kinds"] = {}
    for k, name in KINDS.items():
        e = out["kinds"][name] = every(lambda r, k=k: r["kind"] == k, tail)
        e["verdict"] = verdict(e, WORTH)
    # kinds that clearly gain but too little each: the rule for all of them together
    won = [k for k, name in KINDS.items() if out["kinds"][name]["games"] >= MIN_GAMES and out["kinds"][name]["s_strict"][0] > 0]
    out["together"] = {"kinds": [KINDS[k] for k in won], "s_game": show(mean([R[s].get([r for r in data[s][1] if r["kind"] in won], lambda r: gain(r, "s"))[0] for s in both]))}
    out["together"]["earns_a_match"] = bool(won) and out["together"]["s_game"]["est"] >= WORTH
    # knowing which single casts should wait: picked on half of F's deals (waiting at least 5 points better), valued on the other half and by S
    pick = lambda r: gain(r, "f", half=0) * r["w"] >= 0.05   # noqa: E731
    out["choosing"] = {"share": round(float(np.mean([pick(r) for s in both for r in data[s][1]])), 3)}
    for name, val in (("f_other_deals", lambda r: gain(r, "f", half=1)), ("s", lambda r: gain(r, "s"))):
        out["choosing"][name] = show(mean([R[s].get([r for r in data[s][1] if pick(r)], val)[0] for s in both]))
    cards = collections.Counter((r["card"], s) for s in both for r in data[s][1])
    out["cards"] = {f"{c} ({s})": {"n": n, "f_cast": show(R[s].get([r for r in data[s][1] if r["card"] == c], lambda r: gain(r, "f"))[1])}
                    for (c, s), n in cards.most_common(40) if n >= 20}
    txt = json.dumps(out, indent=1)
    if a.out:
        open(a.out, "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
