"""Exp 190: frozen-base advantage head (DQ), search-need detector (DET) and their controls, on 185 wave 1.

The crowned model (a6) stays frozen. Its features are cached once per searched decision (no weight changes anywhere):
  position  [hg, hpool]  the value head's input (summary token + mean of the board tokens), 2d
  option    o            the option's embedding before the score head (the score head reads [o, hg]), d
plus cheap pre-search features any rule may use: the stored odds (favourite's odds, top-1 minus top-2 log-odds,
entropy), menu size, decision / choice / step kinds, turn (glo_f[0]), and per option its log-odds, gap to the
favourite, whether it is the favourite, its action kind.

Stage 1 (190 sections 1, 2a, 7, 8):
  DQ      per-option regression of dQ = Q(a) - Q(favourite) on every tried move (Huber; each decision weighs 1,
          split over its tried moves). DQn: same, weighted by play-outs (sensitivity). DQc: cheap features only.
          Play rules, fixed before any result: primary "the move with the highest predicted advantage if that is
          above delta, else the favourite" (delta chosen on calibration games); secondary argmax logpi + dQ/tau.
  DET     does search find a lead of 4+ points here (binary). DETc: cheap features only.
          (i) top 25% of decisions by score, share of search's total gain captured; (ii) equal work: a threshold
          frozen on calibration games so that *predicted* play-out work (a cheap pre-search regressor, never the
          realised count) is 25% of the total; held-out actual spend and captured gain reported, vs uniform and DETc,
          paired by game.
  RK      pairwise ranking, only if DQ predicts dQ (Pearson r >= 0.3 on held-out tried moves) but its primary rule
          recovers under 5% (190 section 1: "run only if DQ predicts well but picks top-1 poorly").
  Controls: unchanged model (G = 0 exactly), cheap-feature heads, matched logit noise sized on calibration games
  to each rule's change rate (organic/lesson_score.py).
  Gate (190 section 2a): recovery = G / G_teacher of DQ's primary rule on held-out games:
  >= 20% promising, 5-20% interesting (both run stage 2), < 5% stop. DET edge: >= 5 points of captured gain over
  DETc (also at equal work, with the paired lower 95% bound above zero).
Stage 2 (only if stage 1 is promising or interesting; 190 section 2a and 8):
  (a) nested data curve: DQ on 1/8, 1/4, 1/2, 1 of the training games (nested by game hash), the same number of
      steps, the same held-out games; recovery overall and on unfamiliar card pairs (lowest tercile of how often the
      (favourite card, best tried card) pair appears in training). Slope per doubling and the final doubling's paired
      lower bound.
  (b) architecture at matched parameters, one change at a time: MLP over independent options (baseline), options as
      tokens with cross-option attention (same depth), and a deeper independent MLP (depth only). Visible combat
      consequences need engine-side features and are not in this script.
Exp 203 (--after; shards made by searchgen --after-k): every tried move also carries what a7 sees one decision after
it on re-dealt worlds (its value-head input [hg, hpool] and value, the share of worlds where the opponent decides
next or the game ended; organic/after203.go). Stage 1 then adds DQa (DQ with those per-option inputs) and DQt (DQ's
own predictions with the same restriction to tried moves, the like-for-like control; no extra fit); the gate reads
DQa's recovery with 190's bands, and smoke.json says go_on (DQa recovery >= --smoke-min, 2% for 203's smoke).
Everything is offline; fresh-world verification (seed 21902 stream) is a separate cohort queued only after a
provisional pass (190 section 8).

  python organic/train_advantage.py --manifest organic/runs/185-search-lessons/wave1.json \
      --init organic/runs/098-judge-credit/kaggle/J/final.pt --cards-meta META --out organic/runs/190-frozen-advantage \
      --stage 1 [--device cuda]          # then --stage 2 (refuses unless stage1.json says to run it)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lesson_score as LS  # noqa: E402
from lesson_score import NEG, Rows  # noqa: E402

TAU = 0.0067
LEAD = 0.04
DELTAS = (0.0, 0.0025, 0.005, 0.01, 0.015, 0.02, 0.03, 0.04, 0.06, 0.08, 0.12)


def log(out_dir: Path, obj: dict):
    print(json.dumps(obj), flush=True)
    with open(out_dir / "log.jsonl", "a") as f:
        f.write(json.dumps(obj) + "\n")


# ---------------------------------------------------------------- data

def cheap_row(r: Rows, glo_f0: np.ndarray, glo_i: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    lp = r.logpi
    valid = lp > NEG / 2
    p = np.exp(np.where(valid, lp, -np.inf))
    srt = np.sort(np.where(valid, lp, -np.inf), 1)
    top1, top2 = srt[:, -1], srt[:, -2]
    ent = -(p * np.where(valid, lp, 0)).sum(1)
    f = np.stack([np.exp(top1), np.clip(top1 - top2, 0, 30) / 10, ent, np.log(r.nopt), glo_f0], 1).astype(np.float32)
    i = np.stack([glo_i[:, 0], glo_i[:, 1], glo_i[:, 2]], 1).astype(np.int64)
    return f, np.clip(i, 0, 63)


def cheap_opt(r: Rows) -> tuple[np.ndarray, np.ndarray]:
    """Per real option, flat row-major: [logp, gap to favourite, is favourite, rank / nopt], action kind."""
    lp = r.logpi
    valid = lp > NEG / 2
    fav = lp.argmax(1)
    rank = np.argsort(np.argsort(-np.where(valid, lp, -np.inf), 1), 1)
    isfav = np.arange(lp.shape[1])[None] == fav[:, None]
    f = np.stack([np.clip(lp, -30, 0) / 10, np.clip(lp[np.arange(r.R), fav][:, None] - lp, 0, 30) / 10,
                  isfav.astype(np.float64), rank / r.nopt[:, None]], -1)[valid].astype(np.float32)
    k = np.clip(r.okind // 1000, 0, 63)[valid].astype(np.int64)
    return f, k


def concat_rows(parts: list[Rows]) -> Rows:
    O = max(p.logpi.shape[1] for p in parts)

    def pad(x, fill):
        return np.pad(x, ((0, 0), (0, O - x.shape[1])), constant_values=fill)
    out = Rows(np.concatenate([pad(p.logpi, NEG) for p in parts]), np.concatenate([pad(p.q, np.nan) for p in parts]),
               np.concatenate([pad(p.n, 0) for p in parts]), np.concatenate([p.nopt for p in parts]),
               np.concatenate([p.kind for p in parts]), np.concatenate([p.cluster for p in parts]),
               np.concatenate([pad(p.card, -1) for p in parts]), np.concatenate([pad(p.okind, -1) for p in parts]),
               np.arange(sum(p.R for p in parts)))
    out.extra = {k: np.concatenate([p.extra[k] for p in parts]) for k in parts[0].extra}
    return out


class Split:
    """One split's searched decisions: Rows (padded, numpy) + flat option arrays + cached frozen features."""

    def __init__(self, rows: Rows, pos: np.ndarray, opt: np.ndarray, live_dev: dict, aft: np.ndarray | None = None):
        self.rows, self.pos, self.opt, self.parity, self.aft = rows, pos, opt, live_dev, aft


@torch.no_grad()
def extract(model, batch, sidx: np.ndarray, dev: str, d: int, chunk: int = 2048):
    """Frozen features for batch rows sidx: pos [R, 2d], flat options [N, d] in row-major option order, and the live
    logits rebuilt from the cache vs the live forward (parity)."""
    a = batch.a
    nopt = a["nopt"][sidx].astype(np.int64)
    start = np.concatenate([[0], np.cumsum(nopt)[:-1]])
    pos = np.zeros((len(sidx), 2 * d), np.float32)
    opt = np.zeros((int(nopt.sum()), d), np.float32)
    live = np.full((len(sidx), int(nopt.max())), NEG, np.float64)
    cap = {}
    h1 = model.score.register_forward_pre_hook(lambda m, x: cap.__setitem__("s", x[0]))
    h2 = model.value.register_forward_pre_hook(lambda m, x: cap.__setitem__("v", x[0]))
    max_cache_diff = 0.0
    order = np.argsort(a["ntok"][sidx], kind="stable")
    try:
        for s in range(0, len(order), chunk):
            sel = order[s:s + chunk]
            ob = batch.tensors(sidx[sel], dev)
            lg, _ = model(ob)
            sc = cap["s"]
            o, hg = sc[:, :d], sc[:, d:]
            re = model.score(torch.cat([o, hg], -1)).squeeze(-1)           # logits rebuilt from the cached parts
            bi, oj = ob["opt_bi"], ob["opt_oj"]
            max_cache_diff = max(max_cache_diff, float((re - lg[bi, oj]).abs().max()))
            pos[sel] = cap["v"].float().cpu().numpy()
            bi_h, oj_h = bi.cpu().numpy(), oj.cpu().numpy()
            opt[start[sel][bi_h] + oj_h] = o.float().cpu().numpy()
            lgn = lg.float().cpu().numpy()
            w = min(lgn.shape[1], live.shape[1])
            live[sel, :w] = np.where(np.isfinite(lgn[:, :w]), lgn[:, :w], NEG)
    finally:
        h1.remove()
        h2.remove()
    return pos, opt, live, max_cache_diff


def after_feats(path: Path, batch, sidx: np.ndarray) -> np.ndarray:
    """Exp 203: the stored after-move numbers of rows sidx, flat in row-major option order (as extract's options)."""
    with np.load(path) as z:
        if "after" not in z.files:
            raise SystemExit(f"{path} has no after-move arrays (searchgen --after-k)")
        af = z["after"]
    nopt = batch.a["nopt"][sidx].astype(np.int64)
    idx = np.concatenate([np.arange(o, o + n) for o, n in zip(batch.opt_off[sidx], nopt)]) if len(sidx) else np.zeros(0, np.int64)
    return af[idx].astype(np.float32)


def load_split(paths, sources, model, dev, d, after=False) -> Split:
    from train_distill import load_shard_batch
    parts, P, Oo, stats = [], [], [], dict(cache_vs_live=0.0, live_vs_stored=0.0, top_agree=0, rows=0)
    A = []
    for p, s in zip(paths, sources):
        batch, _ = load_shard_batch([p])               # refuses hidden-information arrays (FORBIDDEN)
        a = batch.a
        cluster = s * 10 ** 9 + a["game"].astype(np.int64)
        r = LS.rows_from_batch(a, batch.tok_off, batch.opt_off, cluster)
        sidx = np.nonzero(a["rec"] == 1)[0]
        pos, opt, live, dc = extract(model, batch, sidx, dev, d)
        live = live[:, :r.logpi.shape[1]]
        valid = r.logpi > NEG / 2
        lsm = live - np.log(np.where(valid, np.exp(live - live.max(1, keepdims=True)), 0).sum(1, keepdims=True)) \
            - live.max(1, keepdims=True)
        stats["cache_vs_live"] = max(stats["cache_vs_live"], dc)
        stats["live_vs_stored"] = max(stats["live_vs_stored"], float(np.abs(np.where(valid, lsm - r.logpi, 0)).max()))
        stats["top_agree"] += int((live.argmax(1) == r.logpi.argmax(1)).sum())
        stats["rows"] += r.R
        r.extra = {"glo_f0": a["glo_f"][sidx, 0].astype(np.float32), "glo_i": a["glo_i"][sidx].astype(np.int64),
                   "value0": a["value"][sidx].astype(np.float32)}
        parts.append(r)
        P.append(pos)
        Oo.append(opt)
        if after:
            af = after_feats(p, batch, sidx)
            if af.shape[1] != 2 * d + 3 or len(af) != len(opt):
                raise SystemExit(f"{p}: after arrays {af.shape} do not fit d {d} / {len(opt)} options")
            A.append(af)
        del batch, a
    rows = concat_rows(parts)
    stats["top_agree"] = round(stats["top_agree"] / max(stats["rows"], 1), 5)
    aft = np.concatenate(A) if after else None
    if after:
        has = aft[:, -3] >= 0
        stats["after_tried_share"] = round(float(has.mean()), 4)
    return Split(rows, np.concatenate(P), np.concatenate(Oo), stats, aft)


class Dev:
    """A split on the device: row and flat-option tensors used by the heads and the losses."""

    def __init__(self, sp: Split, dev: str):
        r = sp.rows
        T = lambda x, dt=None: torch.as_tensor(np.ascontiguousarray(x), device=dev, dtype=dt)
        self.R = r.R
        valid = r.logpi > NEG / 2
        self.nopt_h = r.nopt.astype(np.int64)
        self.start_h = np.concatenate([[0], np.cumsum(self.nopt_h)[:-1]])
        self.row_of_h = np.repeat(np.arange(r.R), self.nopt_h)
        self.oj_h = np.concatenate([np.arange(n) for n in self.nopt_h]) if r.R else np.zeros(0, np.int64)
        b = LS.basics(r, TAU)
        tried = b["tried"][valid]
        dq = (b["qz"] - b["qz"][np.arange(r.R), b["fav"]][:, None])[valid]
        ok = tried & b["fav_tried"][self.row_of_h]
        n_tried = np.maximum((b["tried"]).sum(1), 1)
        cf, ci = cheap_row(r, r.extra["glo_f0"], r.extra["glo_i"])
        of, ok_kind = cheap_opt(r)
        self.pos, self.opt = T(sp.pos), T(sp.opt)
        self.aft = self.has_h = None
        if sp.aft is not None:  # exp 203: [vector 2d, value, opp share, ended share, tried flag, value - root value]
            af = sp.aft
            self.has_h = af[:, -3] >= 0
            v = np.where(self.has_h, af[:, -3], 0.5)
            root = (r.extra["value0"][self.row_of_h] + 1) / 2
            extra = np.stack([v, af[:, -2], af[:, -1], self.has_h.astype(np.float32),
                              np.where(self.has_h, v - root, 0)], 1).astype(np.float32)
            self.aft = T(np.concatenate([af[:, :-3], extra], 1))
        self.crf, self.cri = T(cf), T(ci)
        self.cof, self.cok = T(of), T(ok_kind)
        self.row_of = T(self.row_of_h)
        self.dq = T(np.where(ok, dq, 0).astype(np.float32))
        self.w_dq = T(np.where(ok, 1.0 / n_tried[self.row_of_h], 0).astype(np.float32))
        cn = r.n[valid].astype(np.float32)
        self.w_dqn = T(np.where(ok, cn / np.maximum(np.bincount(self.row_of_h, weights=cn * ok, minlength=r.R)
                                                 [self.row_of_h], 1), 0).astype(np.float32))
        self.det = T((b["fav_tried"] & (b["lead"] >= LEAD)).astype(np.float32))
        self.work_h = np.log(np.maximum((r.n * b["tried"]).sum(1), 1)).astype(np.float32)
        self.work = T(self.work_h)
        self.tried_idx_h = np.nonzero(ok)[0]
        self.dq_h = np.where(ok, dq, 0)
        self.basics = b


# ---------------------------------------------------------------- heads

def mlp(i, w, o, depth):
    layers, k = [], i
    for _ in range(depth):
        layers += [nn.Linear(k, w), nn.GELU()]
        k = w
    return nn.Sequential(*layers, nn.Linear(k, o))


class ResMLP(nn.Module):
    def __init__(self, i, w, o, depth):
        super().__init__()
        self.inp = nn.Linear(i, w)
        self.blocks = nn.ModuleList(nn.Sequential(nn.LayerNorm(w), nn.Linear(w, w), nn.GELU()) for _ in range(depth))
        self.out = nn.Linear(w, o)

    def forward(self, x):
        h = self.inp(x)
        for b in self.blocks:
            h = h + b(h)
        return self.out(h)


class Feats(nn.Module):
    """Row and option inputs from cached tensors; 'full' adds the frozen embeddings, 'cheap' uses none."""

    def __init__(self, D: Dev, d: int, full: bool, emb: int = 8, after: bool = False):
        super().__init__()
        self.full, self.d, self.after = full, d, after
        self.e_row = nn.ModuleList(nn.Embedding(64, emb) for _ in range(3))
        self.e_opt = nn.Embedding(64, emb)
        self.row_dim = 5 + 3 * emb + (2 * d if full else 0)
        self.opt_dim = 4 + emb + (d if full else 0) + (2 * d + 5 if after else 0)

    def row(self, D: Dev, ri):
        x = [D.crf[ri]] + [e(D.cri[ri, j]) for j, e in enumerate(self.e_row)]
        if self.full:
            x.append(D.pos[ri])
        return torch.cat(x, -1)

    def opt(self, D: Dev, oi):
        x = [D.cof[oi], self.e_opt(D.cok[oi])]
        if self.full:
            x.append(D.opt[oi])
        if self.after:
            x.append(D.aft[oi])
        return torch.cat(x, -1)


class OptHead(nn.Module):
    """Per-option output from [option, its row] (independent options)."""

    def __init__(self, D, d, full, width=256, depth=2, res=False, after=False):
        super().__init__()
        self.f = Feats(D, d, full, after=after)
        i = self.f.row_dim + self.f.opt_dim
        self.net = ResMLP(i, width, 1, depth) if res else mlp(i, width, 1, depth)

    def forward(self, D, oi):
        return self.net(torch.cat([self.f.opt(D, oi), self.f.row(D, D.row_of[oi])], -1)).squeeze(-1)


class RowHead(nn.Module):
    def __init__(self, D, d, full, width=256, depth=2):
        super().__init__()
        self.f = Feats(D, d, full)
        self.net = mlp(self.f.row_dim, width, 1, depth)

    def forward(self, D, ri):
        return self.net(self.f.row(D, ri)).squeeze(-1)


class AttnHead(nn.Module):
    """Options as tokens with cross-option attention, plus a row token (stage 2 architecture arm)."""

    def __init__(self, D, d, full, width=128, depth=2, heads=4):
        super().__init__()
        self.f = Feats(D, d, full)
        self.pr, self.po = nn.Linear(self.f.row_dim, width), nn.Linear(self.f.opt_dim, width)
        lay = nn.TransformerEncoderLayer(width, heads, 2 * width, 0.0, activation="gelu", batch_first=True,
                                         norm_first=True)
        self.enc = nn.TransformerEncoder(lay, depth, enable_nested_tensor=False)
        self.out = nn.Linear(width, 1)

    def forward_rows(self, D, ri, O):
        """ri [B] rows, O: padded menu length (host-planned). Returns [B, O] outputs and the flat option index."""
        st = torch.as_tensor(0, device=ri.device)
        start = D.row_start[ri]
        n = D.row_nopt[ri]
        ar = torch.arange(O, device=ri.device)
        m = ar[None] < n[:, None]
        oi = torch.where(m, start[:, None] + ar[None], st)
        x = torch.cat([self.pr(self.f.row(D, ri))[:, None], self.po(self.f.opt(D, oi.reshape(-1))).view(len(ri), O, -1)], 1)
        keep = torch.cat([torch.ones_like(m[:, :1]), m], 1)
        h = self.enc(x, src_key_padding_mask=~keep)
        return self.out(h[:, 1:]).squeeze(-1), oi, m


def n_params(m):
    return sum(p.numel() for p in m.parameters())


# ---------------------------------------------------------------- training (all on the device, no per-step sync)

def train_opt_head(head, D: Dev, weight: torch.Tensor, target: torch.Tensor, steps: int, bs: int, dev: str, amp: bool,
                   kind: str = "huber", lr: float = 1e-3, seed: int = 21900, rows_subset=None):
    """Random minibatches of options with weight > 0 (sampled by index on the device). kind: huber | mse | bce."""
    g = torch.Generator(device=dev).manual_seed(seed)
    pool = torch.nonzero(weight > 0).squeeze(1) if rows_subset is None else rows_subset
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=1e-4, fused=dev.startswith("cuda") or None)
    scaler = torch.amp.GradScaler("cuda") if amp else None
    tot = torch.zeros((), device=dev)
    head.train()
    for s in range(steps):
        for pg in opt.param_groups:
            pg["lr"] = lr * 0.5 * (1 + math.cos(math.pi * s / max(steps, 1)))
        idx = pool[torch.randint(0, len(pool), (bs,), device=dev, generator=g)]
        with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=amp):
            out = head(D, idx)
        out = out.float()
        w = weight[idx]
        if kind == "huber":
            loss = (F.huber_loss(out, target[idx], delta=0.05, reduction="none") * w).sum() / w.sum().clamp(min=1e-6)
        elif kind == "mse":
            loss = (((out - target[idx]) ** 2) * w).sum() / w.sum().clamp(min=1e-6)
        else:
            loss = (F.binary_cross_entropy_with_logits(out, target[idx], reduction="none") * w).sum() / w.sum().clamp(min=1e-6)
        opt.zero_grad(set_to_none=True)
        if scaler:
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(head.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
        else:
            loss.backward()
            torch.nn.utils.clip_grad_norm_(head.parameters(), 1.0)
            opt.step()
        tot += loss.detach()
    return float(tot) / max(steps, 1)        # one read at the end


def train_rank_head(head, D: Dev, steps, bs, dev, amp, lr=1e-3, seed=21901):
    """RK: pairwise logistic loss on (tried move, favourite) and (tried move, best tried) pairs, weighted by |dQ diff|."""
    b = D.basics
    r_of = D.row_of_h
    ti = D.tried_idx_h
    fav_flat = D.start_h[r_of[ti]] + b["fav"][r_of[ti]]
    best_flat = D.start_h[r_of[ti]] + np.where(b["tried"], b["qz"], -np.inf).argmax(1)[r_of[ti]]
    a_i = np.concatenate([ti, ti])
    b_i = np.concatenate([fav_flat, best_flat])
    keep = a_i != b_i
    a_i, b_i = a_i[keep], b_i[keep]
    dq = D.dq_h
    diff = dq[a_i] - dq[b_i]
    T = lambda x, dt=None: torch.as_tensor(x, device=dev, dtype=dt)
    A, Bp, S, W = T(a_i), T(b_i), T(np.sign(diff).astype(np.float32)), T(np.abs(diff).astype(np.float32))
    g = torch.Generator(device=dev).manual_seed(seed)
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=1e-4, fused=dev.startswith("cuda") or None)
    scaler = torch.amp.GradScaler("cuda") if amp else None
    tot = torch.zeros((), device=dev)
    for s in range(steps):
        idx = torch.randint(0, len(A), (bs,), device=dev, generator=g)
        with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=amp):
            sa, sb = head(D, A[idx]), head(D, Bp[idx])
        loss = (F.softplus(-(sa.float() - sb.float()) * S[idx]) * W[idx]).sum() / W[idx].sum().clamp(min=1e-6)
        opt.zero_grad(set_to_none=True)
        if scaler:
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
        else:
            loss.backward()
            opt.step()
        tot += loss.detach()
    return float(tot) / max(steps, 1)


def plan_row_batches(nopt: np.ndarray, rows: np.ndarray, bs_opts: int, rng) -> list[tuple[np.ndarray, int]]:
    """Host plan for the attention head: rows grouped by menu size so each batch pads little."""
    rows = rows[np.argsort(nopt[rows], kind="stable")]
    out, i = [], 0
    while i < len(rows):
        O = int(nopt[rows[min(i + 1, len(rows) - 1)]])
        k = max(8, bs_opts // max(O, 1))
        part = rows[i:i + k]
        out.append((part, int(nopt[part].max())))
        i += k
    rng.shuffle(out)
    return out


def train_attn_head(head, D: Dev, steps, bs_opts, dev, amp, lr=1e-3, seed=21903, rows_keep=None):
    rng = np.random.default_rng(seed)
    rows = np.nonzero(D.basics["fav_tried"])[0] if rows_keep is None else rows_keep
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=1e-4, fused=dev.startswith("cuda") or None)
    scaler = torch.amp.GradScaler("cuda") if amp else None
    tot = torch.zeros((), device=dev)
    s = 0
    while s < steps:
        for part, O in plan_row_batches(D.nopt_h, rows, bs_opts, rng):
            if s >= steps:
                break
            for pg in opt.param_groups:
                pg["lr"] = lr * 0.5 * (1 + math.cos(math.pi * s / max(steps, 1)))
            ri = torch.as_tensor(part, device=dev)
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=amp):
                out, oi, m = head.forward_rows(D, ri, O)
            w = D.w_dq[oi] * m
            loss = (F.huber_loss(out.float(), D.dq[oi], delta=0.05, reduction="none") * w).sum() / w.sum().clamp(min=1e-6)
            opt.zero_grad(set_to_none=True)
            if scaler:
                scaler.scale(loss).backward()
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(head.parameters(), 1.0)
                scaler.step(opt)
                scaler.update()
            else:
                loss.backward()
                opt.step()
            tot += loss.detach()
            s += 1
    return float(tot) / max(steps, 1)


@torch.no_grad()
def predict_opts(head, D: Dev, dev: str, bs: int = 65536) -> np.ndarray:
    head.eval()
    N = len(D.row_of_h)
    out = torch.empty(N, device=dev)
    for s in range(0, N, bs):
        idx = torch.arange(s, min(N, s + bs), device=dev)
        out[s:s + bs] = head(D, idx).float()
    head.train()
    return out.cpu().numpy()


@torch.no_grad()
def predict_attn(head, D: Dev, dev: str, bs_opts: int = 65536) -> np.ndarray:
    head.eval()
    out = np.zeros(len(D.row_of_h), np.float32)
    rng = np.random.default_rng(0)
    for part, O in plan_row_batches(D.nopt_h, np.arange(D.R), bs_opts, rng):
        o, oi, m = head.forward_rows(D, torch.as_tensor(part, device=dev), O)
        out[oi[m].cpu().numpy()] = o[m].float().cpu().numpy()
    head.train()
    return out


@torch.no_grad()
def predict_rows(head, D: Dev, dev: str, bs: int = 65536) -> np.ndarray:
    head.eval()
    out = torch.cat([head(D, torch.arange(s, min(D.R, s + bs), device=dev)).float() for s in range(0, D.R, bs)])
    head.train()
    return out.cpu().numpy()


def to_padded(D: Dev, flat: np.ndarray, O: int, fill=NEG) -> np.ndarray:
    out = np.full((D.R, O), fill, np.float64)
    out[D.row_of_h, D.oj_h] = flat
    return out


# ---------------------------------------------------------------- rules and scoring

def dq_rules(r: Rows, dq_hat: np.ndarray, delta: float, tau: float = TAU) -> dict:
    valid = r.logpi > NEG / 2
    fav = r.logpi.argmax(1)
    best = np.where(valid, dq_hat, -np.inf).argmax(1)
    top = dq_hat[np.arange(r.R), best]
    primary = np.where(top > delta, best, fav)
    secondary = np.where(valid, r.logpi + dq_hat / tau, -np.inf).argmax(1)
    return {"primary": {"pick": primary}, "secondary": {"pick": secondary}}


def choose_delta(cal: Rows, dq_hat_cal: np.ndarray) -> tuple[float, list]:
    tab = []
    for d in DELTAS:
        pk = dq_rules(cal, dq_hat_cal, d)["primary"]["pick"]
        v = LS.policy_values(cal, LS.basics(cal), pk, None)
        tab.append((d, float(v["gain"].mean()), float(v["changed"].mean())))
    best = max(tab, key=lambda t: t[1])
    return best[0], tab


def pearson_tried(D: Dev, pred_flat: np.ndarray) -> float:
    ti = D.tried_idx_h
    fav_flat = D.start_h[D.row_of_h[ti]] + D.basics["fav"][D.row_of_h[ti]]
    ti = ti[ti != fav_flat]
    if len(ti) < 3:
        return float("nan")
    return float(np.corrcoef(pred_flat[ti], D.dq_h[ti])[0, 1])


def score_dq(name, cal_D, cal_r, val_D, val_r, pred_cal, pred_val, out_dir, seed=21900, B=1000):
    O_c, O_v = cal_r.logpi.shape[1], val_r.logpi.shape[1]
    hat_c, hat_v = to_padded(cal_D, pred_cal, O_c, -1.0), to_padded(val_D, pred_val, O_v, -1.0)
    delta, tab = choose_delta(cal_r, hat_c)
    rv, rc = dq_rules(val_r, hat_v, delta), dq_rules(cal_r, hat_c, delta)
    pols = {}
    for rule in ("primary", "secondary"):
        nz = LS.matched_noise(cal_r, rc[rule]["pick"], val_r, seed=seed)
        pols[rule] = rv[rule]
        pols[f"noise_{rule}"] = {"pick": nz["pick"]}
    pols["unchanged"] = {"pick": val_r.logpi.argmax(1)}
    res = LS.score(val_r, pols, B=B, seed=seed)
    for rule in ("primary", "secondary"):
        p, nz = res["policies"][rule], res["policies"][f"noise_{rule}"]
        p_diff = LS.score(val_r, {rule: pols[rule], "n": pols[f"noise_{rule}"]}, B=B, seed=seed, ref="n")
        p["G_minus_noise"] = p_diff["policies"][rule]["G_minus_n"]
        p["G_minus_noise_ci"] = p_diff["policies"][rule]["G_minus_n_ci"]
    res["delta"], res["delta_table"] = delta, tab
    res["pearson_tried"] = round(pearson_tried(val_D, pred_val), 4)
    (out_dir / f"score_{name}.json").write_text(json.dumps(res, indent=1) + "\n")
    p = res["policies"]["primary"]
    return {"name": name, "recovery": p["recovery"], "recovery_ci": p["recovery_ci"], "G": p["G"],
            "G_minus_noise": p["G_minus_noise"], "G_minus_noise_ci": p["G_minus_noise_ci"],
            "change_rate": p["change_rate"], "unsupported_picks": p["unsupported_picks"],
            "secondary_recovery": res["policies"]["secondary"]["recovery"], "delta": delta,
            "pearson_tried": res["pearson_tried"], "teacher_G": res["teacher"]["G"]}


def selection_curve(val_D: Dev, score: np.ndarray, thr: float, B: int = 1000, seed: int = 0):
    b = val_D.basics
    gain = np.maximum(b["gain_teacher"], 0)
    work = np.exp(val_D.work_h)
    sel = score >= thr
    return sel, float(gain[sel].sum() / max(gain.sum(), 1e-12)), float(work[sel].sum() / max(work.sum(), 1e-12))


def det_eval(name_scores: dict, cal_D: Dev, val_D: Dev, work_hat_cal: np.ndarray, work_hat_val: np.ndarray,
             val_r: Rows, B: int = 1000, seed: int = 21900) -> dict:
    """Captured gain for each detector: top 25% of decisions, and at 25% predicted work (threshold frozen on
    calibration games), with paired bootstrap differences between detectors by game."""
    b = val_D.basics
    gain = np.maximum(b["gain_teacher"], 0)
    work = np.exp(val_D.work_h)
    inv, W, C = LS._boot_idx(val_r.cluster, B, seed)
    cl = lambda x: np.bincount(inv, weights=x.astype(np.float64), minlength=C)
    g_tot = W @ cl(gain)
    res, sels = {}, {}
    for name, (s_cal, s_val) in name_scores.items():
        q = np.quantile(s_cal, 0.75)
        o = np.argsort(-s_cal)
        cw = np.cumsum(np.exp(work_hat_cal[o]))
        k = int(np.searchsorted(cw, 0.25 * cw[-1]))
        thr_w = s_cal[o[min(k, len(o) - 1)]]
        top_sel, top_cap, top_work = selection_curve(val_D, s_val, q)
        w_sel, w_cap, w_work = selection_curve(val_D, s_val, thr_w)
        sels[name] = (top_sel, w_sel)
        res[name] = {"top25_captured": round(top_cap, 4), "top25_rows": round(float(top_sel.mean()), 4),
                     "top25_work": round(top_work, 4), "eqwork_captured": round(w_cap, 4),
                     "eqwork_actual_work": round(w_work, 4), "eqwork_rows": round(float(w_sel.mean()), 4),
                     "top25_ci": LS._ci(W @ cl(gain * top_sel) / g_tot), "eqwork_ci": LS._ci(W @ cl(gain * w_sel) / g_tot)}
    # uniform at the same actual work as each detector's equal-work selection (20 random draws)
    rng = np.random.default_rng(seed)
    for name in list(res):
        target = res[name]["eqwork_actual_work"]
        caps = []
        for _ in range(20):
            o = rng.permutation(val_D.R)
            cw = np.cumsum(work[o])
            pick = o[:int(np.searchsorted(cw, target * cw[-1]))]
            caps.append(gain[pick].sum() / max(gain.sum(), 1e-12))
        res[name]["uniform_same_work_captured"] = round(float(np.mean(caps)), 4)
    for a, bname in (("DET", "DETc"),):
        if a in sels and bname in sels:
            for i, tag in ((0, "top25"), (1, "eqwork")):
                d = W @ cl(gain * (sels[a][i].astype(float) - sels[bname][i].astype(float))) / g_tot
                res[f"{a}_minus_{bname}_{tag}"] = {"diff": round(float(res[a][f"{tag}_captured"] - res[bname][f"{tag}_captured"]), 4),
                                                   "ci": LS._ci(d)}
    return res


# ---------------------------------------------------------------- main

def make_splits(a, model, dev, d, out_dir):
    after = bool(getattr(a, "after", False))
    man = json.loads(Path(a.manifest).read_text())
    if man.get("passed") != 1:
        raise SystemExit("manifest did not pass")
    tr = [r for r in man["shards"] if r["split"] == "train"]
    va = [r for r in man["shards"] if r["split"] == "val"]
    rng = np.random.default_rng(a.seed)
    cal_set = set(rng.permutation(len(tr))[:max(1, round(a.calib_frac * len(tr)))].tolist())
    groups = {"fit": [r for i, r in enumerate(tr) if i not in cal_set], "cal": [r for i, r in enumerate(tr) if i in cal_set],
              "val": va}
    if a.max_shards:
        groups = {k: v[:max(1, a.max_shards if k == "fit" else max(1, a.max_shards // 4))] for k, v in groups.items()}
    splits = {}
    for k, recs in groups.items():
        t = time.time()
        sp = load_split([Path(r["path"]) for r in recs], [int(r["source"]) for r in recs], model, dev, d, after)
        splits[k] = sp
        log(out_dir, {"event": "features", "split": k, "shards": len(recs), "rows": sp.rows.R, "options": len(sp.opt),
                      "parity": sp.parity, "s": round(time.time() - t, 1)})
    return splits


def main():
    from train_distill import load_cards_meta, POOL_TSV, resolve_device
    from model import load as load_model
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--init", required=True)
    ap.add_argument("--cards-meta", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage", type=int, choices=[1, 2], default=1)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--amp", choices=["fp16", "none"], default="fp16")
    ap.add_argument("--calib-frac", type=float, default=0.1, help="training shards (whole games) used to set thresholds")
    ap.add_argument("--epochs", type=float, default=4.0, help="passes over the tried moves (DQ) / decisions (DET)")
    ap.add_argument("--bs", type=int, default=8192)
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--max-shards", type=int, default=0, help="smoke: limit shards per split")
    ap.add_argument("--seed", type=int, default=21900)
    ap.add_argument("--force-stage2", action="store_true", help="smoke only: run stage 2 whatever stage 1 said")
    ap.add_argument("--after", action="store_true", help="exp 203: add DQa (after-move inputs) and DQt; gate on DQa")
    ap.add_argument("--smoke-min", type=float, default=0.0, help="exp 203: write smoke.json, go_on = DQa recovery >= this")
    ap.add_argument("--stage1-only-dq", action="store_true", help="exp 203 smoke: skip the detectors (DET, DETc)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dev = resolve_device(a.device)
    amp = a.amp == "fp16" and dev.startswith("cuda")
    torch.manual_seed(a.seed)
    if a.stage == 2 and not a.force_stage2:
        s1 = json.loads((out / "stage1.json").read_text())
        if not s1["gate"]["run_stage2"]:
            log(out, {"event": "stage2_skipped", "reason": s1["gate"]["band"]})
            return
    t0 = time.time()
    spec, tables = load_cards_meta(a.cards_meta, POOL_TSV)
    model = load_model(a.init, spec, tables, dev)
    for p in model.parameters():
        p.requires_grad_(False)
    d = model.cfg.d
    w0 = {k: v.clone() for k, v in model.state_dict().items()}
    sp = make_splits(a, model, dev, d, out)
    par = {k: v.parity for k, v in sp.items()}
    D = {k: Dev(v, dev) for k, v in sp.items()}
    fit, cal, val = D["fit"], D["cal"], D["val"]
    cal_r, val_r = sp["cal"].rows, sp["val"].rows
    for k in ("fit", "cal", "val"):
        D[k].row_start = torch.as_tensor(D[k].start_h, device=dev)
        D[k].row_nopt = torch.as_tensor(D[k].nopt_h, device=dev)
    n_tried = int((fit.w_dq > 0).sum())
    steps_dq = max(50, int(a.epochs * n_tried / a.bs))
    steps_det = max(50, int(a.epochs * fit.R / a.bs))
    log(out, {"event": "start", "stage": a.stage, "device": dev, "amp": amp, "fit_rows": fit.R, "fit_tried": n_tried,
              "steps_dq": steps_dq, "steps_det": steps_det, "teacher_G_val": round(float(val.basics["gain_teacher"].mean()), 6)})
    res = {"stage": a.stage, "parity": par, "steps_dq": steps_dq, "steps_det": steps_det}

    if a.stage == 1:
        dq_res = {}
        heads = {}
        arms = [("DQ", True, fit.w_dq, False), ("DQn", True, fit.w_dqn, False), ("DQc", False, fit.w_dq, False)]
        if a.after:
            arms.insert(1, ("DQa", True, fit.w_dq, True))
        tried_only = lambda Dx, p: np.where(Dx.has_h, p, -1.0) if a.after else p  # 203: picks among tried moves only
        for name, full, wt, aft in arms:
            t = time.time()
            h = OptHead(fit, d, full, after=aft).to(dev)
            loss = train_opt_head(h, fit, wt, fit.dq, steps_dq, a.bs, dev, amp, seed=a.seed)
            heads[name] = h
            pc, pv = predict_opts(h, cal, dev), predict_opts(h, val, dev)
            dq_res[name] = score_dq(name, cal, cal_r, val, val_r, tried_only(cal, pc) if aft else pc,
                                    tried_only(val, pv) if aft else pv, out, seed=a.seed, B=a.bootstrap)
            dq_res[name].update(train_loss=round(loss, 6), params=n_params(h), s=round(time.time() - t, 1))
            log(out, {"event": "fit", **dq_res[name]})
            if a.after and name == "DQ":  # like-for-like control for DQa: DQ's predictions, tried moves only
                dq_res["DQt"] = score_dq("DQt", cal, cal_r, val, val_r, tried_only(cal, pc), tried_only(val, pv), out,
                                         seed=a.seed, B=a.bootstrap)
                log(out, {"event": "fit", **dq_res["DQt"]})
        dq = dq_res["DQa"] if a.after else dq_res["DQ"]
        if a.smoke_min > 0:
            sm = {"go_on": int(dq["recovery"] >= a.smoke_min), "smoke_min": a.smoke_min,
                  **{k: {kk: v[kk] for kk in ("recovery", "recovery_ci", "G_minus_noise_ci", "pearson_tried", "change_rate")}
                     for k, v in dq_res.items()}, "parity": par}
            (out / "smoke.json").write_text(json.dumps(sm, indent=1) + "\n")
            log(out, {"event": "smoke", **sm})
        if dq["pearson_tried"] >= 0.3 and dq["recovery"] < 0.05 and not a.stage1_only_dq:
            h = OptHead(fit, d, True).to(dev)
            loss = train_rank_head(h, fit, steps_dq, a.bs, dev, amp)
            dq_res["RK"] = score_dq("RK", cal, cal_r, val, val_r, predict_opts(h, cal, dev), predict_opts(h, val, dev),
                                    out, seed=a.seed, B=a.bootstrap)
            dq_res["RK"]["train_loss"] = round(loss, 6)
            log(out, {"event": "fit", **dq_res["RK"]})
        # detectors and the pre-search work regressor (cheap features only, trained on fit games)
        det_scores = {}
        ridx_fit = torch.ones(fit.R, device=dev)
        for name, full in (() if a.stage1_only_dq else (("DET", True), ("DETc", False))):
            h = RowHead(fit, d, full).to(dev)
            loss = train_opt_head(h, fit, ridx_fit, fit.det, steps_det, a.bs, dev, amp, kind="bce", seed=a.seed)
            det_scores[name] = (predict_rows(h, cal, dev), predict_rows(h, val, dev))
            log(out, {"event": "fit", "name": name, "train_loss": round(loss, 5)})
        det_res = {}
        if det_scores:
            wh = RowHead(fit, d, False).to(dev)
            train_opt_head(wh, fit, ridx_fit, fit.work, steps_det, a.bs, dev, amp, kind="mse", seed=a.seed)
            work_cal, work_val = predict_rows(wh, cal, dev), predict_rows(wh, val, dev)
            det_res = det_eval(det_scores, cal, val, work_cal, work_val, val_r, B=a.bootstrap, seed=a.seed)
        log(out, {"event": "det", **{k: v for k, v in det_res.items()}})
        rec = dq["recovery"]
        band = "promising" if rec >= 0.20 else ("interesting" if rec >= 0.05 else "stop")
        e_top = det_res.get("DET_minus_DETc_top25", {})
        e_w = det_res.get("DET_minus_DETc_eqwork", {})
        det_edge = bool(e_top.get("diff", 0) >= 0.05)
        det_edge_w = bool(e_w.get("diff", 0) >= 0.05 and e_w.get("ci", [0])[0] > 0)
        parity_ok = all(p["cache_vs_live"] < 1e-4 for p in par.values())
        res.update(dq=dq_res, det=det_res, gate={
            "band": band, "dq_recovery": rec, "gate_arm": "DQa" if a.after else "DQ", "det_edge_top25": det_edge, "det_edge_equal_work": det_edge_w,
            "run_stage2": band in ("promising", "interesting"),
            "det_allocator_test": det_edge_w, "parity_ok": parity_ok,
            "note": "offline only; a pass needs the fresh-world cohort (seed 21902) before any match (190 section 8)"})
        for name, h in heads.items():
            torch.save({"state": h.state_dict(), "kind": name}, out / f"head_{name}.pt")
    else:
        # stage 2a: nested data curve at fixed steps
        u = (np.abs(sp["fit"].rows.cluster * 2654435761) % 2 ** 32) / 2 ** 32
        b_fit = fit.basics
        best_card = np.take_along_axis(sp["fit"].rows.card, np.where(b_fit["tried"], b_fit["qz"], -np.inf).argmax(1)[:, None], 1)[:, 0]
        fav_card = np.take_along_axis(sp["fit"].rows.card, b_fit["fav"][:, None], 1)[:, 0]
        pairs = {}
        for k in zip(fav_card.tolist(), best_card.tolist()):
            pairs[k] = pairs.get(k, 0) + 1
        bv = val.basics
        vb = np.take_along_axis(val_r.card, np.where(bv["tried"], bv["qz"], -np.inf).argmax(1)[:, None], 1)[:, 0]
        vf = np.take_along_axis(val_r.card, bv["fav"][:, None], 1)[:, 0]
        fam = np.array([pairs.get(k, 0) for k in zip(vf.tolist(), vb.tolist())])
        terc = np.quantile(fam, [1 / 3, 2 / 3])
        unfam = fam <= terc[0]
        curve = []
        for frac in (0.125, 0.25, 0.5, 1.0):
            keep_rows = u < frac
            sub = torch.nonzero(torch.as_tensor(keep_rows, device=dev)[fit.row_of] & (fit.w_dq > 0)).squeeze(1)
            h = OptHead(fit, d, True).to(dev)
            train_opt_head(h, fit, fit.w_dq, fit.dq, steps_dq, a.bs, dev, amp, seed=a.seed, rows_subset=sub)
            pv = predict_opts(h, val, dev)
            s = score_dq(f"curve_{frac:g}", cal, cal_r, val, val_r, predict_opts(h, cal, dev), pv, out, seed=a.seed,
                         B=a.bootstrap)
            pk = dq_rules(val_r, to_padded(val, pv, val_r.logpi.shape[1], -1.0), s["delta"])["primary"]["pick"]
            sub_r = val_r.take(unfam)
            su = LS.score(sub_r, {"p": {"pick": pk[unfam]}}, B=a.bootstrap, seed=a.seed)
            s["unfamiliar_recovery"] = su["policies"]["p"]["recovery"]
            s["frac"] = frac
            s["_gain"] = LS.policy_values(val_r, LS.basics(val_r), pk, None)["gain"]
            curve.append(s)
            log(out, {"event": "curve", **{k: v for k, v in s.items() if k != "_gain"}})
        slopes = [round(curve[i + 1]["unfamiliar_recovery"] - curve[i]["unfamiliar_recovery"], 4) for i in range(3)]
        inv, W, C = LS._boot_idx(val_r.cluster, a.bootstrap, a.seed)
        cl = lambda x: np.bincount(inv, weights=x, minlength=C)
        n_b = W @ cl(np.ones(val_r.R))
        last = W @ cl(curve[3]["_gain"] - curve[2]["_gain"]) / n_b
        res["curve"] = [{k: v for k, v in s.items() if k != "_gain"} for s in curve]
        res["curve_unfamiliar_slopes"] = slopes
        res["final_doubling_G_diff_ci"] = LS._ci(last)
        res["fund_more_waves"] = bool(min(slopes) >= 0.03 and LS._ci(last)[0] > 0)
        # stage 2b: architecture at matched parameters, one change at a time
        attn = AttnHead(fit, d, True).to(dev)
        target = n_params(attn)
        width = min(range(64, 1025, 16), key=lambda w: abs(n_params(OptHead(fit, d, True, width=w)) - target))
        dwidth = min(range(32, 513, 8), key=lambda w: abs(n_params(OptHead(fit, d, True, width=w, depth=8, res=True)) - target))
        arch = {}
        for name, h in (("A_mlp", OptHead(fit, d, True, width=width).to(dev)),
                        ("A_deep", OptHead(fit, d, True, width=dwidth, depth=8, res=True).to(dev)),
                        ("A_attn", attn)):
            if name == "A_attn":
                train_attn_head(h, fit, steps_dq, a.bs, dev, amp)
                pc, pv = predict_attn(h, cal, dev), predict_attn(h, val, dev)
            else:
                train_opt_head(h, fit, fit.w_dq, fit.dq, steps_dq, a.bs, dev, amp, seed=a.seed)
                pc, pv = predict_opts(h, cal, dev), predict_opts(h, val, dev)
            arch[name] = score_dq(name, cal, cal_r, val, val_r, pc, pv, out, seed=a.seed, B=a.bootstrap)
            arch[name]["params"] = n_params(h)
            log(out, {"event": "arch", **arch[name]})
        res["arch"] = arch
        res["deeper_or_attending_worth_it"] = {
            k: bool(arch[k]["recovery"] - arch["A_mlp"]["recovery"] >= 0.10) for k in ("A_attn", "A_deep")}
        res["not_done"] = "visible combat features (needs engine-side features)"
    drift = max(float((model.state_dict()[k] - w0[k]).abs().max()) for k in w0)
    res["frozen_weight_drift"] = drift
    res["wall_s"] = round(time.time() - t0, 1)
    (out / f"stage{a.stage}.json").write_text(json.dumps(res, indent=1) + "\n")
    log(out, {"event": "done", "stage": a.stage, "wall_s": res["wall_s"], "drift": drift,
              **({"gate": res["gate"]} if "gate" in res else {})})


if __name__ == "__main__":
    main()
