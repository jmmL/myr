"""Score organic checkpoints on fresh seat-swapped deals against random and hbot.

  python organic/evalckpt.py RUN_DIR [--last 5] [--pairs 300] [--seed 2026] [--greedy-final]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, sample_decks, OPP_HBOT, OPP_RANDOM, run_decks  # noqa: E402
from model import load  # noqa: E402
from rollout import evaluate, paired_deals  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("--last", type=int, default=5)
ap.add_argument("--pairs", type=int, default=300)
ap.add_argument("--seed", type=int, default=2026)
ap.add_argument("--greedy-final", action="store_true")
ap.add_argument("--threads", type=int, default=8)
a = ap.parse_args()
torch.set_num_threads(a.threads)
run = Path(a.run)
cfg = json.loads((run / "config.json").read_text())
decks, pairs = run_decks(cfg)
n = len(decks)
deals = paired_deals(a.pairs, n, a.seed, pairs)
probe = Env(decks, batch=1)
spec, tables = probe.spec, probe.cards()
probe.close()
cks = sorted((run / "ckpt").glob("u*.pt"))[-a.last:]
out = []
for ck in cks:
    m = load(ck, spec, tables).eval()
    m.set_cache()
    r = {"ckpt": ck.name}
    for name, opp in (("hbot", OPP_HBOT), ("random", OPP_RANDOM)):
        e = evaluate(m, decks, deals, opp, "cpu")
        r[name], r[name + "_ci"], r["land_drop"] = e["score"], e["ci95"], e["land_drop"]
    if a.greedy_final and ck == cks[-1]:
        e = evaluate(m, decks, deals, OPP_HBOT, "cpu", greedy=True)
        r["hbot_greedy"], r["hbot_greedy_ci"] = e["score"], e["ci95"]
    print(json.dumps(r), flush=True)
    out.append(r)
w = np.mean([r["hbot"] for r in out])
print(json.dumps({"window_hbot": w, "window_random": float(np.mean([r["random"] for r in out])), "pairs": a.pairs,
                  "seed": a.seed, "ckpts": [r["ckpt"] for r in out]}))
(run / f"eval_window_s{a.seed}.json").write_text(json.dumps(out, indent=1))
