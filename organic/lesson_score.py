"""Shared offline scorer for exp 189 (section 9) and exp 190 (section 8): what a changed policy does on held-out
searched decisions, valued with search's own play-out scores. No engine needed.

Definitions (one place, used by every arm of both experiments):
  favourite      the stored model's top move (argmax of the stored log-odds, logpi).
  teacher        the crowned search's pick, argmax over tried moves of logpi + Q / tau (tau 0.0067), as 185 played.
  lead           best tried Q minus the favourite's Q (win chance; 0.04 = 4 points).
  greedy gain    Q(new pick) - Q(favourite) when the new pick was tried by search ("supported"). An untried pick has
                 no score: it is counted as an unsupported greedy pick and contributes 0 to G (reported separately).
  sampled gain   the stored policy's mass on tried moves m is held fixed; within it the new policy's conditional
                 expectation of Q replaces the stored policy's: m * (E_new[Q | tried] - E_orig[Q | tried]).
                 Unsupported mass = the new policy's mass on untried moves minus the stored policy's (reported).
  G              mean gain per searched decision; G_teacher the same for the teacher (greedy). Recovery = G / G_teacher.
Every changed decision is charged, including changes on rows where the teacher agreed with the favourite.
Breakdowns: teacher overrules vs agreed rows; favourite odds >= 0.99; lead bands; search effort bands (most
play-outs given to any tried move: <= 16, 17-95, >= 96; counts in bands only).
Intervals: 95% bootstrap over whole games (cluster = source, game), 1,000 resamples, paired across policies.
Equivalent cards: a changed pick that uses the same card, action kind and mode as the favourite (another copy of the
card) is counted as a *candidate* equivalent only; equal logits or features do not prove equivalence (190 section 8).
Matched noise control: Gaussian noise on the stored log-odds, its size set per stratum (favourite odds band x menu
size x decision kind) on *training* games so its change rate there matches the policy under test; then scored on
the held-out games like any other policy.

CLI (189 arms; 190 calls the functions directly):
  python organic/lesson_score.py --manifest organic/runs/185-search-lessons/wave1.json --ckpt RUN/final.pt \
      --cards-meta META --out RUN/score.json [--device cuda]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

TAU = 0.0067
LEADS = ((0.0, 0.01), (0.01, 0.04), (0.04, 0.08), (0.08, 9.0))
EFFORT = ((0, 16), (17, 95), (96, 10 ** 9))
PFAV_BINS = (0.5, 0.9, 0.99)
NOPT_BINS = (2, 4)            # 2 | 3-4 | 5+
NEG = -1e30


@dataclass
class Rows:
    """Searched decisions, padded to O options. All arrays [R] or [R, O]."""
    logpi: np.ndarray            # stored log-odds (NEG past nopt)
    q: np.ndarray                # play-out score, nan where untried
    n: np.ndarray                # play-outs per move (0 untried)
    nopt: np.ndarray
    kind: np.ndarray             # decision kind (glo_i[:, 0])
    cluster: np.ndarray          # whole-game cluster id
    card: np.ndarray             # card id used by each option (-1 none), for candidate-equivalent counts
    okind: np.ndarray            # option action kind and mode, packed
    index: np.ndarray            # row index into the source batch of searched rows (for features / logits)
    extra: dict = field(default_factory=dict)

    @property
    def R(self):
        return len(self.nopt)

    def take(self, sel):
        return Rows(*(getattr(self, k)[sel] for k in ("logpi", "q", "n", "nopt", "kind", "cluster", "card", "okind",
                                                         "index")), extra={k: v[sel] for k, v in self.extra.items()})


def rows_from_batch(a: dict, tok_off: np.ndarray, opt_off: np.ndarray, cluster: np.ndarray) -> Rows:
    """Searched rows (rec == 1) of a loaded shard batch (train_distill.load_shard_batch's Batch.a) as padded arrays."""
    rows = np.nonzero(a["rec"] == 1)[0]
    nopt = a["nopt"][rows].astype(np.int64)
    O = int(nopt.max()) if len(rows) else 1
    om = np.arange(O)[None] < nopt[:, None]
    oidx = np.where(om, opt_off[rows][:, None] + np.arange(O)[None], 0)
    logpi = np.where(om, a["logpi"][oidx], NEG).astype(np.float64)
    n = np.where(om, a["candn"][oidx], 0).astype(np.int64)
    q = np.where(om & (n > 0), a["candq"][oidx], np.nan).astype(np.float64)
    oi = a["opt_i"][oidx].astype(np.int64)                        # [R, O, 6]: kind, src+1, tgt+1, ability, mode, ..
    src = oi[..., 1]
    tok = np.clip(tok_off[rows][:, None] + src - 1, 0, len(a["tok_i"]) - 1)
    card = np.where(om & (src > 0), a["tok_i"][tok, 0].astype(np.int64), -1)
    okind = np.where(om, oi[..., 0] * 1000 + oi[..., 4], -1)
    return Rows(logpi, q, n, nopt, a["glo_i"][rows, 0].astype(np.int64), cluster[rows], card, okind,
                np.arange(len(rows)))


def load_rows(paths: list[Path], sources: list[int]) -> tuple[Rows, dict]:
    """Searched rows of the given shards (+ the shards' Batch for model inputs). Cluster = (source, game)."""
    from train_distill import load_shard_batch
    batch, _ = load_shard_batch(paths)
    a = batch.a
    src = np.concatenate([np.full(int(np.load(p)["act"].shape[0]), s, np.int64) for p, s in zip(paths, sources)])
    cluster = src * 10 ** 9 + a["game"].astype(np.int64)
    return rows_from_batch(a, batch.tok_off, batch.opt_off, cluster), {"batch": batch}


def softmax(x):
    x = x - x.max(1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(1, keepdims=True)


def canon_pick(logpi: np.ndarray, pick: np.ndarray) -> np.ndarray:
    """16 Dec: a pick exactly tied with the favourite in the stored log-odds (equivalent plays; 0.7% of Kaggle-made
    185 rows) counts as the favourite, so float noise in tie-breaking never reads as a change."""
    pick = np.asarray(pick)
    ar = np.arange(len(pick))
    fav = logpi.argmax(1)
    return np.where(logpi[ar, pick] >= logpi[ar, fav] - 1e-5, fav, pick)


def basics(r: Rows, tau: float = TAU) -> dict:
    tried = r.n > 0
    fav = r.logpi.argmax(1)
    ar = np.arange(r.R)
    qz = np.nan_to_num(r.q, nan=-1.0)
    teacher = np.where(tried, r.logpi + qz / tau, -np.inf).argmax(1)
    fav_tried = tried[ar, fav]
    best = np.where(tried, qz, -np.inf).max(1)
    lead = np.where(fav_tried, best - qz[ar, fav], 0.0)
    pfav = np.exp(r.logpi[ar, fav])
    effort = r.n.max(1)
    return dict(tried=tried, fav=fav, teacher=teacher, fav_tried=fav_tried, lead=lead, pfav=pfav, effort=effort,
                qz=qz, gain_teacher=np.where(fav_tried, qz[ar, teacher] - qz[ar, fav], 0.0),
                overrule=teacher != fav)


def policy_values(r: Rows, b: dict, pick: np.ndarray, probs: np.ndarray | None) -> dict:
    """Per-row contributions of one policy (greedy pick, optional full distribution)."""
    ar = np.arange(r.R)
    tried, qz, fav = b["tried"], b["qz"], b["fav"]
    sup = tried[ar, pick]
    changed = pick != fav
    g = np.where(sup & b["fav_tried"], qz[ar, pick] - qz[ar, fav], 0.0)
    out = dict(gain=g, changed=changed, unsup_pick=changed & ~sup,
               equiv=changed & (r.card[ar, pick] == r.card[ar, fav]) & (r.card[ar, fav] >= 0)
               & (r.okind[ar, pick] == r.okind[ar, fav]))
    if probs is not None:
        p0 = np.exp(r.logpi) * (r.logpi > NEG / 2)
        m0 = (p0 * tried).sum(1)
        e0 = (p0 * tried * qz).sum(1) / np.maximum(m0, 1e-12)
        m1 = (probs * tried).sum(1)
        e1 = (probs * tried * qz).sum(1) / np.maximum(m1, 1e-12)
        out["gain_s"] = np.where(m1 > 1e-12, m0 * (e1 - e0), 0.0)
        out["unsup_mass"] = (1 - m1) - (1 - m0)
    return out


def _boot_idx(cluster: np.ndarray, B: int, seed: int):
    u, inv = np.unique(cluster, return_inverse=True)
    rng = np.random.default_rng(seed)
    w = np.stack([np.bincount(rng.integers(0, len(u), len(u)), minlength=len(u)) for _ in range(B)])  # [B, C]
    return inv, w, len(u)


def _ci(x: np.ndarray):
    lo, hi = np.percentile(x, [2.5, 97.5])
    return [round(float(lo), 6), round(float(hi), 6)]


def score(r: Rows, policies: dict[str, dict], tau: float = TAU, B: int = 1000, seed: int = 0,
          ref: str | None = None) -> dict:
    """policies: name -> {"pick": [R], optional "probs": [R, O]}. Returns the scoring JSON (see module doc).
    ref: a policy name every other policy is also compared with, paired by game (e.g. the matched noise control)."""
    b = basics(r, tau)
    inv, W, C = _boot_idx(r.cluster, B, seed)

    def cl(x):          # per-cluster sums
        return np.bincount(inv, weights=x.astype(np.float64), minlength=C)

    n_c = cl(np.ones(r.R))
    gt_c = cl(b["gain_teacher"])
    boot_n = W @ n_c
    boot_gt = W @ gt_c / boot_n
    strata = {
        "all": np.ones(r.R, bool), "overrule": b["overrule"], "agreed": ~b["overrule"],
        "pfav_ge_0.99": b["pfav"] >= 0.99,
        **{f"lead_{lo:g}_{hi:g}": (b["lead"] >= lo) & (b["lead"] < hi) for lo, hi in LEADS},
        **{f"effort_{lo}_{hi if hi < 10**9 else 'up'}": (b["effort"] >= lo) & (b["effort"] <= hi) for lo, hi in EFFORT},
    }
    res = {"rows": int(r.R), "games": int(C), "tau": tau, "bootstrap": B,
           "teacher": {"G": round(float(b["gain_teacher"].mean()), 6), "G_ci": _ci(boot_gt),
                       "overrule_rate": round(float(b["overrule"].mean()), 5),
                       "fav_untried": int((~b["fav_tried"]).sum())},
           "strata_rows": {k: int(m.sum()) for k, m in strata.items()}, "policies": {}}
    vals = {}
    for name, pol in policies.items():
        pol = dict(pol, pick=canon_pick(r.logpi, pol["pick"]))
        v = policy_values(r, b, pol["pick"], pol.get("probs"))
        vals[name] = v
        g_c = cl(v["gain"])
        boot_g = W @ g_c / boot_n
        d = {"G": round(float(v["gain"].mean()), 6), "G_ci": _ci(boot_g),
             "recovery": round(float(v["gain"].sum() / max(b["gain_teacher"].sum(), 1e-12)), 5),
             "recovery_ci": _ci(boot_g / np.where(np.abs(boot_gt) > 1e-12, boot_gt, np.nan)),
             "change_rate": round(float(v["changed"].mean()), 5),
             "unsupported_picks": int(v["unsup_pick"].sum()),
             "candidate_equivalent_picks": int(v["equiv"].sum()),
             "by": {}}
        for k, m in strata.items():
            if m.sum() == 0:
                continue
            e = {"rows": int(m.sum()), "gain_sum": round(float(v["gain"][m].sum()), 4),
                 "teacher_gain_sum": round(float(b["gain_teacher"][m].sum()), 4),
                 "changed": int(v["changed"][m].sum()),
                 "follows_teacher": int(((np.asarray(pol["pick"]) == b["teacher"]) & m & b["overrule"]).sum())}
            if "gain_s" in v:
                e["gain_s_sum"] = round(float(v["gain_s"][m].sum()), 4)
            d["by"][k] = e
        d["gains_on_overrules"] = d["by"]["overrule"]["gain_sum"] if "overrule" in d["by"] else 0.0
        d["losses_on_agreed"] = d["by"]["agreed"]["gain_sum"] if "agreed" in d["by"] else 0.0
        if "gain_s" in v:
            gs_c = cl(v["gain_s"])
            d["G_sampled"] = round(float(v["gain_s"].mean()), 6)
            d["G_sampled_ci"] = _ci(W @ gs_c / boot_n)
            d["unsupported_mass_change"] = round(float(v["unsup_mass"].mean()), 6)
        res["policies"][name] = d
    if ref and ref in vals:
        r_c = cl(vals[ref]["gain"])
        for name, v in vals.items():
            if name == ref:
                continue
            diff = W @ (cl(v["gain"]) - r_c) / boot_n
            res["policies"][name][f"G_minus_{ref}"] = round(float((v["gain"] - vals[ref]["gain"]).mean()), 6)
            res["policies"][name][f"G_minus_{ref}_ci"] = _ci(diff)
    return res


# ---------- matched noise control ----------

def strata_key(r: Rows) -> np.ndarray:
    fav = r.logpi.argmax(1)
    pf = np.exp(r.logpi[np.arange(r.R), fav])
    pb = np.searchsorted(PFAV_BINS, pf, side="right")
    nb = np.searchsorted(NOPT_BINS, r.nopt, side="left")
    return (pb * 10 + nb) * 1000 + np.clip(r.kind, 0, 999)


def _noise_pick(logpi, sigma, rng_seed, valid):
    rng = np.random.default_rng(rng_seed)
    z = rng.standard_normal(logpi.shape)
    return np.where(valid, logpi + sigma[:, None] * z, -np.inf).argmax(1)


def matched_noise(cal: Rows, cal_pick: np.ndarray, ev: Rows, seed: int = 21900, min_rows: int = 200) -> dict:
    """Noise on the stored log-odds, sized per stratum on calibration (training-game) rows so that its change rate
    there equals the policy's (cal_pick). Returns {"pick": picks on ev, "sigma": per-stratum sizes, ...}."""
    def rate(rows: Rows, sig: float, sel, s):
        valid = rows.logpi > NEG / 2
        lp = rows.logpi[sel]
        p = canon_pick(lp, _noise_pick(lp, np.full(len(lp), sig), s, valid[sel]))
        return float((p != lp.argmax(1)).mean())

    kc, ke = strata_key(cal), strata_key(ev)
    fav_c = cal.logpi.argmax(1)
    cal_pick = canon_pick(cal.logpi, cal_pick)
    target_all = float((cal_pick != fav_c).mean())
    sig_of = {}

    def fit(sel, target, s):
        if target <= 0:
            return 0.0
        lo, hi = 0.0, 64.0
        if rate(cal, hi, sel, s) < target:
            return hi
        for _ in range(30):
            mid = (lo + hi) / 2
            (lo, hi) = (mid, hi) if rate(cal, mid, sel, s) < target else (lo, mid)
        return (lo + hi) / 2

    glob = fit(np.ones(cal.R, bool), target_all, seed)
    for k in np.unique(ke):
        sel = kc == k
        sig_of[int(k)] = fit(sel, float((cal_pick[sel] != fav_c[sel]).mean()), seed + 1) if sel.sum() >= min_rows else glob
    sigma = np.array([sig_of[int(k)] for k in ke])
    pick = _noise_pick(ev.logpi, sigma, seed + 2, ev.logpi > NEG / 2)
    return {"pick": pick, "sigma_global": round(glob, 4), "strata": len(sig_of),
            "cal_change_rate": round(target_all, 5)}


# ---------- model logits ----------

def model_logits(model, batch, rows_idx: np.ndarray, dev: str, chunk: int = 2048) -> np.ndarray:
    """Logits of `model` on batch rows rows_idx, padded to the batch's longest menu among them (NEG past nopt)."""
    import torch
    model.eval()
    model.set_cache()
    O = int(batch.a["nopt"][rows_idx].max())
    out = np.full((len(rows_idx), O), NEG)
    order = np.argsort(batch.a["ntok"][rows_idx], kind="stable")
    with torch.no_grad():
        for s in range(0, len(order), chunk):
            sel = order[s:s + chunk]
            ob = batch.tensors(rows_idx[sel], dev)
            lg, _ = model(ob)
            lg = lg.float().cpu().numpy()[:, :O]
            out[sel, :lg.shape[1]] = np.where(np.isfinite(lg), lg, NEG)
    model.clear_cache()
    return out


def manifest_paths(man_path: str, split: str, limit: int = 0) -> tuple[list[Path], list[int]]:
    man = json.loads(Path(man_path).read_text())
    rec = [r for r in man["shards"] if r["split"] == split]
    if limit:
        rec = rec[:limit]
    return [Path(r["path"]) for r in rec], [int(r["source"]) for r in rec]


def main():
    import torch
    from train_distill import load_cards_meta, POOL_TSV, resolve_device
    from model import load as load_model
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--ckpt", required=True, help="the fitted model (.pt)")
    ap.add_argument("--cards-meta", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--calib-shards", type=int, default=12, help="training shards used to size the matched noise")
    ap.add_argument("--tau", type=float, default=TAU)
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=21900)
    a = ap.parse_args()
    t0 = time.time()
    dev = resolve_device(a.device)
    spec, tables = load_cards_meta(a.cards_meta, POOL_TSV)
    model = load_model(a.ckpt, spec, tables, dev)
    res = {"ckpt": a.ckpt, "manifest": a.manifest}
    for split, lim in (("train", a.calib_shards), ("val", 0)):
        paths, srcs = manifest_paths(a.manifest, split, lim)
        rows, ctx = load_rows(paths, srcs)
        sidx = np.nonzero(ctx["batch"].a["rec"] == 1)[0]
        lg = model_logits(model, ctx["batch"], sidx, dev)[:, :rows.logpi.shape[1]]
        lg = np.where(rows.logpi > NEG / 2, lg, NEG)
        if split == "train":
            cal, cal_pick = rows, lg.argmax(1)
            continue
        noise = matched_noise(cal, cal_pick, rows, seed=a.seed)
        res["noise"] = {k: v for k, v in noise.items() if k != "pick"}
        res.update(score(rows, {"model": {"pick": lg.argmax(1), "probs": softmax(lg)},
                                "noise": {"pick": noise["pick"]},
                                "unchanged": {"pick": rows.logpi.argmax(1), "probs": np.exp(rows.logpi)}},
                         tau=a.tau, B=a.bootstrap, seed=a.seed, ref="noise"))
    res["wall_s"] = round(time.time() - t0, 1)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    p = res["policies"]["model"]
    print(json.dumps({"score": a.out, "G": p["G"], "recovery": p["recovery"], "change_rate": p["change_rate"],
                      "G_minus_noise": p.get("G_minus_noise"), "teacher_G": res["teacher"]["G"]}), flush=True)


if __name__ == "__main__":
    main()
