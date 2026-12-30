"""Offline search distillation for a-line models (from a4 + play-out search shards).

Trains an organic Model starting from a checkpoint (default: a4) on shards written by
`organic/searchgen.py` (Modal + Kaggle + Mac). Needs NO Go library at training time when
given `--cards-meta` (dumped once from Env via `--dump-meta`), so it boots in seconds on
Colab/cloud CUDA GPUs.

Key design choices (incorporating lessons from exp 074 and exp 080):
  1. Targets are rebuilt on the fly from stored (logpi, candq, candn) at any sharpness
     `--target-tau` (default 0.02, matching the crowned bot's play-out temperature; 0.0 =
     hard argmax of logpi + candq/0.02). Untried options preserve a4's original mass.
  2. Unsearched rows (`rec == 2`, ~75% of rows including mulligans/bottoming) get a forward
     KL anchor `KL(p_init || p_model)` (`--raw-kl`) using their stored `logpi`, preventing
     policy drift on decision kinds that play-out search does not search.
  3. Value head trains on real game outcomes `z` on unsearched rows, and a blend
     `(1 - value_blend) * z + value_blend * (2 * rootq - 1)` on searched rows.
  4. Optional `--disagree-boost` upweights searched rows where search's top move disagrees
     with a4's raw top move (exp 074 §6).
  5. Exports both `.pt` and `.orgw` (Go weights) at every saved epoch and `final`, ready
     for paired game-play evaluation at 1 s/move on the Mac.

Usage:
  # 1) Dump lightweight card spec + tables once (on Mac, ~2 MB, no Go needed on Colab):
  python organic/train_distill.py --dump-meta organic/runs/085-searchgen/cards_meta.pt

  # 2) Train on one or more shard directories:
  python organic/train_distill.py \
    --shards organic/runs/085-searchgen/modal/shards_l4/l4 \
    --cards-meta organic/runs/085-searchgen/cards_meta.pt \
    --init organic/runs/074-a4/A/final.pt \
    --out organic/runs/089-distill/P \
    --target-tau 0.02 --raw-kl 0.25 --value-blend 0.0 --epochs 6 --device auto
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import Model, ModelConfig, load as load_model, save as save_model  # noqa: E402
from rollout import Batch, _ranges  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A4_PT = ROOT / "organic/runs/074-a4/A/final.pt"
FORBIDDEN = ("opp_deck", "opp_hand", "opp_seen")

LOAD_KEYS = (
    "tok_f", "tok_i",
    "opt_i", "opt_f", "logpi", "candq", "candn", "tgt",
    "glo_f", "glo_i", "game", "seat", "ntok", "nopt", "act", "value", "rec", "rootq", "z",
)


def resolve_device(dev: str) -> str:
    if dev != "auto":
        return dev
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def sync_device(dev: str) -> None:
    if dev.startswith("cuda"):
        torch.cuda.synchronize()
    elif dev.startswith("mps"):
        torch.mps.synchronize()


def dump_cards_meta(out_path: Path, pool_path: Path) -> None:
    """Extract (spec, tables) from Env once and save as a ~2 MB portable .pt file."""
    from env import Env

    prow = [ln.split("\t") for ln in pool_path.read_text().splitlines()[1:]]
    decks = [pool_path.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"][:2]
    if not decks:
        raise SystemExit(f"no train decks in {pool_path}")
    probe = Env(decks, batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"spec": spec, "tables": tables}, out_path)
    mb = out_path.stat().st_size / (1024 * 1024)
    print(json.dumps({"dumped": str(out_path), "mb": round(mb, 2), "dims": spec["dims"]}), flush=True)


def load_cards_meta(meta_path: str, pool_path: Path):
    if meta_path:
        d = torch.load(meta_path, map_location="cpu", weights_only=False)
        return d["spec"], d["tables"]
    from env import Env

    prow = [ln.split("\t") for ln in pool_path.read_text().splitlines()[1:]]
    decks = [pool_path.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"][:2]
    probe = Env(decks, batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    return spec, tables


def export_orgw(path: Path, model: Model) -> int:
    """Export the model for Go inference without loading the Go library."""
    was_training = model.training
    model.eval()
    with torch.no_grad():
        card, ab = model.cards()
    A = model.cards.ab_i.shape[1]
    ts = {"card": card, "ab": ab.reshape(-1, ab.shape[-1])}
    for k, v in model.state_dict().items():
        if not k.startswith("cards."):
            ts[k] = v
    header, blobs, off = {}, [], 0
    for k, v in ts.items():
        a = v.detach().float().contiguous().cpu().numpy()
        header[k] = [off, list(a.shape)]
        blobs.append(a.ravel())
        off += a.size
    cfg = dict(model.cfg.__dict__)
    cfg["abilities"] = int(A)
    h = json.dumps({"cfg": cfg, "tensors": header}).encode()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        f.write(b"ORGW2\n" if model.cfg.incoming_targets else b"ORGW1\n")
        f.write(struct.pack("<I", len(h)))
        f.write(h)
        for b in blobs:
            f.write(b.astype("<f4").tobytes())
    os.replace(tmp, path)
    if was_training:
        model.train()
    return off


def discover_shards(paths: list[str], max_shards: int = 0) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix == ".npz":
            found.append(p)
        elif p.is_dir():
            found.extend(sorted(p.rglob("shard_*.npz")))
        else:
            found.extend(sorted(Path().glob(raw)))
    # deterministic deduplicated order
    seen, out = set(), []
    for p in sorted(found):
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            out.append(p)
    if max_shards > 0:
        out = out[:max_shards]
    if not out:
        raise SystemExit(f"no shard_*.npz found under {paths}")
    return out


def load_shard_batch(shards: list[Path]) -> tuple[Batch, int]:
    """Concatenate a list of verified shards into one Batch (checks no hidden-info arrays)."""
    chunks = {k: [] for k in LOAD_KEYS}
    games = 0
    for p in shards:
        z = np.load(p)
        bad = set(z.files) & set(FORBIDDEN)
        if bad:
            raise RuntimeError(f"hidden-information arrays in {p}: {sorted(bad)}")
        meta = json.loads(str(z["meta"]))
        games += int(meta.get("games", 0))
        for k in LOAD_KEYS:
            chunks[k].append(z[k])
    a = {k: np.concatenate(chunks[k], axis=0) for k in LOAD_KEYS}
    return Batch(a), games


def pad_opt(a: dict, key: str, opt_off: np.ndarray, rows: np.ndarray, O: int, fill: float = 0.0, dtype=np.float32):
    nopt = a["nopt"][rows].astype(np.int64)
    out = np.full((len(rows), O), fill, dtype)
    om = np.arange(O)[None] < nopt[:, None]
    out[om] = a[key][_ranges(opt_off[rows], nopt)]
    return out


def host_chunk(batch: Batch, part: np.ndarray, dev: str):
    """The original host path: pad one length chunk on the CPU and copy it to the device (model input, targets)."""
    a = batch.a
    ob = batch.tensors(part, dev)
    O = ob["opt_i"].shape[1]
    tg = {
        "rec": torch.from_numpy(a["rec"][part].astype(np.int32)).to(dev),
        "real": torch.ones(len(part), device=dev),
        "logpi": torch.from_numpy(pad_opt(a, "logpi", batch.opt_off, part, O, fill=0.0, dtype=np.float32)).to(dev),
        "candq": torch.from_numpy(pad_opt(a, "candq", batch.opt_off, part, O, fill=-1.0, dtype=np.float32)).to(dev),
        "candn": torch.from_numpy(pad_opt(a, "candn", batch.opt_off, part, O, fill=0, dtype=np.int32)).to(dev),
        "z": torch.from_numpy(a["z"][part].astype(np.float32)).to(dev),
        "rootq": torch.from_numpy(a["rootq"][part].astype(np.float32)).to(dev),
        "value0": torch.from_numpy(a["value"][part].astype(np.float32)).to(dev),
    }
    return ob, tg


class GpuData:
    """The whole dataset resident on the device, ragged as stored (tokens and options flat, with offsets), so a chunk
    is padded by a gather on the device instead of numpy on one CPU thread (183 note, 2026-12-15). Token features stay
    float16 as stored (1.1 M rows: ~4.3 GB) and become float32 per chunk. The host keeps only the small per-row arrays
    it needs to plan chunks (ntok, nopt, rec), so planning never waits on the device."""

    ROW = ("glo_f", "glo_i", "rec", "z", "rootq", "ntok", "nopt", "value")
    OPT = ("opt_i", "opt_f", "logpi", "candq", "candn")

    def __init__(self, batch: Batch, dev: str, tok_host: bool = False):
        a = batch.a
        T = lambda x: torch.from_numpy(np.ascontiguousarray(x)).to(dev)
        self.dev = dev
        self.n = batch.n
        # exp 189/190 (2026-12-15): tokens are ~85% of the bytes. When the whole wave does not fit beside training on
        # the GPU (a 16 GB T4 holds ~2.8M rows), tokens stay in pinned host memory and each chunk is gathered there
        # (torch, all host threads) and copied without blocking; everything else stays on the GPU.
        self.tok_host = bool(tok_host)
        pin = (lambda t: t.pin_memory()) if torch.cuda.is_available() else (lambda t: t)
        self.pin = pin
        if self.tok_host:
            self.tok_f = pin(torch.from_numpy(np.ascontiguousarray(a["tok_f"])))
            self.tok_i = pin(torch.from_numpy(np.ascontiguousarray(a["tok_i"].astype(np.int16))))
            self.tok_off_h = batch.tok_off[:-1].astype(np.int64)
        else:
            self.tok_f = T(a["tok_f"])                      # float16 as stored
            self.tok_i = T(a["tok_i"].astype(np.int16))
        self.tok_off = T(batch.tok_off[:-1].astype(np.int64))
        self.opt_off = T(batch.opt_off[:-1].astype(np.int64))
        self.r = {k: T(a[k].astype(np.int32) if a[k].dtype.kind in "iu" else a[k].astype(np.float32)) for k in self.ROW}
        self.o = {"opt_i": T(a["opt_i"].astype(np.int16)), "opt_f": T(a["opt_f"]), "logpi": T(a["logpi"].astype(np.float32)),
                  "candq": T(a["candq"].astype(np.float32)), "candn": T(a["candn"].astype(np.int32))}
        self.deck = ("deck_i" in a)
        if self.deck:
            self.r["deck_i"], self.r["deck_n"] = T(a["deck_i"].astype(np.int32)), T(a["deck_n"].astype(np.float32))
        self.ntok_h = a["ntok"].astype(np.int64)
        self.nopt_h = a["nopt"].astype(np.int64)
        self.rec_h = a["rec"].copy()
        self.ar = torch.arange(256, device=dev)

    def chunk(self, part: np.ndarray, real: int | None = None, T: int | None = None, O: int | None = None):
        """Model input and targets for rows `part` (host indices). The first `real` rows count (default all); the rest
        pad the chunk to a fixed size and carry zero weight. T / O: the padded token / option lengths (default: the
        longest in the chunk, rounded up to 16 / 8)."""
        dev = self.dev
        n = len(part)
        nt, no = self.ntok_h[part], self.nopt_h[part]
        T = T or -(-max(int(nt.max()), 1) // 16) * 16
        O = O or -(-max(int(no.max()), 1) // 8) * 8
        rows = torch.from_numpy(part.astype(np.int64)).to(dev, non_blocking=True)
        ar_t, ar_o = self.ar[:T], self.ar[:O]
        ntok = self.r["ntok"][rows]
        nopt = self.r["nopt"][rows]
        tm = ar_t[None] < ntok[:, None]
        om = ar_o[None] < nopt[:, None]
        ti_idx = torch.where(tm, self.tok_off[rows][:, None] + ar_t[None], 0)
        oi_idx = torch.where(om, self.opt_off[rows][:, None] + ar_o[None], 0)
        tmf, omf = tm.unsqueeze(-1), om.unsqueeze(-1)
        if self.tok_host:  # gather on the host (padded slots read token 0 and are zeroed by the mask on the device)
            tm_h = np.arange(T)[None] < nt[:, None]
            idx_h = np.where(tm_h, self.tok_off_h[part][:, None] + np.arange(T)[None], 0)
            it = torch.from_numpy(idx_h)
            tok_f = self.pin(self.tok_f[it]).to(dev, non_blocking=True)
            tok_i = self.pin(self.tok_i[it]).to(dev, non_blocking=True)
        else:
            tok_f, tok_i = self.tok_f[ti_idx], self.tok_i[ti_idx]
        ob = {
            "tok_f": (tok_f * tmf).float(),
            "tok_i": (tok_i * tmf).int(),
            "ntok": ntok, "nopt": nopt,
            "glo_f": self.r["glo_f"][rows], "glo_i": self.r["glo_i"][rows],
            "opt_i": (self.o["opt_i"][oi_idx] * omf).int(),
            "opt_f": (self.o["opt_f"][oi_idx] * omf).float(),
        }
        if self.deck:
            ob["deck_i"], ob["deck_n"] = self.r["deck_i"][rows], self.r["deck_n"][rows]
        # real-option positions, row-major, from the host's nopt (no device sync)
        bi = np.repeat(np.arange(n, dtype=np.int64), no)
        oj = _ranges(np.zeros(n, np.int64), no)
        ob["opt_bi"] = torch.from_numpy(bi).to(dev, non_blocking=True)
        ob["opt_oj"] = torch.from_numpy(oj).to(dev, non_blocking=True)
        realv = torch.ones(n, device=dev)
        if real is not None and real < n:
            realv[real:] = 0.0
        tg = {
            "rec": self.r["rec"][rows] * (realv > 0),
            "real": realv,
            "logpi": torch.where(om, self.o["logpi"][oi_idx], 0.0),
            "candq": torch.where(om, self.o["candq"][oi_idx], -1.0),
            "candn": torch.where(om, self.o["candn"][oi_idx], 0),
            "z": self.r["z"][rows], "rootq": self.r["rootq"][rows], "value0": self.r["value"][rows],
        }
        return ob, tg


def build_targets_and_loss(
    model,
    cards,
    ob: dict,
    tg: dict,
    dev: str,
    args,
    n_rows: int,
    w_s_norm: float,
    cnt_raw: int,
    v_w_norm: float,
    check_tgt_parity=None,
    amp: str | None = None,
):
    """Forward + exact distillation loss & diagnostics for one length chunk (ob: model input; tg: targets, from
    host_chunk or GpuData.chunk; rows with tg["real"] 0 pad a fixed-size chunk and count for nothing).

    Returns (loss_scalar, stat_sums_tensor) where stat_sums are unnormalized float32 sums on the device (summed across
    chunks/minibatches and read once per pass, divided by exact row counts for unbiased epoch means).
    check_tgt_parity: None, or the stored tgt padded like logpi (host path only).
    """
    amp = args.amp if amp is None else amp
    if amp != "none":
        amp_dtype = torch.bfloat16 if amp == "bf16" else torch.float16
        with torch.autocast(device_type=dev.split(":")[0], dtype=amp_dtype):
            logits, value = model(ob, cards=cards)
        logits, value = logits.float(), value.float()
    else:
        logits, value = model(ob, cards=cards)

    O = logits.shape[1]
    valid = torch.isfinite(logits)
    logp = torch.log_softmax(logits, dim=-1).masked_fill(~valid, 0.0)
    p = logp.exp() * valid

    rec = tg["rec"]
    real = tg["real"]
    ms = rec == 1
    mraw = rec == 2

    logpi = tg["logpi"]
    p_init = torch.exp(logpi).masked_fill(~valid, 0.0)
    # Normalize p_init defensively against tiny float32 rounding
    p_init = p_init / p_init.sum(dim=1, keepdim=True).clamp(min=1e-12)
    log_p_init = torch.log(p_init.clamp(min=1e-12)).masked_fill(~valid, 0.0)

    # Rebuild sharp search target on searched rows from (logpi, candq, candn)
    candq = tg["candq"]
    candn = tg["candn"]
    tried = (candn > 0) & valid & ms[:, None]
    keep = (~tried) & valid

    tau = args.target_tau
    score_tau = tau if tau > 0 else 0.02
    scores = (logpi + candq / score_tau).masked_fill(~tried, float("-inf"))
    # Avoid NaN softmax on unsearched rows (where all entries are -inf)
    has_tried = tried.any(dim=1, keepdim=True)
    safe_scores = torch.where(has_tried, scores, torch.zeros_like(scores))
    if tau > 0:
        w = torch.softmax(safe_scores, dim=-1).masked_fill(~tried, 0.0)
    else:
        best = safe_scores.argmax(dim=-1)
        w = torch.zeros_like(safe_scores).scatter_(1, best[:, None], 1.0) * tried.float()
    mass = (1.0 - (p_init * keep).sum(dim=1, keepdim=True)).clamp(min=0.0)
    target = torch.where(keep, p_init, w * mass)

    if check_tgt_parity is not None and ms.any() and abs(tau - 0.05) < 1e-6:
        stored_tgt = check_tgt_parity
        err = (target[tried] - stored_tgt[tried] * mass.expand_as(target)[tried]).abs().max().item()
        if err > 2e-3:
            raise AssertionError(f"rebuilt target parity mismatch at tau=0.05: max err {err:.6f}")

    # Disagreement indicator: search's top choice differs from a4's raw top choice
    top_init = logpi.masked_fill(~valid, float("-inf")).argmax(dim=-1)
    top_tgt = target.masked_fill(~valid, float("-inf")).argmax(dim=-1)
    top_mdl = logits.argmax(dim=-1)
    disagree = ms & (top_tgt != top_init)
    agree_on_diff = disagree & (top_mdl == top_tgt)
    agree_on_same = (ms & ~disagree) & (top_mdl == top_tgt)

    # exp 189: search's lead over the stored model's favourite, from the play-out scores alone (no prior term):
    # the best play-out score among tried moves minus the favourite's. 0 on unsearched rows and where the favourite
    # is search's best too.
    q_tried = candq.masked_fill(~tried, float("-inf"))
    has_s = tried.any(dim=1)
    best_q = torch.where(has_s, q_tried.max(dim=1).values, torch.zeros_like(candq[:, 0]))
    fav_tried = tried.gather(1, top_init[:, None]).squeeze(1)
    fav_q = candq.gather(1, top_init[:, None]).squeeze(1)
    lead = torch.where(has_s & fav_tried, best_q - fav_q, torch.zeros_like(best_q))
    gate = getattr(args, "lesson_mode", "off") == "gate"
    lesson = (lead >= float(args.lesson_lead)) if gate else torch.zeros_like(ms)
    # 16 Dec (189-190-k smoke): many rows hold exactly tied options (equivalent plays); the stored argmax and the
    # model's argmax then break the tie differently on float noise (Kaggle shards 0.7% of rows, all with a stored gap
    # of 0). Keeping / following counts any of the tied best moves.
    lp_m = logpi.masked_fill(~valid, float("-inf"))
    keeps = (lp_m >= lp_m.max(dim=1, keepdim=True).values - 1e-5).gather(1, top_mdl[:, None]).squeeze(1)
    follows = (q_tried >= q_tried.max(dim=1, keepdim=True).values - 1e-6).gather(1, top_mdl[:, None]).squeeze(1) & has_s

    # Policy loss on searched rows (cross-entropy to target, with optional disagree upweighting)
    ce_s_row = -(target * logp).sum(dim=1)
    log_tgt = torch.log(target.clamp(min=1e-12)).masked_fill(~valid, 0.0)
    h_tgt_row = -(target * log_tgt).sum(dim=1)
    kl_s_row = (ce_s_row - h_tgt_row).clamp(min=0.0)

    # Forward KL anchor: KL(p_init || p_model) = sum p_init * (log p_init - log p_model)
    kl_raw_row = (p_init * (log_p_init - logp)).sum(dim=1)
    if gate:
        # exp 189 "clear lessons": teach only the rows where search leads the favourite by --lesson-lead or more;
        # every other row, searched or not, is held to the stored model's own odds. w_s_norm = lessons in the
        # minibatch, cnt_raw = the rows held (the caller counts both on the host).
        if args.lesson_target == "scores":  # follow the play-out scores, ignoring the stored odds (166 section 10)
            sc_l = (candq / score_tau).masked_fill(~tried, float("-inf"))
            w_l = torch.softmax(torch.where(has_tried, sc_l, torch.zeros_like(sc_l)), dim=-1).masked_fill(~tried, 0.0)
            target_l = torch.where(keep, p_init, w_l * mass)
        else:
            target_l = target
        ce_l_row = -(target_l * logp).sum(dim=1)
        pi_s_loss = (ce_l_row * lesson.float()).sum() / max(w_s_norm, 1e-6)
        hold = (real > 0) & ~lesson
        pi_raw_loss = (kl_raw_row * hold.float()).sum() / max(cnt_raw, 1)
    else:
        row_w_s = ms.float() * torch.where(disagree, float(args.disagree_boost), 1.0)
        pi_s_loss = (ce_s_row * row_w_s).sum() / max(w_s_norm, 1e-6)
        # anchor on unsearched rows only
        pi_raw_loss = (kl_raw_row * mraw.float()).sum() / max(cnt_raw, 1)

    # Reverse KL to init across all rows (optional safety brake; 0 by default)
    ref_kl_row = (p * (logp - log_p_init)).sum(dim=1) * real
    ref_kl_loss = ref_kl_row.sum() / n_rows

    # Value loss: real outcome z on unsearched rows; blend of z and search rootq on searched rows
    z_out = tg["z"]
    rootq_v = 2.0 * tg["rootq"] - 1.0
    vt = torch.where(ms, (1.0 - args.value_blend) * z_out + args.value_blend * rootq_v, z_out)
    v_w = torch.where(ms, float(args.srch_v_w), 1.0) * real
    v_sq = (value - vt) ** 2
    v_loss = (v_sq * v_w).sum() / max(v_w_norm, 1e-6)

    loss = pi_s_loss + args.raw_kl * pi_raw_loss + args.vf * v_loss
    if args.ref_beta > 0:
        loss = loss + args.ref_beta * ref_kl_loss
    # exp 189: hold the value output to the stored model's own value (183: trained on results it memorised games)
    v_hold_sq = ((value - tg["value0"]) ** 2) * real
    if getattr(args, "value_hold", 0.0) > 0:
        loss = loss + args.value_hold * v_hold_sq.sum() / n_rows

    ent_row = -(p * logp).sum(dim=1)
    with torch.no_grad():
        v_mse_z_all = (((value - z_out) ** 2) * real).sum()
        v_mse_z_s = (((value - z_out) ** 2) * ms.float()).sum()
        v_mse_rq_s = (((value - rootq_v) ** 2) * ms.float()).sum()
        stats = torch.stack([
            real.sum(),
            ms.float().sum(),
            mraw.float().sum(),
            disagree.float().sum(),
            agree_on_diff.float().sum(),
            agree_on_same.float().sum(),
            (ce_s_row * ms.float()).sum(),
            (kl_s_row * ms.float()).sum(),
            (h_tgt_row * ms.float()).sum(),
            (kl_raw_row * mraw.float()).sum(),
            ref_kl_row.sum(),
            (ent_row * ms.float()).sum(),
            (ent_row * mraw.float()).sum(),
            v_mse_z_all,
            v_mse_z_s,
            v_mse_rq_s,
            (v_sq * v_w).sum(),
            (mraw & keeps).float().sum(),
            *_lead_stats(lead, ms, follows, keeps),
            v_hold_sq.sum(),
            lesson.float().sum(),
        ]).float()  # stays on the device: the caller reads the sums once per pass (no per-step sync)
    return loss, stats


LEAD_BANDS = ((0.01, 0.04), (0.04, 0.08), (0.08, 9.0))  # exp 189: search's lead over the favourite, in win chance


def _lead_stats(lead, ms, follow, keeps):
    """exp 189, the same yardstick for every arm: per lead band, searched rows in it and how many the model now
    follows (its top move = a best play-out score); then the searched rows with a lead under 0.01 and how many
    keep the stored model's favourite (any of its exactly tied favourites)."""
    out = []
    for lo, hi in LEAD_BANDS:
        b = (lead >= lo) & (lead < hi)
        out += [b.float().sum(), (b & follow).float().sum()]
    rest = ms & (lead < LEAD_BANDS[0][0])
    out += [rest.float().sum(), (rest & keeps).float().sum()]
    return out


STAT_NAMES = (
    "n", "n_s", "n_raw", "n_diff", "agree_diff", "agree_same",
    "ce_s", "kl_s", "h_tgt", "kl_raw", "ref_kl", "ent_s", "ent_raw",
    "v_mse_z", "v_mse_z_s", "v_mse_rq_s", "v_loss_w", "agree_raw",
    "n_1_4", "f_1_4", "n_4_8", "f_4_8", "n_8", "f_8", "n_rest", "k_rest", "v_sq_a4", "n_lesson",
)


def summarize_stats(sv: np.ndarray) -> dict:
    d = dict(zip(STAT_NAMES, sv.tolist()))
    n = max(d["n"], 1.0)
    ns = max(d["n_s"], 1.0)
    nr = max(d["n_raw"], 1.0)
    nd = max(d["n_diff"], 1.0)
    nsame = max(d["n_s"] - d["n_diff"], 1.0)
    return {
        "rows": int(round(d["n"])),
        "searched": int(round(d["n_s"])),
        "diff_rows": int(round(d["n_diff"])),
        "ce_s": round(d["ce_s"] / ns, 5),
        "kl_s": round(d["kl_s"] / ns, 5),
        "h_tgt": round(d["h_tgt"] / ns, 5),
        "kl_raw": round(d["kl_raw"] / nr, 5),
        "ref_kl": round(d["ref_kl"] / n, 5),
        "ent_s": round(d["ent_s"] / ns, 5),
        "ent_raw": round(d["ent_raw"] / nr, 5),
        "agree_diff": round(d["agree_diff"] / nd, 4),
        "agree_same": round(d["agree_same"] / nsame, 4),
        "agree_raw": round(d["agree_raw"] / nr, 4),  # exp 128: model's top move = the stored model's, unsearched rows
        "v_mse_z": round(d["v_mse_z"] / n, 5),
        "v_mse_z_s": round(d["v_mse_z_s"] / ns, 5),
        "v_mse_rq_s": round(d["v_mse_rq_s"] / ns, 5),
        # exp 189: follows search where it leads the favourite by 1-4, 4-8, 8+ points; keeps the favourite elsewhere
        "n_1_4": int(round(d["n_1_4"])), "follow_1_4": round(d["f_1_4"] / max(d["n_1_4"], 1.0), 4),
        "n_4_8": int(round(d["n_4_8"])), "follow_4_8": round(d["f_4_8"] / max(d["n_4_8"], 1.0), 4),
        "n_8": int(round(d["n_8"])), "follow_8": round(d["f_8"] / max(d["n_8"], 1.0), 4),
        "n_rest": int(round(d["n_rest"])), "keep_rest": round(d["k_rest"] / max(d["n_rest"], 1.0), 4),
        "v_mse_a4": round(d["v_sq_a4"] / n, 5),
        "lessons": int(round(d["n_lesson"])),
    }


def get_chunk(data, part: np.ndarray, real: int | None = None, T: int | None = None, O: int | None = None):
    """(model input, targets) for rows `part` from either data path."""
    if isinstance(data, GpuData):
        return data.chunk(part, real=real, T=T, O=O)
    return host_chunk(data, part, data.dev_hint)


def data_rec(data) -> np.ndarray:
    return data.a["rec"] if isinstance(data, Batch) else data.rec_h


@torch.no_grad()
def evaluate_batch(model: Model, data, dev: str, args, check_tgt_parity: bool = False, amp: str | None = None) -> dict:
    model.eval()
    model.set_cache()
    cards = model._cards
    tot = torch.zeros(len(STAT_NAMES), device=dev)
    ntok = data.a["ntok"] if isinstance(data, Batch) else data.ntok_h
    n = len(ntok)
    rec = data_rec(data)
    order = np.argsort(ntok, kind="stable")
    chunk_sz = max(256, args.minibatch // max(1, args.len_chunks))
    for s0 in range(0, n, chunk_sz):
        part = order[s0:s0 + chunk_sz]
        ob, tg = get_chunk(data, part)
        par = None
        if check_tgt_parity and s0 == 0 and isinstance(data, Batch):
            par = torch.from_numpy(pad_opt(data.a, "tgt", data.opt_off, part, ob["opt_i"].shape[1], fill=-1.0)).to(dev)
        _, st = build_targets_and_loss(
            model, cards, ob, tg, dev, args,
            n_rows=len(part), w_s_norm=max(float((rec[part] == 1).sum()), 1.0),
            cnt_raw=max(int((rec[part] == 2).sum()), 1),
            v_w_norm=float(len(part)),
            check_tgt_parity=par, amp=amp,
        )
        tot += st
    model.clear_cache()
    return summarize_stats(tot.cpu().double().numpy())


@torch.no_grad()
def amp_check(model: Model, data, dev: str, args, rows: int = 8192) -> dict:
    """Mixed precision vs float32 on the same rows (held-out when there are any): top-move agreement, logit and value
    differences, and the loss and its parts. Run once before training; --amp-min-agree aborts the run below it."""
    model.eval()
    model.set_cache()
    cards = model._cards
    ntok = data.a["ntok"] if isinstance(data, Batch) else data.ntok_h
    rec = data_rec(data)
    part = np.sort(np.random.default_rng(0).permutation(len(ntok))[:rows])
    part = part[np.argsort(ntok[part], kind="stable")]
    agree = n_valid = 0.0
    dl = dv = 0.0
    sums = {"none": torch.zeros(len(STAT_NAMES), device=dev), args.amp: torch.zeros(len(STAT_NAMES), device=dev)}
    for c in np.array_split(part, max(1, len(part) // 1024)):
        ob, tg = get_chunk(data, c)
        out = {}
        for mode in ("none", args.amp):
            if mode != "none":
                with torch.autocast(device_type=dev.split(":")[0], dtype=torch.bfloat16 if mode == "bf16" else torch.float16):
                    lg, v = model(ob, cards=cards)
            else:
                lg, v = model(ob, cards=cards)
            out[mode] = (lg.float(), v.float())
            _, st = build_targets_and_loss(model, cards, ob, tg, dev, args, n_rows=len(c),
                                           w_s_norm=max(float((rec[c] == 1).sum()), 1.0),
                                           cnt_raw=max(int((rec[c] == 2).sum()), 1), v_w_norm=float(len(c)), amp=mode)
            sums[mode] += st
        (l0, v0), (l1, v1) = out["none"], out[args.amp]
        ok = torch.isfinite(l0)
        multi = ok.sum(1) > 1
        agree += float(((l0.argmax(1) == l1.argmax(1)) & multi).sum())
        n_valid += float(multi.sum())
        dl = max(dl, float((l0 - l1).abs()[ok].max()))
        dv = max(dv, float((v0 - v1).abs().max()))
    model.clear_cache()
    s0, s1 = (summarize_stats(sums[m].cpu().double().numpy()) for m in ("none", args.amp))
    return {"amp": args.amp, "rows": int(len(part)), "top_agree": round(agree / max(n_valid, 1), 5),
            "max_logit_diff": round(dl, 4), "max_value_diff": round(dv, 4),
            "fp32": {k: s0[k] for k in ("ce_s", "kl_raw", "v_mse_z")}, "amp_stats": {k: s1[k] for k in ("ce_s", "kl_raw", "v_mse_z")}}


def manifest_split(path: str, verify: bool = True) -> tuple[list[Path], list[Path]]:
    """exp 189/190: the shared whole-game split pinned by organic/check_185.py (wave1.json): every arm and every
    experiment reads the same training and held-out shards, checked by hash, whatever directory layout they sit in."""
    man = json.loads(Path(path).read_text())
    if man.get("passed") != 1:
        raise SystemExit(f"{path}: manifest did not pass")
    train, val = [], []
    for r in man["shards"]:
        p = Path(r["path"])
        if verify:
            got = hashlib.sha256(p.read_bytes()).hexdigest()
            if got != r["sha256"]:
                raise SystemExit(f"{p}: sha256 {got[:12]} != manifest {r['sha256'][:12]}")
        (val if r["split"] == "val" else train).append(p)
    return train, val


class LoadLock:
    """Packed fits on one machine load (and drop their host copies) one at a time, so two 12 GB waves never sit in
    host memory together (Kaggle: 29 GB)."""

    def __init__(self, path: str):
        self.path, self.f = path, None

    def __enter__(self):
        if self.path:
            self.f = open(self.path, "a")
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self.f is not None:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()


def dataset_bytes(batch: Batch) -> int:
    return int(sum(v.nbytes for v in batch.a.values()))


def main():
    ap = argparse.ArgumentParser(description="Offline search distillation for organic a-line models")
    ap.add_argument("--dump-meta", default="", help="Dump (spec, tables) to this .pt path and exit")
    ap.add_argument("--deck-pool", default=str(POOL_TSV))
    ap.add_argument("--cards-meta", default="", help="Portable (spec, tables) .pt from --dump-meta")
    ap.add_argument("--shards", nargs="+", default=[], help="Shard dirs, files, or globs")
    ap.add_argument("--manifest", default="", help="exp 189/190: take shards and the train / held-out split from this "
                    "check_185 manifest (wave1.json; hashes checked) instead of --shards / --val-frac")
    ap.add_argument("--load-lock", default="", help="file lock held while loading and uploading (packed fits)")
    ap.add_argument("--tok-host", choices=["auto", "on", "off"], default="auto", help="--data device: keep token "
                    "arrays in pinned host memory (auto: when the dataset would take over --gpu-frac of the GPU)")
    ap.add_argument("--gpu-frac", type=float, default=0.75, help="--tok-host auto: share of GPU memory the data may use")
    ap.add_argument("--smoke-check", type=int, default=1, help="before training, require the unchanged model to "
                    "keep its favourite and stored value exactly on held-out rows (exp 189 section 9 arithmetic smoke)")
    ap.add_argument("--max-shards", type=int, default=0, help="Limit total shards loaded (for smokes)")
    ap.add_argument("--val-frac", type=float, default=0.06, help="Fraction of shards held out for val diagnostics")
    ap.add_argument("--train-frac", type=float, default=1.0, help="Use only this fraction of the training shards (same val split)")
    ap.add_argument("--train-pick-seed", type=int, default=-1, help="exp 187: with --train-frac, keep a seeded random "
                    "subset of the training shards (nested: a smaller fraction is inside a bigger one) instead of the first ones")
    ap.add_argument("--init", default=str(A4_PT), help="Starting checkpoint (.pt)")
    ap.add_argument("--fresh", default="", help="exp 128: start a new model with --init's settings changed, e.g. "
                    "'d=32,layers=1,ff=64' (random weights; --init gives only the settings)")
    ap.add_argument("--out", default="", help="Output run directory")
    ap.add_argument("--device", default="auto", help="auto|cuda|mps|cpu")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--amp", choices=["none", "bf16", "fp16"], default="bf16",
                    help="mixed precision (default bf16 since 2026-12-15; checked against float32 before training)")
    ap.add_argument("--amp-min-agree", type=float, default=0.98,
                    help="abort if the mixed-precision model's top move agrees with float32's on fewer of the checked rows")
    ap.add_argument("--data", choices=["device", "host"], default="device",
                    help="device: the dataset lives on the training device and chunks are padded there (default); "
                    "host: the original numpy padding and a copy per chunk")
    ap.add_argument("--compile", choices=["auto", "on", "off"], default="auto",
                    help="torch.compile the model's training forward (auto: on CUDA only; falls back to eager on error)")
    ap.add_argument("--fixed-shapes", choices=["auto", "on", "off"], default="auto",
                    help="pad every chunk to the same rows and to token / option lengths in steps of 32 / 16, so compiled "
                    "graphs are reused (auto: with --compile)")
    ap.add_argument("--target-tau", type=float, default=0.02, help="Target sharpness tau (0.0 = hard argmax at 0.02)")
    ap.add_argument("--disagree-boost", type=float, default=1.0, help="Weight multiplier on searched rows where search != a4 top")
    ap.add_argument("--raw-kl", type=float, default=0.25, help="Weight of forward KL(a4 || model) anchor on unsearched rows")
    ap.add_argument("--ref-beta", type=float, default=0.0, help="Optional reverse KL(model || a4) weight on all rows")
    ap.add_argument("--value-blend", type=float, default=0.0, help="Searched-row value target: (1-b)*z + b*(2*rootq-1)")
    ap.add_argument("--srch-v-w", type=float, default=1.0, help="Value loss weight multiplier on searched rows")
    ap.add_argument("--lesson-mode", choices=["off", "gate"], default="off", help="exp 189: gate = teach only the "
                    "searched rows where search's best play-out score leads the stored model's favourite by "
                    "--lesson-lead or more; hold every other row to the stored model's odds (weight --raw-kl)")
    ap.add_argument("--lesson-lead", type=float, default=0.04, help="exp 189: the lead (win chance) that makes a lesson")
    ap.add_argument("--lesson-target", choices=["scores", "prior"], default="scores", help="exp 189: target on a "
                    "lesson: scores = softmax(play-out scores / tau) over the tried moves; prior = the usual target "
                    "(stored odds x scores)")
    ap.add_argument("--value-hold", type=float, default=0.0, help="exp 189: weight of (value - stored model's value)^2 "
                    "on every row (use with --vf 0 to leave the value output as it was)")
    ap.add_argument("--vf", type=float, default=0.5, help="Value loss weight")
    ap.add_argument("--lr", type=float, default=1.5e-4)
    ap.add_argument("--min-lr", type=float, default=1.5e-5)
    ap.add_argument("--wd", type=float, default=1e-4)
    ap.add_argument("--warmup-frac", type=float, default=0.05)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--minibatch", type=int, default=4096)
    ap.add_argument("--len-chunks", type=int, default=8)
    ap.add_argument("--save-every", type=int, default=1, help="Save .pt + .orgw checkpoint every N epochs")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--check-parity", action="store_true", help="Assert rebuilt tau=0.05 target matches stored tgt")
    args = ap.parse_args()

    if args.dump_meta:
        dump_cards_meta(Path(args.dump_meta), Path(args.deck_pool))
        return

    if not (args.shards or args.manifest) or not args.out:
        raise SystemExit("--shards (or --manifest) and --out are required (unless --dump-meta is used)")

    dev = resolve_device(args.device)
    torch.set_num_threads(args.threads)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if dev.startswith("cuda"):
        torch.cuda.manual_seed_all(args.seed)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    load_lock = LoadLock(args.load_lock)
    load_lock.__enter__()
    t_load = time.perf_counter()
    if args.manifest:
        train_shards, val_shards = manifest_split(args.manifest)
    else:
        shards = discover_shards(args.shards, max_shards=args.max_shards)
        # Deterministic shard-level split so train and val share zero games
        n_val = max(1, int(round(len(shards) * args.val_frac))) if len(shards) >= 2 else 0
        rng = np.random.default_rng(args.seed)
        perm_sh = rng.permutation(len(shards))
        val_idx = set(perm_sh[:n_val].tolist())
        train_shards = [s for i, s in enumerate(shards) if i not in val_idx]
        val_shards = [s for i, s in enumerate(shards) if i in val_idx]
    if args.train_frac < 1.0:  # data-size curve (183, 15 Dec): fewer training games, identical held-out games
        n_keep = max(1, int(round(len(train_shards) * args.train_frac)))
        if args.train_pick_seed >= 0:  # exp 187: the first shards all come from one source; pick at random instead
            order = np.random.default_rng(args.train_pick_seed).permutation(len(train_shards))
            train_shards = [train_shards[i] for i in sorted(order[:n_keep].tolist())]
        else:
            train_shards = train_shards[:n_keep]

    train_batch, train_games = load_shard_batch(train_shards)
    val_batch, val_games = (load_shard_batch(val_shards) if val_shards else (None, 0))
    train_batch.dev_hint = dev
    if val_batch is not None:
        val_batch.dev_hint = dev
    load_s = time.perf_counter() - t_load

    spec, tables = load_cards_meta(args.cards_meta, Path(args.deck_pool))
    if args.fresh:
        ck = torch.load(args.init, map_location="cpu", weights_only=False)
        cfg = dict(ck["cfg"])
        for kv in args.fresh.split(","):
            k, v = kv.split("=")
            cfg[k.strip()] = type(cfg[k.strip()])(v) if not isinstance(cfg[k.strip()], bool) else v.strip() in ("1", "true", "True")
        torch.manual_seed(args.seed)
        model = Model(spec, tables, ModelConfig(**cfg)).to(dev)
    else:
        model = load_model(args.init, spec, tables, dev)

    # Precompute searched/disagree weights on host for unbiased minibatch normalization
    ta = train_batch.a
    n_train = train_batch.n
    rec_tr = ta["rec"]
    srch_tr = rec_tr == 1
    raw_tr = rec_tr == 2
    # Compute host-side disagree flag once (fast vectorized numpy? only needed for exact minibatch weight sum)
    # Actually approximate w_s_norm = exact sum of per-row searched weights in each minibatch:
    # precompute exact disagree mask on host in ~0.3s so minibatch normalization is exact.
    disagree_tr = np.zeros(n_train, dtype=bool)
    if args.disagree_boost != 1.0 and srch_tr.any():
        opt_off = train_batch.opt_off
        score_tau = args.target_tau if args.target_tau > 0 else 0.02
        for r in np.nonzero(srch_tr)[0]:
            s, e = int(opt_off[r]), int(opt_off[r + 1])
            lp = ta["logpi"][s:e]
            cn = ta["candn"][s:e]
            q = ta["candq"][s:e]
            tried = cn > 0
            top_init = int(np.argmax(lp))
            sc = np.where(tried, lp + q / score_tau, -1e9)
            top_tgt = int(np.argmax(sc))
            if top_tgt != top_init:
                disagree_tr[r] = True

    row_w_tr = np.where(srch_tr, np.where(disagree_tr, float(args.disagree_boost), 1.0), 0.0).astype(np.float32)
    lesson_tr = np.zeros(n_train, dtype=bool)
    if args.lesson_mode == "gate":  # exp 189: the lessons, counted on the host the same way the loss picks them
        if args.lesson_lead <= 0:
            raise SystemExit("--lesson-mode gate needs --lesson-lead > 0")
        opt_off = train_batch.opt_off
        m_lead = np.float32(args.lesson_lead)
        for r in np.nonzero(srch_tr)[0]:
            s, e = int(opt_off[r]), int(opt_off[r + 1])
            tried = ta["candn"][s:e] > 0
            if not tried.any():
                continue
            q = ta["candq"][s:e].astype(np.float32)
            fav = int(np.argmax(ta["logpi"][s:e]))
            if tried[fav] and np.float32(q[tried].max() - q[fav]) >= m_lead:
                lesson_tr[r] = True
        row_w_tr = lesson_tr.astype(np.float32)   # w_s_norm = lessons in the minibatch
        raw_tr = ~lesson_tr                        # cnt_raw = rows held to the stored model
    v_w_tr = np.where(srch_tr, float(args.srch_v_w), 1.0).astype(np.float32)

    # exp 183 speed-up (2026-12-15): the dataset moves to the device once; the host keeps only what plans chunks
    t_up = time.perf_counter()
    tok_host = False
    if args.data == "device":
        need = dataset_bytes(train_batch) + (dataset_bytes(val_batch) if val_batch is not None else 0)
        if args.tok_host == "on":
            tok_host = True
        elif args.tok_host == "auto" and dev.startswith("cuda"):
            free, total = torch.cuda.mem_get_info()
            tok_host = need > args.gpu_frac * total
        print(json.dumps({"event": "data_placement", "gb": round(need / 2**30, 2), "tok_host": tok_host}), flush=True)
        train_data = GpuData(train_batch, dev, tok_host=tok_host)
        val_data = GpuData(val_batch, dev, tok_host=tok_host) if val_batch is not None else None
        for b in (train_batch, val_batch):  # drop the host copies of the big arrays (unified memory on the Mac)
            if b is not None:
                for k in ("tok_f", "tok_i", "opt_i", "opt_f", "logpi", "candq", "candn", "tgt"):
                    b.a.pop(k, None)
    else:
        train_data, val_data = train_batch, val_batch
    sync_device(dev)
    upload_s = time.perf_counter() - t_up
    load_lock.__exit__(None, None, None)
    ntok_tr = ta["ntok"].astype(np.int64)
    compile_on = args.compile == "on" or (args.compile == "auto" and dev.startswith("cuda"))
    fixed = args.fixed_shapes == "on" or (args.fixed_shapes == "auto" and compile_on)
    fwd = model
    if compile_on:
        fwd = torch.compile(model, mode="reduce-overhead" if dev.startswith("cuda") else "default", dynamic=False)

    steps_per_epoch = max(1, (n_train + args.minibatch - 1) // args.minibatch)
    total_steps = steps_per_epoch * args.epochs
    warmup_steps = max(1, int(round(total_steps * args.warmup_frac))) if total_steps > 1 else 0

    # fp16 on the T4 (no fast bf16): a grad scaler with the fused AdamW, which reads the scaler's found-inf flag on
    # the GPU, so skipping an overflowed step needs no host sync (torch GradScaler + _step_supports_amp_scaling).
    fused = dev.startswith("cuda")
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.wd, fused=fused or None)
    scaler = torch.amp.GradScaler("cuda") if (args.amp == "fp16" and dev.startswith("cuda")) else None
    if args.amp == "fp16" and scaler is None:
        print(json.dumps({"event": "warn", "msg": "fp16 without CUDA: no grad scaler"}), flush=True)

    def lr_at(step: int) -> float:
        if warmup_steps > 0 and step < warmup_steps:
            return args.lr * (step + 1) / warmup_steps
        prog = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        prog = min(max(prog, 0.0), 1.0)
        return args.min_lr + 0.5 * (args.lr - args.min_lr) * (1.0 + math.cos(math.pi * prog))

    meta = {
        "args": vars(args),
        "device": dev,
        "train_shards": len(train_shards),
        "val_shards": len(val_shards),
        "train_games": train_games,
        "val_games": val_games,
        "train_rows": int(n_train),
        "train_searched": int(srch_tr.sum()),
        "train_lessons": int(lesson_tr.sum()),
        "val_rows": int(val_batch.n) if val_batch is not None else 0,
        "steps_per_epoch": steps_per_epoch,
        "total_steps": total_steps,
        "load_s": round(load_s, 2),
        "upload_s": round(upload_s, 2),
        "data": args.data, "compile": compile_on, "fixed_shapes": fixed, "amp": args.amp, "tok_host": tok_host,
        "grad_scaler": scaler is not None, "fused_adamw": fused,
        "params": sum(p.numel() for p in model.parameters()),
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps({"event": "start", **meta}), flush=True)

    log_f = open(out_dir / "log.jsonl", "a")

    if args.amp != "none":  # mixed precision must pick the same moves as float32 before we trust it
        ac = amp_check(model, val_data if val_data is not None else train_data, dev, args)
        log_f.write(json.dumps({"amp_check": ac}) + "\n")
        log_f.flush()
        print(json.dumps({"amp_check": ac}), flush=True)
        if ac["top_agree"] < args.amp_min_agree:
            raise SystemExit(f"--amp {args.amp}: top-move agreement {ac['top_agree']} < {args.amp_min_agree}; "
                             "rerun with --amp none")

    # Epoch 0 baseline (before any gradient step)
    v0 = evaluate_batch(model, val_data if val_data is not None else train_data, dev, args,
                        check_tgt_parity=args.check_parity, amp="none")
    rec0 = {"epoch": 0, "step": 0, "lr": 0.0, "wall_s": 0.0, "val": v0}
    if args.smoke_check and not args.fresh:  # the unchanged model must read as "nothing changed" (189 section 2b/9)
        bad = {k: v0[k] for k in ("follow_1_4", "follow_4_8", "follow_8") if v0[k] > 0.01}
        if v0["keep_rest"] < 0.995:
            bad["keep_rest"] = v0["keep_rest"]
        if v0["v_mse_a4"] > 1e-4:
            bad["v_mse_a4"] = v0["v_mse_a4"]
        rec0["smoke"] = "fail" if bad else "pass"
        if bad:
            log_f.write(json.dumps(rec0) + "\n")
            raise SystemExit(f"arithmetic smoke failed before training: {bad}")
    log_f.write(json.dumps(rec0) + "\n")
    log_f.flush()
    print(json.dumps(rec0), flush=True)

    step = 0
    t0 = time.perf_counter()
    for ep in range(1, args.epochs + 1):
        model.train()
        model.clear_cache()
        ep_t0 = time.perf_counter()
        perm = np.random.permutation(n_train)
        ep_stats = torch.zeros(len(STAT_NAMES), device=dev)
        csz = -(-args.minibatch // max(1, args.len_chunks))  # fixed shapes: rows per chunk

        util = []  # CUDA: GPU busy share sampled every 20 steps (needs pynvml; empty without it)
        for s0 in range(0, n_train, args.minibatch):
            if dev.startswith("cuda") and step % 20 == 0:
                try:
                    util.append(torch.cuda.utilization())
                except Exception:
                    pass
            rows = perm[s0:s0 + args.minibatch]
            if len(rows) < 32:
                continue
            cur_lr = lr_at(step)
            for pg in opt.param_groups:
                pg["lr"] = cur_lr

            # Sort by token count so length chunks minimize attention padding waste
            rows = rows[np.argsort(ntok_tr[rows], kind="stable")]
            n_mb = len(rows)
            w_s_norm = float(row_w_tr[rows].sum())
            cnt_raw = int(raw_tr[rows].sum())
            v_w_norm = float(v_w_tr[rows].sum())

            opt.zero_grad(set_to_none=True)
            cards = model.cards()
            loss_mb = torch.zeros((), device=dev)
            st_mb = torch.zeros(len(STAT_NAMES), device=dev)
            if fixed:  # the same chunk rows every time; a short last minibatch is padded with zero-weight rows
                k = max(1, args.len_chunks)
                padded = np.concatenate([rows, np.repeat(rows[:1], k * csz - n_mb)]) if n_mb < k * csz else rows
                parts = [(padded[i * csz:(i + 1) * csz], max(0, min(csz, n_mb - i * csz))) for i in range(k)]
                parts = [(p, r) for p, r in parts if r > 0]
            else:
                parts = [(p, None) for p in np.array_split(rows, max(1, min(args.len_chunks, n_mb))) if len(p)]
            for part, real in parts:
                if fixed:
                    nt = ntok_tr[part[:real]]
                    no = train_batch.a["nopt"][part[:real]]
                    ob, tg = get_chunk(train_data, part, real=real, T=-(-max(int(nt.max()), 1) // 32) * 32,
                                       O=-(-max(int(no.max()), 1) // 16) * 16)
                else:
                    ob, tg = get_chunk(train_data, part)
                try:
                    l_p, st_p = build_targets_and_loss(
                        fwd, cards, ob, tg, dev, args,
                        n_rows=n_mb, w_s_norm=w_s_norm, cnt_raw=cnt_raw, v_w_norm=v_w_norm,
                    )
                except Exception as ex:  # a compiled forward that fails: say so and train eager
                    if fwd is model:
                        raise
                    print(json.dumps({"event": "compile_fallback", "error": repr(ex)[:400]}), flush=True)
                    fwd = model
                    l_p, st_p = build_targets_and_loss(
                        fwd, cards, ob, tg, dev, args,
                        n_rows=n_mb, w_s_norm=w_s_norm, cnt_raw=cnt_raw, v_w_norm=v_w_norm,
                    )
                loss_mb = loss_mb + l_p
                st_mb = st_mb + st_p
            if scaler is not None:
                scaler.scale(loss_mb).backward()
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
                scaler.step(opt)
                scaler.update()
            else:
                loss_mb.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
                opt.step()
            ep_stats += st_mb.detach()
            step += 1

        sync_device(dev)
        ep_s = time.perf_counter() - ep_t0
        tr_sum = summarize_stats(ep_stats.cpu().double().numpy())  # the pass's one read of the training sums
        val_sum = evaluate_batch(model, val_data, dev, args, amp="none") if val_data is not None else None
        row = {
            "epoch": ep,
            "step": step,
            "lr": round(lr_at(max(0, step - 1)), 7),
            "ep_s": round(ep_s, 2),
            "rows_per_s": round(n_train / max(ep_s, 1e-6), 1),
            "wall_s": round(time.perf_counter() - t0, 1),
            "train": tr_sum,
            "val": val_sum,
        }
        if scaler is not None:
            row["grad_scale"] = float(scaler.get_scale())   # once per pass
        if dev.startswith("cuda"):
            row["gpu_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
            if util:
                row["gpu_busy_pct"] = round(sum(util) / len(util), 1)
        log_f.write(json.dumps(row) + "\n")
        log_f.flush()
        print(json.dumps(row), flush=True)

        if args.save_every > 0 and (ep % args.save_every == 0):
            ckpt_pt = out_dir / f"ep{ep:03d}.pt"
            save_model(model, ckpt_pt, extra={"epoch": ep, "step": step, "args": vars(args), "val": val_sum})
            export_orgw(out_dir / f"ep{ep:03d}.orgw", model)

    save_model(model, out_dir / "final.pt", extra={"epoch": args.epochs, "step": step, "args": vars(args)})
    export_orgw(out_dir / "final.orgw", model)
    log_f.close()
    print(json.dumps({"event": "done", "out": str(out_dir), "wall_s": round(time.perf_counter() - t0, 1)}), flush=True)


if __name__ == "__main__":
    main()
