"""Exp 327's cross-seed matches, read as experiments/analysis/327_cross_2026-12-25/PLAN.md says.

  python organic/read_327x.py BASE     # reads BASE/cross/*.json and the training logs, writes BASE/cross/result.json
"""
import json
import math
import sys
from pathlib import Path

TAGS, SETS = ("w1n2", "w2n1", "w1w2", "n1n2"), ("fdn", "mh3")


def decisions(base, arm, seed):
    """Decisions stored over the five legs of one training run, or None if a log isn't there."""
    total = 0
    for leg in ("g050", "g100", "g150", "g200", "g250"):
        f = base / f"{arm}_s{seed}" / leg / "log.jsonl"
        if not f.exists():
            return None
        rows = [json.loads(x) for x in open(f) if x.startswith('{"update"')]
        total += rows[-1]["rows_total"]
    return total


def main(base):
    m = {(t, s): json.loads((base / "cross" / f"{t}_{s}_s32751.json").read_text()) for t in TAGS for s in SETS}
    lead = {k: 100 * (r["score"] - 0.5) for k, r in m.items()}
    avg = {t: (lead[t, "fdn"] + lead[t, "mh3"]) / 2 for t in TAGS}
    sigma = math.sqrt((avg["w1w2"] ** 2 + avg["n1n2"] ** 2) / 4)
    ratio = {}
    for s in (1, 2):
        w, n = decisions(base, "with", s), decisions(base, "without", s)
        ratio[s] = f"{w / n:.3f}" if w and n else "n/a"
    text = f"diagnostic, sigma {sigma:.2f};" + "".join(f" {t} f{lead[t, 'fdn']:+.1f} m{lead[t, 'mh3']:+.1f};" for t in TAGS)
    text += f" decisions with/without s1 {ratio[1]} s2 {ratio[2]}"

    def cross(s):   # the two with-against-without pairings together
        r = [m[t, s] for t in ("w1n2", "w2n1")]
        return {"score": round(sum(x["score"] for x in r) / 2, 5), "ci95": round(math.hypot(*(x["ci95"] for x in r)) / 2, 5)}

    out = {"verdict": text, "pairs": min(r["pairs"] for r in m.values()), "fdn": cross("fdn"), "mh3": cross("mh3"),
           "leads": {f"{t}_{s}": round(v, 3) for (t, s), v in lead.items()}, "sigma": round(sigma, 3), "decisions_with_over_without": ratio}
    (base / "cross" / "result.json").write_text(json.dumps(out, indent=1))
    print("[327x] read: written")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
