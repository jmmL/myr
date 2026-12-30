"""Time a3 + search one game at a time with the model answered by PyTorch (the Go-Python bridge) or by the Go
forward pass (069, Config.GoNet), interleaved deal by deal so both modes share the machine's load. Also reports each
game's result per mode: the Go pass equals PyTorch to ~1e-5, so games should match unless a near-tie flips.

  ORGANIC_LIB=organic/liborganic-069.dylib python organic/time_gonet.py organic/runs/055-wide \
      --orgw organic/runs/069-speed/a3.orgw --sims 560 --pairs 2 [--playout 144 --playout-rows 128]

Our seat (model 0) searches; the other seat plays a3's raw policy (no search).
"""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, OPP_SELF, run_decks  # noqa: E402
from model import load  # noqa: E402
from rollout import evaluate_search, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("--orgw", required=True)
ap.add_argument("--ckpt", default="final.pt")
ap.add_argument("--sims", type=int, default=560)
ap.add_argument("--playout", type=int, default=0, help="play-outs per candidate (060's search) instead of the tree")
ap.add_argument("--playout-rows", type=int, default=128)
ap.add_argument("--pairs", type=int, default=2)
ap.add_argument("--seed", type=int, default=2034)
ap.add_argument("--threads", type=int, default=1)
ap.add_argument("--lockstep", type=int, default=1, help="pairs played side by side in one call (evals: check1s plays a chunk of deals at once)")
ap.add_argument("--rounds", type=int, default=1, help="repeat the mode order reversed on alternate rounds")
ap.add_argument("--modes", nargs="+", default=["py", "go"], help="py, go, goN (N play-out goroutines)")
a = ap.parse_args()
torch.set_num_threads(a.threads)
run = Path(a.run)
cfg = json.loads((run / "config.json").read_text())
decks, dpairs = run_decks(cfg)
deals = paired_deals(a.pairs, len(decks), a.seed, dpairs)
probe = Env(decks, batch=1)
spec, tables = probe.spec, probe.cards()
probe.close()
m = load(run / a.ckpt, spec, tables).eval()
m.set_cache()
orgw = str(Path(a.orgw).resolve())
tot = {md: [0.0, 0, 0, 0.0] for md in a.modes}  # wall, sims, searched, cpu s
results = {md: [] for md in a.modes}
def cpu_s():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


L = a.lockstep
for k in range(a.pairs // L * a.rounds):
    j = k % (a.pairs // L)
    dl = deals[2 * L * j: 2 * L * (j + 1)]
    for md in (a.modes if (k // (a.pairs // L)) % 2 == 0 else a.modes[::-1]):
        extra = {"sims": a.sims, "cpuct": 0.5, "opp_belief": 28366,
                 "opp_belief_pool": str(ROOT / "draft-zero/data/gorge/pool.tsv"), "opp_model_sims": 0}
        batch = len(dl)
        if a.playout:
            extra.update(playout=a.playout, playout_rows=a.playout_rows, playout_tau=0.02)
            batch = len(dl) * (1 + a.playout_rows)
        if md.startswith("go"):  # go, go4, ...: Go network, play-out rows on that many goroutines
            extra["go_net"] = [orgw, orgw]
            extra["go_threads"] = int(md[2:] or 1)
        t0, c0 = time.perf_counter(), cpu_s()
        e = evaluate_search([m, m], decks, dl, OPP_SELF, "cpu", batch=batch, extra=extra)
        w, c = time.perf_counter() - t0, cpu_s() - c0
        st = e["env_stats"]
        nsearch = st["PoDecisions"] if a.playout else st["Searched"]
        work = st["PoEvals"] + st["PoPlayouts"] if a.playout else st["Sims"]
        tot[md][0] += w
        tot[md][1] += work
        tot[md][2] += nsearch
        tot[md][3] += c
        results[md].append(e["breakdown"])
        print(json.dumps({"pair": k, "mode": md, "wall_s": round(w, 2), "searched": nsearch, "work": work,
                          "go_evals": st.get("GoEvals", 0), "decisions": st["Decisions"], "breakdown": e["breakdown"],
                          "cpu_s": round(c, 1), "ms_per_search": round(1000 * w / max(nsearch, 1), 1)}), flush=True)
for md, (w, s, n, c) in tot.items():
    print(json.dumps({"mode": md, "total_wall_s": round(w, 1), "total_cpu_s": round(c, 1), "work_per_s": round(s / w),
                      "ms_per_searched_decision": round(1000 * w / max(n, 1), 1), "results": results[md]}), flush=True)
