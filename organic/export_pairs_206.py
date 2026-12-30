"""Per-pair scores of 206's no-search matches (and 305-pick's, which are 206's final network) in one folder for analysis.

  draft-zero/.venv/bin/python organic/export_pairs_206.py      # reads finished shards; plays nothing
Writes experiments/data/206-raw-pairs/: pairs/MATCH.csv.gz (pair, deck_a, deck_b, score), matches.tsv, training_log.csv.gz.
"""
import csv
import gzip
import hashlib
import io
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, "organic")
os.environ.setdefault("ORGANIC_LIB", "organic/liborganic-239.dylib")
import numpy as np  # noqa: E402

from avg_201 import _setup, _summary, load_arm  # noqa: E402
from guard_307 import updates  # noqa: E402
from rollout import paired_deals  # noqa: E402

B = Path("organic/runs/206-long-horizon")
A8 = Path("organic/runs/170-retrain-corrected/pick/final.pt")
OUT = Path("experiments/data/206-raw-pairs")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def gz(path, text):
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
        g.write(text.encode())


def main():
    saves = sorted((B / "run/curve").glob("g0*.pt"))
    last, gate = saves[-1], next((B / "run/curve").glob("gate*.pt"))
    M = [(p.stem, B / "score", p.stem, 22061, 5000, p, A8, "206-score") for p in saves[:-1]]
    M += [("final", B / "score", "final", 22061, 20000, last, A8, "305-pick"),
          ("final-vs-2M", B / "score", "final-vs-mid", 22062, 40000, last, gate, "305-pick"),
          ("g00502347-20k", B / "score-early", "g00502347", 22061, 20000, saves[4], A8, "206-early"),
          ("g02001228-new-deals", B / "score-recheck", "gate2m", 22063, 20000, gate, A8, "206-recheck")]
    assert saves[4].stem == "g00502347"
    if (B / "score-level/final-vs-3M_s22064.json").exists():
        M.append(("final-vs-3M", B / "score-level", "final-vs-3M", 22064, 40000, last, B / "run/curve/g03003822.pt", "206-level"))
    decks, dpairs, _, _ = _setup(1)
    (OUT / "pairs").mkdir(parents=True, exist_ok=True)
    rows = []
    for name, d, tag, seed, n, net, opp, job in M:
        s = load_arm(d, tag, seed, n)
        want = json.loads((d / f"{tag}_s{seed}.json").read_text())
        got = _summary(s)
        assert all(got[k] == want[k] for k in ("pairs", "score", "ci95", "sweep", "loss")), (name, got, want)
        deals = paired_deals(n, len(decks), seed, dpairs)[::2]
        t = io.StringIO()
        w = csv.writer(t, lineterminator="\n")
        w.writerow(["pair", "deck_a", "deck_b", "score"])
        for k, ((a, b, _, _), x) in enumerate(zip(deals, s)):
            w.writerow([k, Path(decks[a]).stem, Path(decks[b]).stem, "" if np.isnan(x) else f"{x:g}"])
        gz(OUT / "pairs" / f"{name}.csv.gz", t.getvalue())
        rows.append([name, int(net.stem.lstrip("gate")), net, sha(net), "a8" if opp == A8 else f"206 at {int(opp.stem.lstrip('gate')):,} games", opp, sha(opp), seed,
                     n, got["score"], got["ci95"], got["pair_sd"], got["sweep"], got["loss"], int(np.isnan(s).sum()), job])
    with open(OUT / "matches.tsv", "w") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow("match games_trained net net_sha256 opponent opponent_net opponent_sha256 seed pairs score ci95 pair_sd won_both "
                   "lost_both refused job".split())
        w.writerows(rows)
    log = [{"games_total": r["at"], **{k: v for k, v in r.items() if k != "at"}} for r in updates(B / "run")]   # one row an update that counted
    keys = [k for k in dict.fromkeys(k for r in log for k in r) if all(not isinstance(r.get(k), (dict, list)) for r in log)]
    t = io.StringIO()
    w = csv.DictWriter(t, keys, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(log)
    gz(OUT / "training_log.csv.gz", t.getvalue())
    for r in rows:
        print(r[0], r[1], r[4], r[8], r[9], r[10])
    print(len(log), "log rows:", keys)


if __name__ == "__main__":
    main()
