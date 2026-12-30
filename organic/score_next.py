"""Plays and reads the matches after a long run on exp 355's package (exps 308 and 312): networks alone, no search.

  score_next.py --plan organic/matches/308-go-on.json --out DIR --net final=RUN/latest.pt --saves RUN/curve --net prev=FILE.pt --net c1=FILE.pt
  score_next.py --plan ... --out DIR --read      the verdict again from the matches that are there

Every network needs the card rows of the run's engine (run_355.sh score makes c1's: score/c1.pt). avg5, the average of the last five saves in --saves,
is made here. Played matches are kept, and refused if a network, the engine, the decks or the plan has changed. Run it in 355's launch checkout, with
ORGANIC_LIB and GORGE_CARDS from the run's engine package. SHRINK=n: a rehearsal with 1/n of the pairs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

ORG = Path(__file__).resolve().parent
ROOT = ORG.parent
SETS = ("mh3", "fdn")
ELO = 400 / math.log(10) * 4   # Elo for a small lead, per unit of match score


def elo(score):
    return 400 * math.log10(score / (1 - score))


def usual_gain(before, games, per_doubling=20.8):
    """Elo that our 64-wide network gains from that many more games (206 and 334: 20.8 a doubling of all its games)."""
    return per_doubling * math.log2((before + games) / before)


def read(plan, got):
    """got: {match: {score, ci95}}. The average of the two sets for each pair of networks the plan names, and its verdict."""
    out = {}
    for name in plan["read"]:
        r = [got[f"{name}-{s}"] for s in SETS]
        avg, ci = sum(x["score"] for x in r) / 2, math.sqrt(sum(x["ci95"] ** 2 for x in r)) / 2
        out[name] = {"average": round(avg, 5), "ci95": round(ci, 5), "elo": round(elo(avg), 1), "elo95": round(ELO * ci, 1),
                     "sets": {s: [x["score"], x["ci95"]] for s, x in zip(SETS, r)}}
    m = out[plan["decides"]]
    need = plan["average_low_end_over"]
    low = [s for s, (x, ci) in m["sets"].items() if x + ci < plan["set_high_end_not_under"]]
    out["verdict"] = {"candidate": m["average"] - m["ci95"] > need and not low, "low_end": round(m["average"] - m["ci95"], 5), "needed_over": need, "sets_too_low": low}
    if "usual" in plan:   # exp 312: the same graphics-card hours spent on the 64-wide network
        u = plan["usual"]
        usual = usual_gain(u["games_before"], u["narrow_games_in_the_same_hours"], u.get("elo_per_doubling", 20.8))
        g, e = out[u["match"]]["elo"], out[u["match"]]["elo95"]
        out["against_the_usual_width"] = {"gain_elo": g, "elo95": e, "usual_gain_elo": round(usual, 1), "price_of_slower_moves_elo": u["price_of_slower_moves_elo"],
                                          "lead_elo": round(g - usual - u["price_of_slower_moves_elo"], 1)}
        out["verdict"]["keep_the_width"] = g - e > usual + u["price_of_slower_moves_elo"]
    return out


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--net", action="append", default=[], help="name=file.pt")
    ap.add_argument("--saves", type=Path)
    ap.add_argument("--read", action="store_true")
    a = ap.parse_args()
    plan, out = json.loads(a.plan.read_text()), a.out.resolve()
    if "SET-ME" in plan.get("usual", {}).values():
        sys.exit(f"{a.plan} still holds a SET-ME")
    result = lambda name: out / f"{name}_s{plan['matches'][name][2]}.json"
    if not a.read:
        import decks_355
        setup = json.loads(decks_355.SETUP.read_text())
        out.mkdir(parents=True, exist_ok=True)
        nets = dict(x.split("=", 1) for x in a.net)
        if a.saves:
            last = sorted(a.saves.glob("g[0-9]*.pt"))[-5:]
            if len(last) < 5:
                sys.exit(f"{a.saves} holds {len(last)} saves, five are needed")
            if not (out / "avg5.pt").exists() or not (out / "made_with.json").exists():
                import avg_saves
                avg_saves.average(out / "avg5.partial", last)
                (out / "avg5.partial").replace(out / "avg5.pt")
            nets["avg5"] = str(out / "avg5.pt")
        if missing := {n for m in plan["matches"].values() for n in m[3:]} - set(nets):
            sys.exit(f"--net is missing for {sorted(missing)}")
        shrink = int(os.environ.get("SHRINK", 1))
        made = {"averaged": [sha(f) for f in last] if a.saves else [], **{n: sha(f) for n, f in sorted(nets.items())}, "engine": sha(os.environ["ORGANIC_LIB"]), "lists": setup["lists_sha256"],
                "matches": plan["matches"], "shrink": shrink}
        note = out / "made_with.json"
        if note.exists() and json.loads(note.read_text()) != made:
            sys.exit(f"{out} holds matches of other networks, another engine, decks or plan: move it away first")
        note.write_text(json.dumps(made, indent=1))
        decks_355.held(setup, out / "decks")
        old = {"old-mh3": str(ROOT / "draft-zero/data/gorge-mh3/pool.tsv")}
        for name, (pool, pairs, seed, new, opp) in plan["matches"].items():
            if result(name).exists():
                continue
            env = dict(os.environ, PY=sys.executable, MATCH_EXTRA=json.dumps(setup["match_extra"]), ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1",
                       MATCH_DECK_POOL=old.get(pool) or str(out / "decks" / pool / "pool.tsv"))
            env.setdefault("ORGANIC_GONET", "vec" if sys.platform == "linux" else "vecblas")
            subprocess.run(["bash", "organic/raw_match.sh", name, str(Path(nets[new]).resolve()), str(Path(nets[opp]).resolve()), str(max(1, pairs // shrink)),
                            str(seed), str(out)], cwd=ROOT, env=env, check=True)
    got = {n: json.loads(result(n).read_text()) for n in plan["matches"]}
    r = read(plan, got)
    shrunk = json.loads((out / "made_with.json").read_text())["shrink"]
    if shrunk > 1:
        r["verdict"] = f"none: a rehearsal with 1/{shrunk} of the pairs"
    r["other"] = {n: [x["score"], x["ci95"]] for n, x in got.items() if n not in {f"{x}-{y}" for x in plan["read"] for y in SETS}}
    (out / "result.json").write_text(json.dumps(r, indent=1) + "\n")
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
