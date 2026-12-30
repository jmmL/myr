"""Head-to-head: python organic/h2h.py RUN_DIR CKPT_A CKPT_B [--pairs 300] [--seed 2027] [--greedy]"""
import argparse, json, sys
from pathlib import Path
import torch
sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, run_decks  # noqa: E402
import cores  # noqa: E402
from model import load  # noqa: E402
from rollout import head_to_head, paired_deals  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("a"); ap.add_argument("b")
ap.add_argument("--pairs", type=int, default=300); ap.add_argument("--seed", type=int, default=2027)
ap.add_argument("--greedy", action="store_true"); ap.add_argument("--threads", type=int, default=None)  # default: CORES if set, else 8
x = ap.parse_args()
cores.threads(x.threads, old=8)
cfg = json.loads((Path(x.run) / "config.json").read_text())
decks, dpairs = run_decks(cfg); n = len(decks)
probe = Env(decks, batch=1); spec, tables = probe.spec, probe.cards(); probe.close()
ms = []
for p in (x.a, x.b):
    m = load(p, spec, tables).eval(); m.set_cache(); ms.append(m)
deals = paired_deals(x.pairs, n, x.seed, dpairs)
r = head_to_head(ms[0], ms[1], decks, deals, "cpu", greedy=x.greedy)
print(json.dumps({"a": x.a, "b": x.b, "greedy": x.greedy, "seed": x.seed, **r}))
