"""Exp 343's reading, fixed before the main run (experiments/2026-12-25_343_instant-timing.md, section 2).

  python3 organic/read_343.py ROWS.jsonl ... [--out result.json]

Every number is win chance x 100. `per cast` is the mean over positions of hold minus cast now; `per game` is the sum over a player's
positions in a game, averaged over players and games: roughly what the player would gain by delaying each such cast until its turn is over. Ranges resample whole source games.
S (search plays the next turns) decides; F (the network alone) screens the split by kind, because it has far more deals."""
import argparse
import collections
import json

import numpy as np

KIND = {k: v for v, ks in {
    "removal": """Abrade;Bake into a Pie;Bite Down;Burst Lightning;Fiery Annihilation;Hero's Downfall;Luminous Rebuke;Make Your Move;Stab;Stroke of
        Midnight;Uncharted Voyage;Broken Wings;Breathe Your Last;Consuming Corruption;Fell the Profane;Flare of Malice;Fowl Strike;Galvanic
        Discharge;Ghostfire Slice;Kozilek's Command;Pyretic Rebirth;Signature Slam;Sink into Stupor;Thraben Charm;Wither and Bloom;
        Run Away Together;Null Elemental Blast""",
    "combat only": "Aetherize;Condemn;Joust Through;Razorgrass Ambush",
    "trick": """Bulk Up;Claws Out;Divine Resilience;Fake Your Own Death;Fleeting Flight;Giant Growth;Goblin Surprise;Snakeskin Veil;Sure Strike;
        Collective Resistance;Gift of the Viper;Legion Leadership;Revitalizing Repast;Siege Smash;Wing It;Inspiring Call""",
    "cards": """Think Twice;Thrill of Possibility;Arcane Epiphany;Fleeting Distraction;Brainsurge;Eviscerator's Insight;Rush of Inspiration;Tune the
        Narrative;Unfathomable Truths;Waterlogged Teachings""",
    "other": "Faebloom Trick;Time Stop;Hidetsugu's Second Rite",
    "counterspell": "An Offer You Can't Refuse;Essence Scatter;Refute;Aether Spike;Flare of Denial",
}.items() for k in (" ".join(x.split()) for x in ks.split(";"))}
PHASE = lambda p: "before combat" if p <= 4 else "combat" if p <= 9 else "after combat"   # kop's steps: main 1 is 3, combat 4 to 9


def load(files):
    games, rows = {}, []
    if len({f.split("/")[-1] for f in files}) < len(files):
        raise SystemExit("the same rows file is named twice")
    for f in files:
        with open(f) as fh:
            for ln in fh:
                try:
                    r = json.loads(ln)
                except json.JSONDecodeError:
                    continue   # a line cut off by the session's end
                if "elig" in r:
                    continue   # the engine's own end-of-game line
                r["g"] = (f.split("/")[-1], r["seed"], r["deal"])
                if r.get("end"):
                    games[r["g"]] = r
                else:
                    rows.append(r)
    return games, [r for r in rows if r["g"] in games]   # whole games only


def est(r, part, a="hold", b="now", half=None):
    """One position's estimate of a minus b."""
    d = r.get(part) or {}
    if a not in d or b not in d:
        return 0.0
    x = np.array(d[a]["r"] or []) - np.array(d[b]["r"] or [])
    if half is not None:
        x = x[half::2]
    if part == "s":
        return float(x.sum()) / r["lam"] * (r["ns"] / len(x) if len(x) else 0)   # deals lost to a crash are made up by the others
    return float(x.mean()) if len(x) else 0.0


def ranges(games, rows, val, z_tail=2.5, B=4000, seed=340):
    """val(r) or None (not counted) -> per cast and per game with 95% ranges, whole games resampled."""
    ix = {g: i for i, g in enumerate(games)}
    s, n = np.zeros(len(ix)), np.zeros(len(ix))
    for r in rows:
        v = val(r)
        if v is not None:
            s[ix[r["g"]]] += v
            n[ix[r["g"]]] += 1
    if not n.sum():
        return None
    rng = np.random.default_rng(seed)
    bs, bn = np.zeros(0), np.zeros(0)
    for _ in range(max(1, B // 2000)):
        w = rng.multinomial(len(ix), np.full(len(ix), 1 / len(ix)), size=2000)
        bs, bn = np.append(bs, w @ s), np.append(bn, w @ n)
    q = lambda x: [round(100 * float(v), 2) for v in np.percentile(x, [z_tail, 100 - z_tail])]
    return {"n": int(n.sum()), "per_cast": round(100 * s.sum() / n.sum(), 2), "cast95": q(bs / np.maximum(bn, 1)),
            "per_game": round(100 * s.sum() / (2 * len(ix)), 2), "game95": q(bs / (2 * len(ix)))}


def read(files):
    games, rows = load(files)
    out = {"games": len(games), "positions": len(rows), "casts_per_player_game": round(len(rows) / 2 / max(len(games), 1), 2),
           "bad_deals": sum(r.get("bad", 0) for r in rows), "s_deals": sum(r["ns"] for r in rows),
           "opp_turn_share": round(sum(g.get("opp", 0) for g in games.values()) / max(1, sum(g.get(k, 0) for g in games.values() for k in ("own", "other", "opp"))), 3)}
    unknown = sorted({r["card"] for r in rows if r["card"] not in KIND})
    if unknown:
        out["unknown_cards"] = unknown
    out["all"] = {p: ranges(games, rows, lambda r: est(r, p)) for p in "sf"}
    out["until_combat_f"] = ranges(games, rows, lambda r: est(r, "f", "hold1") if "hold1" in (r.get("f") or {}) else None)
    groups = collections.OrderedDict()
    for r in rows:
        k = KIND.get(r["card"], "?")
        for g in (k, PHASE(r["phase"]), f"{k}, {PHASE(r['phase'])}"):
            groups.setdefault(g, []).append(r)
    m = len(groups)
    out["split"] = {g: {"f": ranges(games, rs, lambda r: est(r, "f")), "f_strict": ranges(games, rs, lambda r: est(r, "f"), z_tail=2.5 / m, B=40000)["cast95"],
                        "s": ranges(games, rs, lambda r: est(r, "s")), "in_games": len({r["g"] for r in rs})} for g, rs in sorted(groups.items(), key=lambda x: -len(x[1]))}
    for x in out["split"].values():   # section 2's rule for a kind; groups seen in under 50 games can't pass
        x["earns_a_match"] = bool(x["in_games"] >= 50 and x["f_strict"][0] > 0 and x["s"]["per_cast"] > 0)
    cards = collections.Counter(r["card"] for r in rows)
    out["cards"] = {c: {"f": ranges(games, [r for r in rows if r["card"] == c], lambda r: est(r, "f"))} for c, n in cards.most_common(25) if n >= 15}
    # what a player who knew when to hold could gain: positions picked on the even deals, valued on the odd ones and by S
    pick = lambda r: est(r, "f", half=0) >= 0.05
    out["choosing"] = {"held": sum(map(pick, rows)), "f_other_deals": ranges(games, rows, lambda r: est(r, "f", half=1) if pick(r) else None),
                       "s": ranges(games, rows, lambda r: est(r, "s") if pick(r) else None)}
    use = [u for r in rows for u in ((r.get("f") or {}).get("hold", {}).get("use") or [])]
    out["held_card"] = {"on_next_turn": round(np.mean([u == 1 for u in use]), 3), "later": round(np.mean([u > 1 for u in use]), 3),
                        "never": round(np.mean([u < 0 for u in use]), 3)}
    for part in "sf":
        for k in ("casts", "atk"):
            out[f"{part}_{k}"] = {w: round(float(np.mean([x for r in rows for x in ((r.get(part) or {}).get(w) or {}).get(k) or []])), 3) for w in ("now", "hold")}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    by = {s: read([f for f in a.files if f.split("/")[-1].startswith(s)]) for s in ("fdn", "mh3") if any(f.split("/")[-1].startswith(s) for f in a.files)}
    txt = json.dumps(by, indent=1)
    if a.out:
        open(a.out, "w").write(txt)
    print(txt)
