"""How sure a model's raw policy is, by decision kind, and its keep rate by lands in the opening hand (descriptive;
first used 2026-12-09/10 on a4, motivating exp 080). Self-play, sampled moves, training decks.

  python organic/policy_look.py CKPT [--games 200] [--seed 777]
"""
import argparse, json, sys, collections
from pathlib import Path
import numpy as np, torch
sys.path.insert(0, "organic")
from env import Env, run_decks, OPP_SELF
from model import load, to_tensors
ap = argparse.ArgumentParser(); ap.add_argument("ckpt"); ap.add_argument("--games", type=int, default=200)
ap.add_argument("--seed", type=int, default=777); x = ap.parse_args()
torch.set_num_threads(2)
DK = ["none", "priority", "attackers", "blockers", "target", "modes", "choose", "trig-order", "mulligan"]
conf = collections.defaultdict(list)
cfg = json.loads(Path("organic/runs/074-a4/A/config.json").read_text())
decks, _ = run_decks(cfg)
env = Env(decks, batch=64, opp=OPP_SELF, seed=x.seed, mulligans=2)
spec, tables = env.spec, env.cards()
land = np.concatenate([[False], tables["card_f"][:, 0] > 0])
m = load(x.ckpt, spec, tables).eval(); m.set_cache()
mull = collections.defaultdict(list); pr = collections.defaultdict(list); attack0 = []
obs = env.reset(); games = 0; acts = np.zeros(64, np.int32); rng = np.random.default_rng(1)
while games < x.games:
    idx = np.nonzero(obs["active"])[0]
    if len(idx):
        with torch.no_grad(): lg, v = m(to_tensors(obs, idx, "cpu"))
        p = torch.softmax(lg, -1).numpy()
        for j, i in enumerate(idx):
            n = int(obs["nopt"][i]); pj = p[j, :n] / p[j, :n].sum(); acts[i] = rng.choice(n, p=pj)
            ak = obs["opt_i"][i, :n, 0]; dk = obs["glo_i"][i, 0]
            if n > 1: conf[DK[dk] if dk < len(DK) else str(dk)].append(float(pj.max())); ti = obs["tok_i"][i, :obs["ntok"][i]]
            if dk == 8:
                hand = ti[(ti[:, 1] == 1) & (ti[:, 2] == 0)]
                nl = int(land[hand[:, 0]].sum())
                mull[(nl, len(hand))].append(float(pj[ak == 10].sum()))
            elif dk == 1 and (ak == 2).any() and not (ak == 1).any():
                mine = obs["glo_f"][i, 1] > 0.5; stack = obs["glo_f"][i, 8] > 0
                pr[("my turn" if mine else "opp turn", "stack" if stack else "empty stack")].append(float(pj[ak == 2].sum()))
    obs = env.step(acts); games += int((obs["end_game"] >= 0).sum())
env.close()
tot = sum(len(v) for v in conf.values())
print("kind          share  top-move prob (median)  sure (>0.95)  torn (<0.6)")
for k, v in sorted(conf.items(), key=lambda kv: -len(kv[1])):
    v = np.array(v); print(f"{k:12s} {len(v)/tot:6.1%}  {np.median(v):.2f}                    {np.mean(v>0.95):6.1%}   {np.mean(v<0.6):6.1%}")
print("mulligan: P(keep) by lands in hand (hand size)")
for k in sorted(mull): print(f"  {k[0]} lands / {k[1]} cards: n={len(mull[k]):4d}  P(keep) mean {np.mean(mull[k]):.3f}  min {np.min(mull[k]):.3f}")
print("priority with a castable spell, no land drop: P(cast something)")
for k, v in sorted(pr.items()):
    v = np.array(v); print(f"  {k[0]:8s} {k[1]:12s} n={len(v):5d}  median {np.median(v):.2f}  mean {v.mean():.2f}  share >0.5 {np.mean(v>0.5):.0%}")
