"""Experiment 054 step A: what lookahead alone adds to an organic checkpoint.

  python organic/searcheval.py RUN_DIR [--ckpt final.pt] [--sims 8,32,100] [--vs raw,g011] [--pairs 300] [--seed 2030]

For each sims value the checkpoint plays through dirac/search (closed list over --belief train decks, no hidden
information; the model is the search's prior, value and bot) against:
  raw   the same checkpoint with no lookahead (sampled policy): the gain from search alone;
  g011  the gym's g011 at --g011-sims (default 100, cpuct 0.5, RootLCB, closed list), as in 053.
Seat-swapped pairs on the run's decks. Results are appended to RUN_DIR/searcheval_s<seed>.jsonl.
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, OPP_NET, OPP_SELF, run_decks  # noqa: E402
from model import load  # noqa: E402
from export_go import export, go_ok  # noqa: E402
from rollout import evaluate_search, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("--ckpt", default="final.pt")
ap.add_argument("--sims", default="8,32,100")
ap.add_argument("--vs", default="raw,g011")
ap.add_argument("--pairs", type=int, default=300)
ap.add_argument("--seed", type=int, default=2030)
ap.add_argument("--batch", type=int, default=128)
ap.add_argument("--threads", type=int, default=4)
ap.add_argument("--net", default=str(ROOT / "runs/gym/baseline-3h/gens/g011/model.dzgw"))
ap.add_argument("--g011-sims", type=int, default=100)
ap.add_argument("--no-go", action="store_true",
                help="answer our model through the Python bridge instead of its Go forward pass (069: same outputs to "
                     "~1e-5; tree search 5.9x faster, half the CPU)")
ap.add_argument("--belief", type=int, default=28366)
ap.add_argument("--belief-pool", default=str(ROOT / "data/fdn/pool.tsv"))
ap.add_argument("--out", default=None)
a = ap.parse_args()
torch.set_num_threads(a.threads)
run = Path(a.run)
cfg = json.loads((run / "config.json").read_text())
decks, dpairs = run_decks(cfg)
n = len(decks)
deals = paired_deals(a.pairs, n, a.seed, dpairs)
probe = Env(decks, batch=1)
spec, tables = probe.spec, probe.cards()
probe.close()
ck = Path(a.ckpt) if Path(a.ckpt).exists() else run / a.ckpt
m = load(ck, spec, tables).eval()
m.set_cache()
out = Path(a.out) if a.out else run / f"searcheval_s{a.seed}.jsonl"
orgw = export(m, ck.with_suffix(".orgw")) if not a.no_go and go_ok() else None
print(json.dumps({"go_net": orgw}), flush=True)


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


for sims in [int(x) for x in a.sims.split(",")]:
    for vs in a.vs.split(","):
        extra = {"sims": sims, "cpuct": 0.5, "opp_belief": a.belief, "opp_belief_pool": a.belief_pool}
        if vs == "raw":
            opp, extra["opp_model_sims"] = OPP_SELF, 0
        elif vs == "g011":
            opp = OPP_NET
            extra.update({"opp_net": a.net, "opp_sims": a.g011_sims, "opp_cpuct": 0.5})
        else:
            raise SystemExit(f"unknown --vs {vs}")
        if orgw:  # model 0 searches; model 1 is the raw seat (vs raw) or unused (g011 answers in Go itself)
            extra["go_net"] = [orgw, orgw]
        t0, c0 = time.time(), cpu()
        e = evaluate_search([m, m], decks, deals, opp, "cpu", batch=a.batch, extra=extra)
        st = e["env_stats"]
        r = {"ckpt": str(ck), "sims": sims, "vs": vs, "g011_sims": a.g011_sims if vs == "g011" else None,
             "belief": a.belief, "pairs": a.pairs, "seed": a.seed, "score": e["score"], "ci95": e["ci95"],
             "sweep_split_loss": e["breakdown"], "games": e["games"], "natural": st["Natural"], "draws": st["Draws"],
             "truncated": st["Truncated"], "searches": st["Searches"], "searched": st["Searched"], "sims_run": st["Sims"],
             "evals_asked": st["Evals"], "cache_hits": st["CacheHits"], "model_evals": e["model_evals"],
             "fallbacks": st["Fallbacks"], "opp_fallbacks": st["OppFallbacks"],
             "go": bool(orgw), "go_evals": st.get("GoEvals", 0), "wall_s": round(time.time() - t0, 1), "cpu_s": round(cpu() - c0, 1)}
        print(json.dumps(r), flush=True)
        with out.open("a") as f:
            f.write(json.dumps(r) + "\n")
