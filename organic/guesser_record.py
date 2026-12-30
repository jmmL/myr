"""Exp 056: record self-play positions for an offline guesser of the opponent's hidden cards.

  python organic/guesser_record.py --model organic/runs/055-wide/final.pt --split train --games 20000 \
      --out organic/runs/056-guesser/train [--every 8] [--batch 256] [--seed 1]

The model plays both seats with its raw sampled policy (no lookahead). One in --every real decisions is saved, chosen
at random. Per saved position:
  - the deciding player's view exactly as the playing model reads it (tokens and summary; options are not needed);
  - the playing model's own summary vector at that position (the input of its value head), for the probe;
  - training-only targets, kept in separate arrays the view never contains: the opponent's deck index, real hand
    and seen cards (Go peek.go; pool card + 1, 0 = empty);
  - game id, seat, turn.
Shards are written as .npz every --shard positions. --split train/eval use the pool.tsv splits; --split rand uses the
decks in --rand-dir (organic/randdecks.py).
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, OPP_SELF  # noqa: E402
from model import load  # noqa: E402
from rollout import act  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def split_decks(split: str, pool_tsv: Path, rand_dir: Path):
    if split == "rand":
        return sorted(rand_dir.glob("*.json"))
    rows = [ln.split("\t") for ln in pool_tsv.read_text().splitlines()[1:]]
    return [pool_tsv.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--split", required=True, choices=["train", "eval", "rand"])
    ap.add_argument("--games", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--every", type=int, default=8, help="save one in this many real decisions (at random)")
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--shard", type=int, default=50000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--pool", default=str(ROOT / "draft-zero/data/gorge/pool.tsv"))
    ap.add_argument("--rand-dir", default=str(ROOT / "organic/runs/056-guesser/randdecks"))
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    rng = np.random.default_rng(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.split, Path(a.pool), Path(a.rand_dir))
    env = Env(decks, batch=a.batch, seed=a.seed, opp=OPP_SELF, mulligans=2)
    env.bind_peek()
    tables = env.cards()
    m = load(a.model, env.spec, tables).eval()
    m.set_cache()
    summ = {}
    m.value.register_forward_pre_hook(lambda mod, inp: summ.__setitem__("x", inp[0].detach()))
    (out / "meta.json").write_text(json.dumps({"model": a.model, "split": a.split, "decks": [str(d) for d in decks],
                                               "every": a.every, "seed": a.seed, "games": a.games,
                                               "pool_colours": env.pool_colours(len(env.spec["names"])).tolist(),
                                               "peek_hand": env.PEEK_HAND, "peek_seen": env.PEEK_SEEN}, indent=0))
    obs = env.reset()
    pb = env.pbuf
    chunks, n_saved, n_shard, games, steps = [], 0, 0, 0, 0
    acts = np.zeros(env.B, np.int32)
    t0 = time.time()

    def flush():
        nonlocal chunks, n_shard
        if not chunks:
            return
        z = {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]}
        np.savez(out / f"shard{n_shard:03d}.npz", **z)
        n_shard += 1
        chunks = []

    pending = 0
    while games < a.games:
        with torch.inference_mode():
            idx, act_, _, _ = act(m, obs, "cpu")
        if len(idx) == 0:
            break
        keep = idx[rng.random(len(idx)) < 1.0 / a.every]
        if len(keep):
            # the summary vector of the kept rows: act() ran the model on idx; take the same rows from its hook
            pos = np.searchsorted(idx, keep)
            x = summ["x"][torch.from_numpy(pos)].float().numpy().astype(np.float16)
            ntok = obs["ntok"][keep]
            T = int(ntok.max())
            tm = np.arange(T)[None] < ntok[:, None]
            chunks.append({
                "tok_f": obs["tok_f"][keep, :T][tm].astype(np.float16),
                "tok_i": obs["tok_i"][keep, :T][tm].astype(np.int16),
                "ntok": ntok.astype(np.int16),
                "glo_f": obs["glo_f"][keep].astype(np.float16), "glo_i": obs["glo_i"][keep].astype(np.int16),
                "summary": x,
                "opp_deck": pb["opp_deck"][keep].copy(), "opp_hand": pb["opp_hand"][keep].astype(np.int16),
                "opp_seen": pb["opp_seen"][keep].astype(np.int16),
                "game": obs["game"][keep].copy(), "seat": obs["seat"][keep].astype(np.int8),
                "turn": np.rint(obs["glo_f"][keep, 0] * 20).astype(np.int16),
            })
            n_saved += len(keep)
            pending += len(keep)
            if pending >= a.shard:
                flush()
                pending = 0
        acts[:] = 0
        acts[idx] = act_
        obs = env.step(acts)
        steps += 1
        games += int((obs["end_game"] >= 0).sum())
    flush()
    el = time.time() - t0
    size = sum(f.stat().st_size for f in out.glob("shard*.npz"))
    st = {"games": games, "positions": n_saved, "positions_per_game": n_saved / max(games, 1), "wall_s": round(el, 1),
          "games_per_h": games / el * 3600, "bytes": size, "bytes_per_position": size / max(n_saved, 1)}
    (out / "done.json").write_text(json.dumps(st, indent=1))
    print(json.dumps(st), flush=True)


if __name__ == "__main__":
    main()
