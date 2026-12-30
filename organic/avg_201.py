"""Exp 201 stage 1: average a7's own checkpoints (no training) and play the averages raw against a7.

Stage 1 of experiments/2026-12-17_201_finish-recipe.md. a7 is 170 arm NJ's final weights (update 106). Its run saved
a checkpoint every 5 updates. Three averaged networks, weights averaged element by element (cfg must match; the
optimiser state is dropped):
  tail  = u90, u95, u100, u105, final   (5 files)
  wide  = u70 ... u105, final           (9 files: 8 checkpoints from u70 plus the final; the doc's "u70 to final")
  blend = NJ final + NL final           (both 170 arms started from a6; NL is the larger step)

  python organic/avg_201.py average --out DIR                      # DIR/{tail,wide,blend}.pt + manifest.json
  python organic/avg_201.py entropy --out DIR --pairs 500          # a7 self-play; every net's move odds on the same
                                                                   #   decisions (2+ options): mean entropy, agreement
  python organic/avg_201.py match --net P --tag T --seed S --start K --end M --out DIR   # pairs K..M-1 of the S deals
  python organic/avg_201.py merge --out DIR --tags tail,wide,blend --seed S --pairs N    # DIR/<tag>.json per arm
  python organic/avg_201.py pick --out DIR                         # entropy guard, best arm -> DIR/pick.json
  python organic/avg_201.py read --out DIR                         # replay -> DIR/result.json (keep rule)

All arms play the same held-out deals (080-a5/L's eval decks, the a-line's held-out pool) against a7, so arm
differences are paired. Raw = sampled move odds, no search (rollout.head_to_head's loop). One process per shard,
one torch thread each: the runner starts CORES shards side by side.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
K170 = "organic/runs/170-retrain-corrected/kaggle/mtg-rl-170-train/out/organic/runs/170-retrain-corrected"
A7 = "organic/runs/170-retrain-corrected/pick/final.pt"      # = NJ final (byte-identical)
NL = "organic/runs/170-retrain-corrected/NL/final.pt"
RUN = "organic/runs/080-a5/L"                                   # held-out eval decks used by every a-line match
ARMS = {
    "tail": [f"{K170}/NJ/ckpt/u{u:05d}.pt" for u in (90, 95, 100, 105)] + [A7],
    "wide": [f"{K170}/NJ/ckpt/u{u:05d}.pt" for u in range(70, 106, 5)] + [A7],
    "blend": [A7, NL],
}
ENT_TOL = 0.10    # guard: mean entropy within 10% of a7's (exp 111: sharper odds block search's overrules)
KEEP = 0.505      # replay score bar
SEED_ARMS, SEED_REPLAY, SEED_ENT = 22010, 22011, 22012
SEED_S2 = 22015  # stage 2 evals (Z vs K, Z vs a7, Z's tail average vs a7)


def _load(path):
    return torch.load(ROOT / path, map_location="cpu", weights_only=False)


def average(paths):
    cks = [_load(p) for p in paths]
    cfg = cks[0]["cfg"]
    for p, c in zip(paths, cks):
        if c["cfg"] != cfg:
            raise ValueError(f"{p}: cfg {c['cfg']} differs from {cfg}")
        if c["state"].keys() != cks[0]["state"].keys():
            raise ValueError(f"{p}: state keys differ")
    state = {}
    for k, v in cks[0]["state"].items():
        if v.is_floating_point():
            state[k] = torch.stack([c["state"][k].float() for c in cks]).mean(0).to(v.dtype)
        else:
            for p, c in zip(paths, cks):
                if not torch.equal(c["state"][k], v):
                    raise ValueError(f"{p}: non-float tensor {k} differs; cannot average")
            state[k] = v.clone()
    extra = {"exp": 201, "averaged": list(paths), "alpha_kind": cks[-1]["extra"].get("alpha_kind")}
    return {"cfg": cfg, "state": state, "extra": extra}


def cmd_average(o):
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    man = {}
    a7 = _load(A7)["state"]
    for tag, paths in ARMS.items():
        ck = average(paths)
        torch.save(ck, out / f"{tag}.pt")
        dist = math.sqrt(sum(float(((ck["state"][k] - a7[k].float()) ** 2).sum()) for k in a7 if a7[k].is_floating_point()))
        norm = math.sqrt(sum(float((a7[k].float() ** 2).sum()) for k in a7 if a7[k].is_floating_point()))
        man[tag] = {"files": paths, "n": len(paths), "l2_from_a7": round(dist, 5), "rel_l2_from_a7": round(dist / norm, 6)}
        print(f"[201] {tag}: {len(paths)} files, |w - a7| / |a7| = {dist / norm:.5f}", flush=True)
    (out / "manifest.json").write_text(json.dumps(man, indent=1))


def cmd_avg(o):
    """Average arbitrary checkpoints (stage 2: Z's last five) into --net."""
    ck = average(o.files)
    Path(o.net).parent.mkdir(parents=True, exist_ok=True)
    torch.save(ck, o.net)
    print(f"[201] averaged {len(o.files)} files -> {o.net}", flush=True)


def cmd_s2pick(o):
    """Stage 2 verdict and the overall winner for the search check. Candidates: stage 1's pick if its replay passed,
    Z and Z's tail average (each vs a7 raw, 20,000 held-out pairs). A candidate qualifies if its low 95% end vs a7 is
    above 0.500; the winner is the qualifying one with the highest score (none: no search check)."""
    out = Path(o.out)
    s2 = out / "stage2"
    cands = {}
    r1 = out / "stage1" / "result.json"
    if r1.exists():
        r = json.loads(r1.read_text())
        if r.get("pass"):
            rp = r["replay"]
            cands["s1-" + r["pick"]] = {"score": rp["score"], "ci95": rp["ci95"],
                                        "net": str(out / "stage1" / f"{r['pick']}.pt")}
    for tag, net in (("z_a7", s2 / "Z.pt"), ("zavg_a7", s2 / "Zavg.pt")):
        f = s2 / f"{tag}_s{SEED_S2}.json"
        if f.exists():
            r = json.loads(f.read_text())
            cands[tag.split("_")[0]] = {"score": r["score"], "ci95": r["ci95"], "net": str(net)}
    zk = s2 / f"z_k_s{SEED_S2}.json"
    res = {"candidates": cands, "z_vs_k": json.loads(zk.read_text()) if zk.exists() else None}
    for c in cands.values():
        c["low95"] = round(c["score"] - c["ci95"], 5)
        c["qualifies"] = c["low95"] > 0.5
    ok = [k for k, c in cands.items() if c["qualifies"]]
    res["winner"] = max(ok, key=lambda k: cands[k]["score"]) if ok else None
    res["net"] = cands[res["winner"]]["net"] if res["winner"] else None
    res["pass"] = int(res["winner"] is not None)
    if res["z_vs_k"]:
        zr = res["z_vs_k"]
        res["z_vs_k_verdict"] = "Z better" if zr["score"] - zr["ci95"] > 0.5 else (
            "K better" if zr["score"] + zr["ci95"] < 0.5 else "no clear difference")
    (s2 / "pick.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def _models(paths, spec, tables):
    from model import load
    ms = []
    for p in paths:
        m = load(str(ROOT / p) if not Path(p).is_absolute() else p, spec, tables).eval()
        m.set_cache()
        ms.append(m)
    return ms


def _setup(threads):
    import cores
    cores.setup(quiet=True)
    torch.set_num_threads(max(1, threads))
    from env import Env, run_decks
    pool = os.environ.get("MATCH_DECK_POOL")  # exp 220: another deck pool's held-out decks (e.g. gorge-blb), random pairs
    if pool:
        p = Path(pool) if Path(pool).is_absolute() else ROOT / pool
        import deck_lists
        deck_lists.check_pool(p)
        rows = [ln.split("\t") for ln in p.read_text().splitlines()[1:]]
        decks, dpairs = [p.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"], None
    else:
        cfg = json.loads((ROOT / RUN / "config.json").read_text())
        decks, dpairs = run_decks(cfg)
    probe = Env(decks, batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    return decks, dpairs, spec, tables


@torch.inference_mode()
def cmd_entropy(o):
    """a7 plays itself on held-out deals (it alone chooses); at every decision with 2+ options each net's move odds
    are computed on the same observation. Reports mean entropy (nats) and how often each net's favourite is a7's."""
    from env import OPP_SELF, Env
    from rollout import paired_deals, to_tensors
    decks, dpairs, spec, tables = _setup(o.threads)
    tags = ["a7"] + list(ARMS)
    paths = [A7] + [str(Path(o.out) / f"{t}.pt") for t in ARMS]
    ms = _models(paths, spec, tables)
    deals = paired_deals(o.pairs, len(decks), SEED_ENT, dpairs)
    batch = min(256, len(deals))
    env = Env(decks, batch=batch, opp=OPP_SELF, deals=deals, mulligans=2)
    obs = env.reset()
    acts = np.zeros(batch, np.int32)
    ent = {t: 0.0 for t in tags}
    agree = {t: 0 for t in tags}
    n = 0
    t0 = time.time()
    while obs["active"].any():
        idx = np.nonzero(obs["active"])[0]
        x = to_tensors(obs, idx, "cpu")
        lps = []
        for m in ms:
            logits, _ = m(x)
            lps.append(torch.log_softmax(logits.float(), -1))
        multi = torch.from_numpy(obs["nopt"][idx] >= 2)
        a = torch.distributions.Categorical(logits=lps[0]).sample()
        fav0 = lps[0].argmax(-1)
        if multi.any():
            n += int(multi.sum())
            for t, lp in zip(tags, lps):
                p = lp.exp()
                e = -(torch.where(p > 0, p * lp, torch.zeros_like(p))).sum(-1)
                ent[t] += float(e[multi].sum())
                agree[t] += int((lp.argmax(-1) == fav0)[multi].sum())
        acts[:] = 0
        acts[idx] = a.numpy().astype(np.int32)
        obs = env.step(acts)
    env.close()
    res = {"pairs": o.pairs, "seed": SEED_ENT, "decisions": n, "wall_s": round(time.time() - t0, 1),
           "entropy": {t: round(ent[t] / max(n, 1), 5) for t in tags},
           "agree_with_a7_favourite": {t: round(agree[t] / max(n, 1), 5) for t in tags}}
    res["entropy_ratio"] = {t: round(res["entropy"][t] / res["entropy"]["a7"], 5) for t in tags}
    (Path(o.out) / "entropy.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def play_pairs(model_a, model_b, decks, deals, batch=256):
    """rollout.head_to_head's loop, returning A's score per pair (seat-swapped games 2k, 2k+1)."""
    from env import END_NATURAL, OPP_SELF, Env
    from rollout import act
    batch = min(batch, len(deals))
    # MATCH_EXTRA (exp 334): engine settings for this match; A is model 0, e.g. {"all_options": true (A), "opp_all_options": true (B), "keep_hand": [true, true] (A, B)}
    env = Env(decks, batch=batch, opp=OPP_SELF, deals=deals, mulligans=2, extra=json.loads(os.environ.get("MATCH_EXTRA") or "{}"))
    seat_a = np.array([d[3] for d in deals])
    obs = env.reset()
    score = {}
    acts = np.zeros(batch, np.int32)
    while obs["active"].any():
        idx = np.nonzero(obs["active"])[0]
        is_a = obs["seat"][idx] == seat_a[obs["deal"][idx]]
        acts[:] = 0
        for model, rows in ((model_a, idx[is_a]), (model_b, idx[~is_a])):
            if len(rows):
                sub = dict(obs)
                mask = np.zeros(batch, np.int32)
                mask[rows] = 1
                sub["active"] = mask
                r, a, _, _ = act(model, sub, "cpu")
                acts[r] = a
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
    env.close()
    missing = [i for i in range(len(deals)) if i not in score]
    # exp 234: a deal whose deck pairing the engine refuses to build is skipped by the env (Stats.BadDeals) and never
    # ends. Both games of a seat-swapped pair share the decks, so a refused pairing drops the whole pair: score it NaN
    # (dropped symmetrically by _summary, no seat bias). A pair with only one game missing is a real fault: raise.
    half = sorted({i // 2 for i in missing if (i ^ 1) not in missing})
    if half:
        raise RuntimeError(f"{len(half)} pairs with one game that never ended (first deals {[2 * k for k in half[:5]]})")
    if missing:
        print(f"[avg_201] {len(missing) // 2} of {len(deals) // 2} pairs refused by the engine (deck pairing), dropped",
              file=sys.stderr, flush=True)
    return np.array([score.get(i, np.nan) for i in range(len(deals))]).reshape(-1, 2).mean(1)


def cmd_match(o):
    from rollout import paired_deals
    decks, dpairs, spec, tables = _setup(o.threads)
    ma, mb = _models([o.net, o.opp], spec, tables)
    deals = paired_deals(o.pairs, len(decks), o.seed, dpairs)[2 * o.start: 2 * o.end]
    t0 = time.time()
    pair = play_pairs(ma, mb, decks, deals)
    d = Path(o.out) / "shards" / o.tag
    d.mkdir(parents=True, exist_ok=True)
    np.save(d / f"s{o.seed}_{o.start:06d}_{o.end:06d}.tmp.npy", pair)
    (d / f"s{o.seed}_{o.start:06d}_{o.end:06d}.tmp.npy").rename(d / f"s{o.seed}_{o.start:06d}_{o.end:06d}.npy")
    w = time.time() - t0
    print(json.dumps({"tag": o.tag, "seed": o.seed, "start": o.start, "end": o.end, "score": round(float(pair.mean()), 5),
                      "wall_s": round(w, 1), "pairs_per_s": round(len(pair) / w, 2)}), flush=True)


def _summary(pairs: np.ndarray) -> dict:
    refused = int(np.isnan(pairs).sum())  # pairs the engine refused to build (play_pairs), dropped
    pairs = pairs[~np.isnan(pairs)]
    n = len(pairs)
    sd = float(pairs.std(ddof=1)) if n > 1 else float("nan")
    return {"pairs": n, "score": round(float(pairs.mean()), 5), "ci95": round(1.96 * sd / math.sqrt(n), 5),
            "pair_sd": round(sd, 5), "sweep": int((pairs == 1).sum()), "loss": int((pairs == 0).sum()),
            **({"refused": refused} if refused else {})}


def load_arm(out, tag, seed, n_pairs):
    d = Path(out) / "shards" / tag
    parts = []
    for f in sorted(d.glob(f"s{seed}_*.npy")):
        if ".tmp" in f.name:
            continue
        a, b = (int(x) for x in f.stem.split("_")[1:3])
        parts.append((a, b, np.load(f)))
    parts.sort()
    cov = 0
    for a, b, p in parts:
        if a != cov or len(p) != b - a:
            raise RuntimeError(f"{tag} seed {seed}: shards not contiguous at pair {cov} (next {a}-{b})")
        cov = b
    if cov != n_pairs:
        raise RuntimeError(f"{tag} seed {seed}: {cov} of {n_pairs} pairs present")
    return np.concatenate([p for _, _, p in parts])


def cmd_merge(o):
    res = {}
    arms = {t: load_arm(o.out, t, o.seed, o.pairs) for t in o.tags.split(",")}
    for t, p in arms.items():
        res[t] = {"seed": o.seed, **_summary(p)}
        (Path(o.out) / f"{t}_s{o.seed}.json").write_text(json.dumps(res[t], indent=1))
    tags = list(arms)
    for i, a in enumerate(tags):  # paired arm differences (same deals, same opponent)
        for b in tags[i + 1:]:
            s = _summary(arms[a] - arms[b] + 0.5)
            res[f"{a}-{b}"] = {"diff": round(s["score"] - 0.5, 5), "ci95": s["ci95"]}
    print(json.dumps(res), flush=True)


def cmd_pick(o):
    out = Path(o.out)
    ent = json.loads((out / "entropy.json").read_text())
    rows = {}
    for t in ARMS:
        r = json.loads((out / f"{t}_s{SEED_ARMS}.json").read_text())
        ratio = ent["entropy_ratio"][t]
        rows[t] = {**r, "entropy_ratio": ratio, "guard_ok": abs(ratio - 1) <= ENT_TOL}
    ok = [t for t in ARMS if rows[t]["guard_ok"]]
    best = max(ok, key=lambda t: rows[t]["score"]) if ok else None
    pick = {"arms": rows, "pick": best, "net": str(out / f"{best}.pt") if best else None,
            "rule": f"best stage-1 score among arms with entropy within {ENT_TOL:.0%} of a7's; only the replay counts"}
    (out / "pick.json").write_text(json.dumps(pick, indent=1))
    print(json.dumps(pick), flush=True)
    if best is None:
        (out / "result.json").write_text(json.dumps({"pass": 0, "reason": "no arm passed the entropy guard", **pick}))


def cmd_read(o):
    out = Path(o.out)
    pick = json.loads((out / "pick.json").read_text())
    if not pick["pick"]:
        print("[201] no pick", flush=True)
        return
    r = json.loads((out / f"replay_s{SEED_REPLAY}.json").read_text())
    low = r["score"] - r["ci95"]
    res = {"pick": pick["pick"], "replay": r, "low95": round(low, 5), "keep_bar": KEEP,
           "pass": int(r["score"] >= KEEP and low > 0.5),
           "stage1": {t: (v["score"], v["ci95"], v["entropy_ratio"]) for t, v in pick["arms"].items()}}
    (out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["average", "entropy", "match", "merge", "pick", "read", "avg", "s2pick"])
    ap.add_argument("--files", nargs="*", default=[])
    ap.add_argument("--out", default="organic/runs/201-finish-recipe/stage1")
    ap.add_argument("--net", default="")
    ap.add_argument("--opp", default=A7)
    ap.add_argument("--tag", default="")
    ap.add_argument("--tags", default=",".join(ARMS))
    ap.add_argument("--seed", type=int, default=SEED_ARMS)
    ap.add_argument("--pairs", type=int, default=20000)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=0)
    ap.add_argument("--threads", type=int, default=1)
    o = ap.parse_args()
    {"average": cmd_average, "entropy": cmd_entropy, "match": cmd_match, "merge": cmd_merge,
     "pick": cmd_pick, "read": cmd_read, "avg": cmd_avg, "s2pick": cmd_s2pick}[o.cmd](o)


if __name__ == "__main__":
    main()
