"""Exp 213: data for a better value output (experiments/2026-12-18_213_value-from-1m-games.md).

  games   a7 raw self-play, both seats in Go (sampled moves, the training distribution): keeps each real decision
          with probability --keep (default 0.025, ~4 of a game's ~170) with its full observation, a7's value there and
          the game's result for that seat (z: +1 win, -1 loss, 0 draw or truncation). Every game's result is kept.
          Writes OUT/<tag>/s<seed>_c<k>.npz chunks of --chunk-games finished games (atomic rename); stops at
          --games or --hours. PROGRESS lines on stdout.
  forks   the offline ranking gate's data (plan item 6): a7 raw self-play driven from Python (the same network,
          rebuilt from its .orgw; parity with Go checked at start). In each game one decision with 2+ options is
          picked at random; there a7's sampled move (A) and a different move drawn from a7's remaining odds (B) are
          each replayed from the deal (exact replay, checked on the fork position) and finished --finishes times by
          a7. Kept per fork: the position one decision after A and after B (the observation the value output would
          read; the game's end if it ended), who decides there, and each branch's mean result for the forking seat.
          A value output ranks a fork right when it puts the branch that scored more above the other.
  summary print the totals of a games or forks directory.

Only ever started by the queue or a Kaggle command session (organic/run_213.sh).
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL, OPP_SELF, Env, build_info  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.orgw"
ROW_KEYS = ("glo_f", "glo_i", "ntok", "nopt", "seat")


def split_decks(split):
    import deck_lists
    deck_lists.check_pool(POOL_TSV)
    rows = [ln.split("\t") for ln in POOL_TSV.read_text().splitlines()[1:]]
    return [POOL_TSV.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def rows_of(obs, idx):
    """Ragged rows (tokens and options flattened, Batch layout) of observation rows idx, compact dtypes."""
    ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
    T, O = max(1, int(ntok.max())), max(1, int(nopt.max()))
    tm = np.arange(T)[None] < ntok[:, None]
    om = np.arange(O)[None] < nopt[:, None]
    return {"tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16), "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
            "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16), "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
            "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
            "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16), "seat": obs["seat"][idx].astype(np.int8)}


def cat(chunks):
    return {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]} if chunks else {}


def ragged_select(a, keep):
    """Rows where keep is true of a ragged dict (Batch layout)."""
    rows = np.nonzero(keep)[0]
    toff = np.concatenate([[0], np.cumsum(a["ntok"].astype(np.int64))])
    ooff = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])

    def ranges(off, lens):
        lens = lens.astype(np.int64)
        if lens.sum() == 0:
            return np.zeros(0, np.int64)
        return np.repeat(off[rows] - np.concatenate([[0], np.cumsum(lens)[:-1]]), lens) + np.arange(lens.sum())
    ti, oi = ranges(toff, a["ntok"][rows]), ranges(ooff, a["nopt"][rows])
    out = {k: v[rows] for k, v in a.items() if k not in ("tok_f", "tok_i", "opt_i", "opt_f")}
    out.update(tok_f=a["tok_f"][ti], tok_i=a["tok_i"][ti], opt_i=a["opt_i"][oi], opt_f=a["opt_f"][oi])
    return out


def save_npz(path: Path, **arrays):
    tmp = path.with_name(path.stem + ".tmp.npz")
    np.savez_compressed(tmp, **arrays)
    tmp.rename(path)


# ---------------------------------------------------------------- games

def mode_games(a):
    out = Path(a.out) / a.tag
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.deck_split)
    net = str(a.net)
    env = Env(decks, batch=a.slots, seed=a.seed, opp=OPP_SELF, max_decisions=4000, mulligans=2,
              extra={"search": True, "record": True, "go_net": [net, net], "go_threads": a.go_threads})
    env.bind_search()
    env.bind_record()
    env.bind_record_act()
    rng = np.random.default_rng(a.seed)
    done_chunks = sorted(out.glob(f"s{a.seed}_c*.npz"))
    if done_chunks:  # a restarted session: the env's games restart too, so start a fresh seed range instead
        raise SystemExit(f"{out} already holds chunks for seed {a.seed}: use another --seed")
    meta = {"mode": "games", "net": net, "split": a.deck_split, "seed": a.seed, "keep": a.keep, "slots": a.slots,
            "build": build_info(decks), "args": vars(a)}
    (out / f"s{a.seed}_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    t0, c0 = time.time(), cpu()
    pend, results = [], {}  # kept rows of unfinished games; finished games' (winner, code, turns, decisions)
    dec_count = {}  # decisions so far per game (all record rows, kept or not)
    games = rows_total = kept_total = chunk = 0
    res_rows = []
    obs = env.search_reset()

    def harvest(obs):
        nonlocal rows_total, kept_total
        rb = env.rbuf
        idx = np.nonzero(rb["record"] > 0)[0]
        if len(idx):
            gids = obs["game"][idx]
            rows_total += len(idx)
            pos = np.empty(len(idx), np.int32)
            for j, g in enumerate(gids.tolist()):
                pos[j] = dec_count.get(g, 0)
                dec_count[g] = pos[j] + 1
            k = rng.random(len(idx)) < a.keep
            if k.any():
                ki = idx[k]
                ch = rows_of(obs, ki)
                ch.update(game=gids[k].astype(np.int64), dec=pos[k], act=rb["act"][ki].astype(np.int16),
                          logp=rb["logp"][ki].copy(), val=rb["val"][ki].copy())
                pend.append(ch)
                kept_total += len(ki)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            g = int(obs["end_game"][i])
            results[g] = (int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_turns"][i]),
                          dec_count.pop(g, 0))

    def flush(final=False):
        nonlocal pend, chunk, results
        if not results:
            return
        a_ = cat(pend)
        fin = np.fromiter(results.keys(), np.int64, len(results))
        if a_:
            m = np.isin(a_["game"], fin)
            done, rest = ragged_select(a_, m), ragged_select(a_, ~m)
            pend = [rest] if len(rest["game"]) else []
            w = np.array([results[int(g)][0] for g in done["game"]])
            code = np.array([results[int(g)][1] for g in done["game"]])
            ndec = np.array([results[int(g)][3] for g in done["game"]], np.int32)
            z = np.where(code == END_NATURAL, np.where(w == done["seat"], 1.0, -1.0), 0.0).astype(np.float32)
            done.update(z=z, ndec=ndec)
        else:
            done = {}
        res = np.array([(g, *v) for g, v in sorted(results.items())], np.int64).reshape(-1, 5)
        save_npz(out / f"s{a.seed}_c{chunk:04d}.npz", results=res, **done)
        chunk += 1
        results = {}

    last_p = time.time()
    while True:
        harvest(obs)
        if len(results) >= a.chunk_games:
            games += len(results)
            res_rows.append(len(results))
            flush()
        el = time.time() - t0
        if games >= a.games or el >= a.hours * 3600:
            break
        if time.time() - last_p >= a.progress_s:
            last_p = time.time()
            n = games + len(results)
            print(f"PROGRESS games={n}/{a.games} rows={rows_total} kept={kept_total} games_s={n / el:.1f} "
                  f"cores={(cpu() - c0) / el:.2f} wall_h={el / 3600:.2f}", flush=True)
        obs = env.search_step()
    games += len(results)
    flush(final=True)  # rows of games still running are dropped (their result is unknown)
    el = time.time() - t0
    st = env.stats()
    env.close()
    summ = {"games": games, "rows_seen": rows_total, "rows_kept_written": None, "chunks": chunk,
            "wall_h": round(el / 3600, 3), "games_per_s": round(games / el, 2), "cores_used": round((cpu() - c0) / el, 2),
            "natural": st.get("Natural"), "draws": st.get("Draws"), "truncated": st.get("Truncated")}
    summ["rows_kept_written"] = int(sum(len(np.load(f)["z"]) if "z" in np.load(f).files else 0
                                        for f in out.glob(f"s{a.seed}_c*.npz")))
    (out / f"s{a.seed}_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ), flush=True)


# ---------------------------------------------------------------- forks

def make_deals(n, n_decks, seed):
    r = np.random.default_rng(seed)
    a, b = r.integers(0, n_decks, n), r.integers(0, n_decks, n)
    s = r.integers(1, 2**31 - 1, n)
    return [(int(a[i]), int(b[i]), int(s[i]), int(i % 2)) for i in range(n)]


class Player:
    """a7 from its .orgw in PyTorch: samples every active row's move (search-free play, as the Go raw player)."""

    def __init__(self, path, threads):
        import torch
        from value_213 import OrgwNet
        torch.set_num_threads(max(1, threads))
        self.torch = torch
        self.net = OrgwNet.load(path).eval()

    def probs(self, obs, idx, sub=64):
        """Move odds [len(idx), O] and values for rows idx: sub-batches of rows with similar token counts, so padding
        (to each sub-batch's longest list) stays small on the CPU."""
        from model import to_tensors
        O = max(1, int(obs["nopt"][idx].max()))
        p = np.zeros((len(idx), O))
        v = np.zeros(len(idx), np.float32)
        order = np.argsort(obs["ntok"][idx], kind="stable")
        with self.torch.inference_mode():
            for s in range(0, len(order), sub):
                j = order[s:s + sub]
                lg, vv = self.net(to_tensors(obs, idx[j], "cpu", omax=O))
                p[j] = self.torch.softmax(lg, -1).numpy()
                v[j] = vv.numpy()
        return p, v


def sample(rng, p):
    c = np.cumsum(p, 1)
    u = rng.random(len(p)) * c[:, -1]
    return np.minimum((c < u[:, None]).sum(1), p.shape[1] - 1)


def obs_key(obs, i):
    n = int(obs["ntok"][i])
    return hash((obs["tok_f"][i, :n].tobytes(), obs["tok_i"][i, :n].tobytes(), obs["glo_f"][i].tobytes(),
                 obs["glo_i"][i].tobytes(), int(obs["nopt"][i])))


def run_games(env, player, rng, script=None, on_row=None, on_end=None, played=None):
    """Play every deal of env to its end (a step with no active row and no game end means all deals are done).
    script[deal] = forced option indices for that deal's first decisions; on_row(deal, k, obs, i, p) sees each
    decision (k = its index in the deal) before the move; on_end(deal, obs, i) each game's end; played[deal] (a dict of
    lists) gets every move made, in order."""
    count = {}
    obs = env.reset()
    while True:
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        for i in ends:
            if on_end is not None:
                on_end(int(obs["end_deal"][i]), obs, i)
        idx = np.nonzero(obs["active"])[0]
        if len(idx) == 0:
            if len(ends) == 0:
                break
            obs = env.step(np.zeros(env.B, np.int32))
            continue
        p, _ = player.probs(obs, idx)
        act = sample(rng, p)
        acts = np.zeros(env.B, np.int32)
        for j, i in enumerate(idx):
            d = int(obs["deal"][i])
            k = count.get(d, 0)
            count[d] = k + 1
            if on_row is not None:
                on_row(d, k, obs, i, p[j, :int(obs["nopt"][i])])
            s = script.get(d) if script is not None else None
            if s is not None and k < len(s):
                act[j] = s[k]
            if played is not None:
                played.setdefault(d, []).append(int(act[j]))
            acts[i] = act[j]
        obs = env.step(acts)


def mode_forks(a):
    out = Path(a.out) / a.tag
    out.mkdir(parents=True, exist_ok=True)
    decks = split_decks(a.deck_split)
    player = Player(a.net, a.threads)
    t0, c0 = time.time(), cpu()
    meta = {"mode": "forks", "net": str(a.net), "split": a.deck_split, "seed": a.seed, "finishes": a.finishes,
            "build": build_info(decks), "args": vars(a)}
    (out / f"s{a.seed}_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    rng = np.random.default_rng(a.seed + 7)
    chunk = 0
    n_done = 0
    while n_done < a.forks and time.time() - t0 < a.hours * 3600:
        n = min(a.chunk_forks, a.forks - n_done)
        deals = make_deals(n, len(decks), a.seed * 1000003 + chunk)
        # phase 1: play each deal, record its moves, reservoir-pick one decision with 2+ options
        pick = {}  # deal -> (k, seat, key, p)
        seen = {d: 0 for d in range(n)}

        def row1(d, k, obs, i, p):
            if len(p) >= 2 and p.max() < 1.0 - 1e-6:
                seen[d] += 1
                if rng.random() < 1.0 / seen[d]:
                    pick[d] = (k, int(obs["seat"][i]), obs_key(obs, i), p.copy())

        played = {}
        env = Env(decks, batch=min(a.slots, n), seed=a.seed, opp=OPP_SELF, deals=deals, max_decisions=4000,
                  mulligans=2)
        run_games(env, player, rng, on_row=row1, played=played)
        env.close()
        # choose B for every picked fork
        forks = []
        for d, (k, seat, key, p) in sorted(pick.items()):
            A = played[d][k]
            q = p.copy()
            q[A] = 0.0
            if q.sum() <= 0:
                continue
            B = int(rng.choice(len(q), p=q / q.sum()))
            forks.append((d, k, seat, key, A, B, float(p[A]), float(p[B])))
        # phase 2: replay each fork's prefix, play A or B, finish `finishes` times; first post-fork observation kept
        deals2, script, info = [], {}, []
        for fi, (d, k, seat, key, A, B, pA, pB) in enumerate(forks):
            for br, mv in ((0, A), (1, B)):
                for r in range(a.finishes):
                    script[len(deals2)] = played[d][:k] + [mv]
                    info.append((fi, br, r, k))
                    deals2.append(deals[d])
        after = {}   # (fork, branch) -> (ragged row dict, seat, ended flag) from replay r == 0
        check = {}   # (fork, branch) -> replay reached the same fork position
        res = np.full((len(forks), 2, a.finishes), np.nan)

        def row2(dd, kk, obs, i, p):
            fi, br, r, k = info[dd]
            if kk == k:
                check[(fi, br, r)] = obs_key(obs, i) == forks[fi][3]
            elif kk == k + 1 and r == 0:
                after[(fi, br)] = (rows_of(obs, np.array([i])), 0)

        def end2(dd, obs, i):
            fi, br, r, k = info[dd]
            s = forks[fi][2]
            w, c = int(obs["end_winner"][i]), int(obs["end_code"][i])
            res[fi, br, r] = (1.0 if w == s else 0.0) if c == END_NATURAL else 0.5
            if r == 0 and (fi, br) not in after:  # the game ended before anyone decided again
                after[(fi, br)] = (None, (1 if w == s else -1) if c == END_NATURAL else 0)

        env = Env(decks, batch=min(a.slots, len(deals2)), seed=a.seed, opp=OPP_SELF, deals=deals2,
                  max_decisions=4000, mulligans=2)
        run_games(env, player, rng, script=script, on_row=row2, on_end=end2)
        env.close()
        bad = sum(1 for v in check.values() if not v)
        if bad:
            print(f"[213] WARNING {bad} of {len(check)} replays did not reach the recorded fork position", flush=True)
        # assemble: rows for branches with a post-fork decision; terminal ones carry their result
        keep_rows, meta_rows = [], []
        for fi, f in enumerate(forks):
            d, k, seat, key, A, B, pA, pB = f
            ok = all(check.get((fi, br, r), False) for br in (0, 1) for r in range(a.finishes))
            for br in (0, 1):
                row, term = after.get((fi, br), (None, 0))
                has = row is not None
                if has:
                    keep_rows.append(row)
                meta_rows.append((fi + n_done, br, int(has), int(row["seat"][0] == seat) if has else 1, term,
                                  float(np.nanmean(res[fi, br])), int(ok), k, seat, A if br == 0 else B,
                                  pA if br == 0 else pB, d))
        rows = cat(keep_rows)
        m = np.array([r[:10] for r in meta_rows], np.float64)
        save_npz(out / f"s{a.seed}_c{chunk:04d}.npz",
                 fork=m[:, 0].astype(np.int64), branch=m[:, 1].astype(np.int8), has_row=m[:, 2].astype(np.int8),
                 same_seat=m[:, 3].astype(np.int8), terminal=m[:, 4].astype(np.float32),
                 score=m[:, 5].astype(np.float32), replay_ok=m[:, 6].astype(np.int8), k=m[:, 7].astype(np.int32),
                 fork_seat=m[:, 8].astype(np.int8), move=m[:, 9].astype(np.int16),
                 p_move=np.array([r[10] for r in meta_rows], np.float32), **rows)
        n_done += len(forks)
        chunk += 1
        el = time.time() - t0
        sc = res.mean(2)
        dec = float(np.mean(np.abs(sc[:, 0] - sc[:, 1]) > 1e-9)) if len(forks) else 0.0
        print(f"PROGRESS forks={n_done}/{a.forks} decisive={dec:.3f} replay_bad={bad} forks_s={n_done / el:.2f} "
              f"cores={(cpu() - c0) / el:.2f} wall_h={el / 3600:.2f}", flush=True)
    summ = {"forks": n_done, "chunks": chunk, "wall_h": round((time.time() - t0) / 3600, 3),
            "cores_used": round((cpu() - c0) / max(time.time() - t0, 1e-9), 2)}
    (out / f"s{a.seed}_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ), flush=True)


# ---------------------------------------------------------------- summary

def mode_summary(a):
    d = Path(a.out) / a.tag
    files = sorted(f for f in d.glob("s*_c*.npz") if ".tmp" not in f.name)
    tot = {"files": len(files), "games": 0, "rows": 0, "z_mean": 0.0}
    for f in files:
        z = np.load(f)
        if "results" in z.files:
            tot["games"] += len(z["results"])
        if "z" in z.files:
            tot["rows"] += len(z["z"])
            tot["z_mean"] += float(z["z"].sum())
        if "fork" in z.files:
            tot["forks"] = tot.get("forks", 0) + len(np.unique(z["fork"]))
    tot["z_mean"] = round(tot["z_mean"] / max(tot["rows"], 1), 4)
    print(json.dumps(tot), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["games", "forks", "summary"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="games")
    ap.add_argument("--net", default=str(A7))
    ap.add_argument("--deck-split", default="train", choices=["train", "eval"])
    ap.add_argument("--seed", type=int, default=21300)
    ap.add_argument("--games", type=int, default=200000)
    ap.add_argument("--keep", type=float, default=0.025)
    ap.add_argument("--chunk-games", type=int, default=10000)
    ap.add_argument("--slots", type=int, default=256)
    ap.add_argument("--go-threads", type=int, default=0)
    ap.add_argument("--threads", type=int, default=0, help="forks: torch threads (default CORES)")
    ap.add_argument("--forks", type=int, default=20000)
    ap.add_argument("--chunk-forks", type=int, default=1000)
    ap.add_argument("--finishes", type=int, default=2)
    ap.add_argument("--hours", type=float, default=5.5)
    ap.add_argument("--progress-s", type=float, default=60.0)
    a = ap.parse_args()
    import os
    n = int(float(os.environ.get("CORES", os.cpu_count() or 1)))
    a.go_threads = a.go_threads or n
    a.threads = a.threads or n
    {"games": mode_games, "forks": mode_forks, "summary": mode_summary}[a.mode](a)


if __name__ == "__main__":
    main()
