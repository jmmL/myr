"""Exp 334: which matches its saves play, and what they say (experiments/2026-12-25_334_scaling-8m.md, section 4).

  plan RUN OUT      the saves RUN/curve holds -> OUT/plan.tsv: tag, network, opponent, pairs, seed, set
  read OUT          the finished matches -> OUT/result.json and a few lines
Late = the last three saves; mid = for each the nearest save to half its games that isn't taken yet: 8.0, 7.75 and 7.5 million against 4.0, 3.75
and 3.5 on the 250,000 grid. A run that ends early is read the same way at its own length.
"""
import json
import math
import sys
from pathlib import Path

START, A9X = "organic/runs/301-mh3-joint-more/K2/final.pt", "organic/runs/308-mh3-next/206x.pt"   # 206x.pt: a9's and a10's network in the MH3 format
SETS, N0, RATE = ("fdn", "mh3"), {"fdn": 2.29, "mh3": 1.37}, {"fdn": 19.0, "mh3": 21.0}   # million games behind the start, Elo a doubling
WOBBLE = 1.3   # Elo by which one save strays from the trend (206's saves)
ELO = 400 / math.log(10)


def elo(p):
    return ELO * math.log(p / (1 - p))


def gain(x, s):
    """Steady growth: Elo over the start after x million games of this run, half of them on each set."""
    return RATE[s] * math.log2(1 + x / 2 / N0[s])


def pick(run: Path):
    saves = sorted((int(p.stem[1:]), p) for p in (run / "curve").glob("g0*.pt"))
    late, used, out = saves[-3:], set(), []
    for g, p in reversed(late):
        h = min((x for x in saves[:-3] if x[0] not in used), key=lambda x: abs(x[0] - g / 2))
        used.add(h[0])
        out.append(((g, p), h))
    return out


def plan(run: Path, out: Path):
    rows, pairs = [], pick(run)
    for i, ((g, late), (h, mid)) in enumerate(pairs):
        for j, s in enumerate(SETS):
            seed = 33410 + 10 * i + j
            rows += [(f"late{i}-{s}", late, mid, 15000, seed, s), (f"midstart{i}-{s}", mid, START, 10000, seed + 100, s),
                     (f"latestart{i}-{s}", late, START, 10000, seed + 100, s)]
    rows.append(("a9-fdn", pairs[0][0][1], A9X, 20000, 33490, "fdn"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan.tsv").write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))
    (out / "saves.json").write_text(json.dumps([[a[0], b[0]] for a, b in pairs]))


def read(out: Path):
    saves = [[x / 1e6 for x in p] for p in json.loads((out / "saves.json").read_text())]
    res = {}

    def one(tag):
        f, = out.glob(f"{tag}_s*.json")
        r = json.loads(f.read_text())
        return elo(r["score"]), ELO * r["ci95"] / 1.96 / (r["score"] * (1 - r["score"]))

    def group(kind, ends, wob):   # mean Elo of a group of matches a set, its standard error, and what steady growth predicts
        a = {}
        for s in SETS:
            v = [one(f"{kind}{i}-{s}") for i in range(3)]
            a[s] = {"elo": sum(x for x, _ in v) / 3, "se": math.sqrt(sum(e * e for _, e in v) / 9 + wob),
                    "steady": sum(gain(b, s) - (gain(a_, s) if a_ else 0) for a_, b in ends) / 3}
        a["both"] = {"elo": (a["fdn"]["elo"] + a["mh3"]["elo"]) / 2, "se": math.hypot(a["fdn"]["se"], a["mh3"]["se"]) / 2,
                     "steady": (a["fdn"]["steady"] + a["mh3"]["steady"]) / 2}
        return a
    w2 = WOBBLE ** 2
    res["late against mid"] = group("late", [(m, g) for g, m in saves], 2 * w2 / 3)
    res["mid against the start"] = group("midstart", [(0, m) for _, m in saves], w2 / 3 + w2)
    res["late against the start"] = group("latestart", [(0, g) for g, _ in saves], w2 / 3 + w2)
    e, se = one("a9-fdn")
    res["last save against a9's network, Foundations"] = {"elo": e, "se": se}
    b = res["late against mid"]["both"]
    lo, hi = b["elo"] - 1.96 * b["se"], b["elo"] + 1.96 * b["se"]
    res["reading"] = ("lost strength" if hi < 0 else "undecided" if lo <= 0 and hi >= b["steady"] else "no growth to be seen" if lo <= 0
                      else "still growing, slower than steady growth" if hi < b["steady"] else "steady growth fits" if lo <= b["steady"] else "faster than steady growth")
    res["saves"] = saves
    (out / "result.json").write_text(json.dumps(res, indent=1))
    for k, v in res.items():
        for s, x in (v.items() if isinstance(v, dict) and "both" in v else []):
            print(f"[334] {k}, {s}: {x['elo']:+.1f} +- {1.96 * x['se']:.1f} Elo; steady growth {x['steady']:+.1f}")
    print(f"[334] a9's network, Foundations: {e:+.1f} +- {1.96 * se:.1f} Elo\n[334] reading: {res['reading']}")


if __name__ == "__main__":
    plan(Path(sys.argv[2]), Path(sys.argv[3])) if sys.argv[1] == "plan" else read(Path(sys.argv[2]))
