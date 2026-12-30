"""Validate 185's wave-1 sources (five Kaggle sessions plus the Mac's shard set k5) and pin one whole-game split
for 189 and 190. Each shard record carries its path from the repo root, so trainers read the split from here
(train_distill.py --manifest, train_advantage.py --manifest) instead of re-deriving it from a directory listing."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np

BASE = Path("organic/runs/185-search-lessons")
FIELDS = set("meta tok_f tok_i opt_i opt_f tgt logpi candq candn glo_f glo_i game seat ntok nopt act logp value rec rootq z".split())
MODEL = "organic/runs/098-judge-credit/kaggle/J/final"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inspect_shard(path, tau, target_tau):
    with np.load(path, allow_pickle=False) as z:
        require(set(z.files) == FIELDS, f"unexpected schema: {set(z.files) ^ FIELDS}")
        meta = json.loads(str(z["meta"]))
        require(meta["target_tau"] == target_tau, "stored temperature mismatch")
        games = set(map(int, np.unique(z["game"])))
        require(len(games) == meta["games"], "incomplete game coverage")
        count, act, rec = z["nopt"].astype(np.int64), z["act"], z["rec"]
        require(len(count) and np.isin(rec, [1, 2]).all() and (count >= 2).all(), "invalid rows")
        require(((0 <= act) & (act < count)).all(), "illegal action index")
        start = np.cumsum(count) - count
        lp, q, n, tgt = (z[k].astype(np.float64) for k in ("logpi", "candq", "candn", "tgt"))
        require(all(len(a) == count.sum() for a in (lp, q, n, tgt)), "option offsets")
        require(np.allclose(np.add.reduceat(np.exp(lp), start), 1, atol=1e-3), "prior mass")
        searched, tried = rec == 1, n > 0
        require(np.array_equal(np.logical_or.reduceat(tried, start), searched), "coverage")
        require(((q[tried] >= 0) & (q[tried] <= 1) & (n[tried] <= 144)).all(), "invalid scores")
        chosen = (start + act)[searched]
        require(tried[chosen].all() and np.allclose(q[chosen], z["rootq"][searched], atol=1e-6), "played Q")
        score = np.where(tried, lp + q / tau, -np.inf)
        require((score[chosen] >= np.maximum.reduceat(score, start)[searched] - 2e-5).all(), "choice temperature")
        # Check the softer saved target separately. Unsearched rows have no candidate distribution.
        score = np.where(tried, lp + q / target_tau, -np.inf)
        peak = np.where(searched, np.maximum.reduceat(score, start), 0)
        weights = np.exp(score - np.repeat(peak, count))
        mass = np.repeat(np.add.reduceat(weights, start), count)
        require(np.allclose(tgt[tried], weights[tried] / mass[tried], atol=1e-4), "stored target")
        return games, len(rec), int(searched.sum())


KAGGLE = range(5)
MAC = (5,)   # 185-w1-mac5: the Mac's shard set, same settings and seed rule (seed 21850 + 97*5), lib 173b dylib


def source_root(base, k):
    if k in MAC:
        return base / f"w1/k{k}"
    modal = base / f"modal/k{k}/k{k}"   # 16 Dec: a Kaggle shard set moved to Modal (organic/cloud/modal_cpu.py)
    if (modal / "config.json").exists():
        return modal
    return base / f"kaggle/mtg-rl-185-w1-k{k}/out/organic/runs/185-search-lessons/w1/k{k}"


def source_roots(base, k):
    """(directory, expected seed) for every part of shard set k. Normally one. 16 Dec: k3 and k4 ran on Modal, which
    preempted them; each restart wrote modal/kK/kK-rN with seed + 100000*N, and the missing games were played on
    Kaggle as kK-top with seed + 300000 (queue jobs 185-w1-modal-collect, 185-w1-kK-top)."""
    seed = 21850 + 97*k
    root = source_root(base, k)
    parts = [(root, seed)]
    if root.parent == base / f"modal/k{k}":
        n = 1
        while (root.parent / f"k{k}-r{n}" / "config.json").exists():
            parts.append((root.parent / f"k{k}-r{n}", seed + 100000*n))
            n += 1
        top = base / f"kaggle/mtg-rl-185-w1-k{k}top/out/organic/runs/185-search-lessons/w1/k{k}-top"
        require((top / "config.json").exists(), f"k{k}: Modal parts without the Kaggle top-up {top}")
        parts.append((top, seed + 300000))
    return parts


def manifest(base, mac=MAC, kaggle=KAGGLE):
    records, hashes, ignored = [], set(), []
    for k in (*kaggle, *mac):
      for part, (root, seed) in enumerate(source_roots(base, k)):
        cfg = json.loads((root / "config.json").read_text())
        args = cfg["args"]
        expected = dict(seed=seed, split="train", go=MODEL+".orgw", ckpt=MODEL+".pt",
                        tau=0.0067, target_tau=0.05, playout=144, cap=16, turns=2, depth=40,
                        playout_frac=0.25, stop_z=2, stop_eq=0.005, stop_step=8, belief=28366)
        for key, value in expected.items():
            require(args[key] == value, f"k{k}: unexpected {key}={args[key]}")
        seen = set()
        found = sorted(root.glob("shard_*.npz"))
        # Interrupted writers (Modal preemption) leave shard_NNNNN.npz.tmp.npz partials; they never count, never deleted.
        shards = [p for p in found if re.fullmatch(r"shard_\d{5}\.npz", p.name)]
        ignored.extend(str(p) for p in found if p not in shards)
        require(shards, f"missing shards in {root}")
        for i, path in enumerate(shards):
            require(path.name == f"shard_{i:05d}.npz", f"missing or partial shard before {path}")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            require(digest not in hashes, f"duplicate shard {path}")
            hashes.add(digest)
            try:
                games, rows, searched = inspect_shard(path, args["tau"], args["target_tau"])
            except Exception as exc:
                raise ValueError(f"{path}: {exc}") from exc
            require(seen.isdisjoint(games), f"game split across shards in {root}")
            seen.update(games)
            records.append(dict(source=k, name=path.name if part == 0 else f"{root.name}/{path.name}", path=str(path),
                                sha256=digest, games=len(games), rows=rows, searched=searched, lib=cfg.get("lib", "")))
        print(f"k{k} {root.name}: {len(shards)} shards, {len(seen)} games", flush=True)
    # Same canonical source/name ordering, seed and rounding as train_distill.py.
    val = set(np.random.default_rng(1).permutation(len(records))[:max(1, round(.06 * len(records)))])
    for i, row in enumerate(records):
        row["split"] = "val" if i in val else "train"
    for split in ("train", "val"):
        require(any(r["searched"] and r["split"] == split for r in records), f"empty {split}")
    if ignored:
        print(f"ignored {len(ignored)} partial file(s): {ignored}", flush=True)
    return dict(passed=1, model=MODEL, tau=0.0067, seed=1, ignored_partials=ignored, shards=records,
                **{key: sum(r[key] for r in records) for key in ("games", "rows", "searched")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--no-mac", action="store_true", help="Kaggle sources only (k0-k4)")
    parser.add_argument("--pilot", type=int, nargs="+", metavar="K",
                        help="pilot manifest over these sources only (e.g. 5 = the Mac's k5); never the 189/190 split")
    parser.add_argument("--out", type=Path, help="default <base>/wave1.json (<base>/pilot.json with --pilot)")
    opts = parser.parse_args()
    base = opts.base
    if opts.pilot:
        result = manifest(base, kaggle=[k for k in opts.pilot if k not in MAC], mac=[k for k in opts.pilot if k in MAC])
        result["pilot"] = 1   # code / fp16 / GPU-speed shakeout; its readings never count as 189 or 190 results
    else:
        result = manifest(base, mac=() if opts.no_mac else MAC)
    out = opts.out or base / ("pilot.json" if opts.pilot else "wave1.json")
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2) + "\n")
    tmp.replace(out)
    print({k: v for k, v in result.items() if k != "shards"})
