"""Raw-play (no search) paired matches on the Mac: the local twin of organic/cloud/colab_rr_remote.py.

  nice -n 19 draft-zero/.venv/bin/python organic/rr_local.py --out DIR --pairs 10000 --seed 20982 \
      --model a5=organic/runs/080-a5/L/final.pt --model J=... --match J:a5 [--match ...]

Held-out eval decks (pool.tsv split "eval"), sampled moves, seat-swapped pairs on common deals (same deals for every
match). Each match is written to DIR/results.jsonl as soon as it finishes.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env  # noqa: E402
from model import load as load_model  # noqa: E402
from rollout import head_to_head, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pairs", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=20982)
    ap.add_argument("--model", action="append", required=True, help="name=path")
    ap.add_argument("--match", action="append", required=True, help="A:B (score is A's)")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--batch", type=int, default=256)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = [ln.split("\t") for ln in (ROOT / "draft-zero/data/gorge/pool.tsv").read_text().splitlines()[1:]]
    decks = [ROOT / "draft-zero/data/gorge/decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"]
    probe = Env(decks[:8], batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    models = {}
    for kv in a.model:
        n, p = kv.split("=", 1)
        m = load_model(str(ROOT / p), spec, tables, a.device).eval()
        m.set_cache()
        models[n] = (m, p)
    deals = paired_deals(a.pairs, len(decks), a.seed)
    print(f"{len(decks)} eval decks, {a.pairs} pairs, seed {a.seed}, device {a.device}", flush=True)
    for mt in a.match:
        x, y = mt.split(":")
        t0, c0 = time.time(), time.process_time()
        with torch.no_grad():
            r = head_to_head(models[x][0], models[y][0], decks, deals, a.device, batch=a.batch)
        rec = {"a": x, "b": y, "a_path": models[x][1], "b_path": models[y][1], "pairs": a.pairs, "seed": a.seed,
               "wall_s": round(time.time() - t0, 1), "cpu_s_py": round(time.process_time() - c0, 1),
               **{k: v for k, v in r.items() if k in ("score", "ci95", "sweep", "split", "loss")}}
        with open(out / "results.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"{x:8s} vs {y:8s}: {r['score']:.4f} ± {r['ci95']:.4f} [{r['sweep']}, {r['split']}, {r['loss']}] "
              f"({rec['wall_s']} s)", flush=True)


if __name__ == "__main__":
    main()
