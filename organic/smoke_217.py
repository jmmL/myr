"""Exp 217 smoke: a padded network on the union pool plays FDN exactly as the original does on the FDN pool.

  ORGANIC_LIB=organic/liborganic-217.dylib python organic/smoke_217.py ORIG.pt PADDED.pt --pairs 64 --out OUT.json

Two Envs in lockstep on the same held-out FDN deals: ORIG on pool fdn, PADDED on pool fdnblb. At every step it checks
that both Envs give the same observation (every buffer, so card ids, options and game state agree) and that both
networks give the same move odds; the move is sampled once (seeded) from ORIG's odds and played in both. Also checks
the per-card vectors of the shared rows and that the games end the same way. Exit 1 on any difference.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import OBS_KEYS, OPP_SELF, Env, run_decks  # noqa: E402
from model import load, to_tensors  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = "organic/runs/080-a5/L"  # the a-line's held-out eval decks (as avg_201.py)


@torch.inference_mode()
def blb_games(o, model) -> dict:
    """The padded net plays itself on held-out BLB decks (draft-zero/data/gorge-blb, written by census_217.py): the
    union pool deals and plays BLB cards end to end, new cards read from rules features alone."""
    pool = ROOT / "draft-zero/data/gorge-blb/pool.tsv"
    if not pool.exists():
        return {"skipped": "no BLB deck pool yet"}
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"][:64]
    from rollout import paired_deals
    deals = paired_deals(o.blb_games // 2, len(decks), o.seed + 1, None)
    env = Env(decks, batch=min(64, len(deals)), opp=OPP_SELF, deals=deals, mulligans=2, extra={"set": o.set})
    gen = torch.Generator().manual_seed(o.seed + 1)
    obs, acts, ended, turns, decisions = env.reset(), np.zeros(min(64, len(deals)), np.int32), 0, 0, 0
    codes = Counter()
    while obs["active"].any():
        idx = np.nonzero(obs["active"])[0]
        logits, _ = model(to_tensors(obs, idx, "cpu"))
        acts[:] = 0
        acts[idx] = torch.multinomial(torch.softmax(logits.float(), -1), 1, generator=gen).squeeze(1).numpy()
        decisions += len(idx)
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            ended += 1
            turns += int(obs["end_turns"][i])
            codes[int(obs["end_code"][i])] += 1
    env.close()
    return {"want": len(deals), "games": ended, "decisions": decisions, "mean_turns": round(turns / max(ended, 1), 2),
            "end_codes": dict(codes), "decks": len(decks)}


@torch.inference_mode()
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("padded")
    ap.add_argument("--set", default="fdnblb")
    ap.add_argument("--pairs", type=int, default=64)
    ap.add_argument("--seed", type=int, default=21700)
    ap.add_argument("--tol", type=float, default=1e-5)
    ap.add_argument("--out", default=None)
    ap.add_argument("--blb-games", type=int, default=40, help="then this many games of PADDED vs itself on BLB decks")
    o = ap.parse_args()
    torch.set_num_threads(1)
    from rollout import paired_deals
    cfg = json.loads((ROOT / RUN / "config.json").read_text())
    decks, dpairs = run_decks(cfg)
    deals = paired_deals(o.pairs, len(decks), o.seed, dpairs)
    batch = min(128, len(deals))
    envs = [Env(decks, batch=batch, opp=OPP_SELF, deals=deals, mulligans=2, extra={"set": s}) for s in ("fdn", o.set)]
    names = [list(e.spec["names"]) for e in envs]
    n0 = len(names[0])
    models = [load(p, e.spec, e.cards()).eval() for p, e in zip((o.orig, o.padded), envs)]
    for m in models:
        m.set_cache()
    res = {"pairs": o.pairs, "seed": o.seed, "pool_rows": [len(n) for n in names], "failures": []}
    fail = res["failures"]
    if names[1][:n0] != names[0]:
        fail.append("union pool does not extend the fdn pool row for row")
    c0, c1 = models[0]._cards[0], models[1]._cards[0]
    res["card_vec_max_diff"] = float((c0 - c1[: c0.shape[0]]).abs().max())
    if res["card_vec_max_diff"] > o.tol:
        fail.append(f"card vectors differ on shared rows: {res['card_vec_max_diff']}")
    gen = torch.Generator().manual_seed(o.seed)
    obs = [e.reset() for e in envs]
    acts = np.zeros(batch, np.int32)
    steps = decisions = 0
    max_lp = 0.0
    ends = [{}, {}]
    t0 = time.time()
    while obs[0]["active"].any() or obs[1]["active"].any():
        for k in OBS_KEYS:
            if not np.array_equal(obs[0][k], obs[1][k]):
                fail.append(f"step {steps}: observation '{k}' differs")
                break
        if fail:
            break
        idx = np.nonzero(obs[0]["active"])[0]
        acts[:] = 0
        if len(idx):
            lps = []
            for m, ob in zip(models, obs):
                logits, _ = m(to_tensors(ob, idx, "cpu"))
                lps.append(torch.log_softmax(logits.float(), -1))
            fin = torch.isfinite(lps[0])
            d = float((lps[0][fin] - lps[1][fin]).abs().max()) if fin.any() else 0.0
            max_lp = max(max_lp, d)
            if d > o.tol or not torch.equal(fin, torch.isfinite(lps[1])):
                fail.append(f"step {steps}: move odds differ (max |dlogp| {d})")
                break
            a = torch.multinomial(lps[0].exp(), 1, generator=gen).squeeze(1)
            acts[idx] = a.numpy().astype(np.int32)
            decisions += len(idx)
        obs = [e.step(acts) for e in envs]
        steps += 1
        for j in (0, 1):
            for i in np.nonzero(obs[j]["end_game"] >= 0)[0]:
                ends[j][int(obs[j]["end_deal"][i])] = (int(obs[j]["end_code"][i]), int(obs[j]["end_winner"][i]),
                                                       int(obs[j]["end_turns"][i]))
    for e in envs:
        e.close()
    if not fail and ends[0] != ends[1]:
        fail.append("game results differ")
    if not fail and len(ends[0]) != len(deals):
        fail.append(f"{len(deals) - len(ends[0])} games never ended")
    res.update({"steps": steps, "decisions": decisions, "games": len(ends[0]), "max_dlogp": max_lp,
                "wall_s": round(time.time() - t0, 1)})
    if not fail and o.blb_games:
        res["blb"] = blb_games(o, models[1])
        if res["blb"].get("games") != res["blb"].get("want"):
            fail.append("BLB games did not all end")
    res["ok"] = not fail
    print(json.dumps(res), flush=True)
    if o.out:
        Path(o.out).write_text(json.dumps(res, indent=1))
    sys.exit(0 if not fail else 1)


if __name__ == "__main__":
    main()
