"""Search data for offline training (exp 085): a4 self-play with play-out search on a share of its moves, written as
shards. Also the speed test of a rented box against this Mac (same command, compare `searched_per_s`).

  # Go answers the model (this Mac's Accelerate, or OpenBLAS on a Linux box built with -tags openblas):
  python organic/searchgen.py --out organic/runs/085-searchgen/mac --go organic/runs/074-a4/A/final.orgw --hours 0.25
  # torch answers the model, rows batched across games (a GPU box: --device cuda):
  python organic/searchgen.py --out organic/runs/085-searchgen/gpu --device cuda --envs 4 --hours 0.25
  # check shards (round trip, keys, targets rebuilt from the stored scores):
  python organic/searchgen.py --check organic/runs/085-searchgen/mac

Every decision of a seat with two or more options becomes a row (both seats are a4: self-play); a share
--playout-frac of them is searched (rec 1), the rest are a4's own sampled moves (rec 2). A row holds only the deciding
player's view as the library encodes it (no opponent hand, library or decklist; peek targets are never bound), plus:
act (move played), logp (its log-probability, raw rows), value (a4's value there), logpi (a4's log-probability of every
option), candq / candn (mean play-out score in [0, 1] and play-out count of each candidate the search tried, -1 / 0
elsewhere), tgt (p·exp(Q/target_tau) over those candidates, -1 elsewhere), rootq (Q of the move played) and z (the
game's result for the row's seat: +1 win, -1 loss, 0 draw or cut off). A trainer can rebuild a target at any
temperature from logpi and candq. Nothing hand-written picks or scores a move.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stoprule  # noqa: E402
from env import Env, OPP_SELF, END_NATURAL, build_info  # noqa: E402
import cores  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
A4 = ROOT / "organic/runs/074-a4/A/final"

# per-token, per-option and per-row arrays of a shard (row r's tokens are tok_*[sum(ntok[:r]) : ...], options alike)
TOK_KEYS = ("tok_f", "tok_i")
OPT_KEYS = ("opt_i", "opt_f", "tgt", "logpi", "candq", "candn")
AFTER_KEY = "after"  # exp 203 (--after-k): per option [F] float16, only in shards made with it
ROW_KEYS = ("glo_f", "glo_i", "game", "seat", "ntok", "nopt", "act", "logp", "value", "rec", "rootq", "z")
# exp 275 (--after-275): per row, 2 after-position slots (empty unless searched): a2_meta [n, 2, 4] (opt: encoded
# candidate or -1, flip: the opponent decides there, ended, result for the row's seat if ended else -1), a2_ntok
# [n, 2], a2_glo_f [n, 2, nf], a2_glo_i [n, 2, ni]; tokens a2_tok_f / a2_tok_i ragged by a2_ntok (row-major, slot)
A2_ROW_KEYS = ("a2_meta", "a2_ntok", "a2_glo_f", "a2_glo_i")
A2_TOK_KEYS = ("a2_tok_f", "a2_tok_i")
FORBIDDEN = ("opp_deck", "opp_hand", "opp_seen")  # training-only peek targets: never in search data


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


class Gen(threading.Thread):
    """One Env on its own thread (Go calls release the GIL; so do torch's kernels). With models, answers the rows
    the library asks for; with Go networks, the library answers itself. Keeps record rows until their game ends."""

    def __init__(self, name, env: Env, offset: int, models=None, device="cpu"):
        super().__init__(daemon=True, name=name)
        self.env, self.offset, self.models, self.device = env, offset, models, device
        self.lock = threading.Lock()
        self.chunks, self.results = [], {}
        self.halt, self.error = False, None
        self.steps = self.model_rows = 0
        self.model_s = 0.0

    def _harvest(self, obs):
        rb = self.env.rbuf
        idx = np.nonzero(rb["record"] > 0)[0]
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        ch = None
        if len(idx):
            ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
            T, O = int(ntok.max()), int(nopt.max())
            tm = np.arange(T)[None] < ntok[:, None]
            om = np.arange(O)[None] < nopt[:, None]
            ch = {"tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16),
                  "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
                  "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16),
                  "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
                  "tgt": rb["target"][idx, :O][om].astype(np.float32),
                  "logpi": rb["logpi"][idx, :O][om].astype(np.float32),
                  "candq": rb["candq"][idx, :O][om].astype(np.float32),
                  "candn": rb["candn"][idx, :O][om].astype(np.int32),
                  "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
                  "game": obs["game"][idx] + self.offset, "seat": obs["seat"][idx].astype(np.int8),
                  "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16),
                  "act": rb["act"][idx].astype(np.int16), "logp": rb["logp"][idx].copy(),
                  "value": rb["val"][idx].copy(), "rec": rb["record"][idx].astype(np.int8),
                  "rootq": rb["rootq"][idx].copy()}
            if AFTER_KEY in rb:
                ch[AFTER_KEY] = rb[AFTER_KEY][idx, :O][om].astype(np.float16)
            if "a275" in rb:  # exp 275: record rows are game-slot rows (< games)
                ch.update(a275_rows(self.env, rb["a275"][idx]))
        with self.lock:
            if ch is not None:
                self.chunks.append(ch)
            for i in ends:
                self.results[int(obs["end_game"][i]) + self.offset] = (
                    int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_turns"][i]))

    def run(self):
        try:
            if self.models is not None:
                from rollout import answer_search  # torch only when torch answers
            env = self.env
            obs = env.search_reset()
            self._harvest(obs)
            while not self.halt:
                if obs["active"].any():
                    if self.models is None:
                        raise RuntimeError("a row asks Python for an answer, but the model runs in Go")
                    t = time.time()
                    self.model_rows += answer_search(env, self.models, obs, self.device)
                    self.model_s += time.time() - t
                obs = env.search_step()
                self.steps += 1
                self._harvest(obs)
        except Exception as ex:  # surfaced by the main thread
            self.error = ex

    def take(self):
        """Rows of finished games (one dict of arrays, z filled in) and those games' results."""
        with self.lock:
            chunks, results = self.chunks, self.results
            self.chunks, self.results = [], {}
        if not chunks:
            return None, results
        rows = np.concatenate([c["game"] for c in chunks])
        keep = np.isin(rows, np.fromiter(results.keys(), np.int64, len(results)))
        done, rest = [], []
        for c in chunks:  # split each chunk by row, carrying its tokens and options along
            k = np.isin(c["game"], np.fromiter(results.keys(), np.int64, len(results)))
            if k.all():
                done.append(c)
            elif not k.any():
                rest.append(c)
            else:
                done.append(select(c, k))
                rest.append(select(c, ~k))
        if rest:
            with self.lock:
                self.chunks[:0] = rest
        if not done or not keep.any():
            return None, results
        a = {k: np.concatenate([c[k] for c in done]) for k in done[0]}
        z = np.zeros(len(a["game"]), np.float32)
        for r, (g, s) in enumerate(zip(a["game"], a["seat"])):
            w, code, _ = results[int(g)]
            z[r] = 0.0 if code != END_NATURAL else (1.0 if w == s else -1.0)
        a["z"] = z
        return a, results


def a275_rows(env, blk):
    """Shard arrays for after275 blocks [n, 2, F] of n record rows."""
    u = env.unpack_a275(blk)
    meta = np.stack([u["opt"].astype(np.float32), u["flip"], u["ended"], u["result"]], -1).astype(np.float32)
    nt = np.where(u["opt"] >= 0, u["ntok"], 0).astype(np.int16)
    T = max(1, int(nt.max()))
    tm = np.arange(T)[None, None] < nt[..., None]
    return {"a2_meta": meta, "a2_ntok": nt, "a2_glo_f": u["glo_f"].astype(np.float32),
            "a2_glo_i": u["glo_i"], "a2_tok_f": u["tok_f"][:, :, :T][tm].astype(np.float16),
            "a2_tok_i": u["tok_i"][:, :, :T][tm]}


def select(c, keep):
    """Rows `keep` of a chunk, with their tokens and options."""
    out = {k: c[k][keep] for k in ROW_KEYS if k in c}
    tk = np.repeat(keep, c["ntok"].astype(np.int64))
    ok = np.repeat(keep, c["nopt"].astype(np.int64))
    out.update({k: c[k][tk] for k in TOK_KEYS})
    out.update({k: c[k][ok] for k in OPT_KEYS + (AFTER_KEY,) if k in c})
    if "a2_ntok" in c:  # exp 275
        out.update({k: c[k][keep] for k in A2_ROW_KEYS})
        a2 = np.repeat(np.repeat(keep, 2), c["a2_ntok"].reshape(-1).astype(np.int64))
        out.update({k: c[k][a2] for k in A2_TOK_KEYS})
    return out


def write_shard(path: Path, a: dict, meta: dict):
    bad = [k for k in a if k in FORBIDDEN]
    if bad:
        raise RuntimeError(f"hidden-information arrays in a shard: {bad}")
    tmp = path.with_name(path.name + ".tmp.npz")
    np.savez_compressed(tmp, meta=np.array(json.dumps(meta)), **a)
    os.replace(tmp, path)


def check(out: Path, tau_check=True) -> dict:
    """Load every shard back and check sizes, keys, hidden information, z, and (searched rows) that tgt is rebuilt
    by p·exp(Q/target_tau) from logpi and candq."""
    shards = sorted(out.glob("shard_*.npz"))
    if not shards:
        raise SystemExit(f"no shards in {out}")
    tot = {"shards": len(shards), "rows": 0, "searched": 0, "games": 0, "search_differs": 0}
    for p in shards:
        z = np.load(p)
        meta = json.loads(str(z["meta"]))
        keys = set(z.files) - {"meta"}
        want = set(TOK_KEYS + OPT_KEYS + ROW_KEYS) | ({AFTER_KEY} if meta.get("after_k") else set())
        if meta.get("after_275"):
            want |= set(A2_ROW_KEYS + A2_TOK_KEYS)
        assert keys == want, f"{p.name}: keys {sorted(keys ^ want)}"
        assert not keys & set(FORBIDDEN)
        n, nt, no = len(z["game"]), int(z["ntok"].astype(np.int64).sum()), int(z["nopt"].astype(np.int64).sum())
        for k in ROW_KEYS:
            assert len(z[k]) == n, (p.name, k)
        for k in TOK_KEYS:
            assert len(z[k]) == nt, (p.name, k)
        for k in OPT_KEYS + ((AFTER_KEY,) if AFTER_KEY in keys else ()):
            assert len(z[k]) == no, (p.name, k)
        assert set(np.unique(z["z"])) <= {-1.0, 0.0, 1.0} and set(np.unique(z["rec"])) <= {1, 2}
        assert (z["nopt"] >= 2).all() and (z["act"] >= 0).all() and (z["act"] < z["nopt"]).all()
        off = np.concatenate([[0], np.cumsum(z["nopt"].astype(np.int64))])
        tau = meta["target_tau"]
        for r in np.nonzero(z["rec"] == 1)[0]:
            s, e = off[r], off[r + 1]
            lp, q, cn, tg = z["logpi"][s:e], z["candq"][s:e], z["candn"][s:e], z["tgt"][s:e]
            tried = cn > 0
            assert tried[z["act"][r]] and abs(q[z["act"][r]] - z["rootq"][r]) < 1e-6, (p.name, r)
            w = lp[tried] + q[tried] / tau
            w = np.exp(w - w.max())
            assert np.allclose(w / w.sum(), tg[tried], atol=1e-3), (p.name, r)
            tot["search_differs"] += int(z["act"][r] != np.argmax(lp))
            if AFTER_KEY in keys:  # exp 203: a tried move has a value in [0, 1] (-1: it matched no re-dealt world),
                av = z[AFTER_KEY][s:e, -3].astype(np.float32)  # untried ones -1
                assert ((av >= 0) & (av <= 1) | (av == -1)).all() and (av[~tried] == -1).all(), (p.name, r, "after")
                tot["after_tried"] = tot.get("after_tried", 0) + int(tried.sum())
                tot["after_miss"] = tot.get("after_miss", 0) + int((tried & (av == -1)).sum())
        if "a2_ntok" in keys:  # exp 275: only searched rows carry after positions; tokens add up; opts are tried
            m, a2n = z["a2_meta"], z["a2_ntok"].astype(np.int64)
            assert m.shape == (n, 2, 4) and a2n.shape == (n, 2), (p.name, "a2 shapes")
            assert len(z["a2_tok_f"]) == len(z["a2_tok_i"]) == int(a2n.sum()), (p.name, "a2 tokens")
            has = m[..., 0] >= 0
            assert not has[z["rec"] != 1].any(), (p.name, "a2 on an unsearched row")
            assert ((a2n > 0) <= (has & (m[..., 2] == 0))).all(), (p.name, "a2 tokens without a position")
            for r, k in zip(*np.nonzero(has)):
                j = int(m[r, k, 0])
                assert z["candn"][off[r] + j] > 0, (p.name, r, "a2 candidate not tried")
            tot["a2_rows"] = tot.get("a2_rows", 0) + int(has[:, 0].sum())
            tot["a2_pairs"] = tot.get("a2_pairs", 0) + int(has.all(1).sum())
            tot["a2_ended"] = tot.get("a2_ended", 0) + int((has & (m[..., 2] == 1)).sum())
            tot["a2_flip"] = tot.get("a2_flip", 0) + int((has & (m[..., 1] == 1)).sum())
        if n:  # a4's probabilities over each row's options sum to 1
            assert np.allclose(np.add.reduceat(np.exp(z["logpi"].astype(np.float64)), off[:-1]), 1, atol=1e-3), p.name
        tot["rows"] += n
        tot["searched"] += int((z["rec"] == 1).sum())
        tot["games"] += meta["games"]
    tot["search_differs_share"] = tot["search_differs"] / max(1, tot["searched"])
    return tot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--check", action="store_true", help="check the shards in --out and stop")
    ap.add_argument("--ckpt", default=str(A4) + ".pt", help="the model (torch answers; also its config)")
    ap.add_argument("--go", default="", help="answer the model in Go from this .orgw export instead of torch")
    ap.add_argument("--device", default="cpu", help="torch device when torch answers: cpu, mps or cuda")
    ap.add_argument("--threads", type=int, default=None, help="torch threads (default: CORES if set, else 4)")
    ap.add_argument("--deck-pool", default=str(POOL_TSV))
    ap.add_argument("--split", default="train", help="pool split the decks come from (never the eval split for data)")
    ap.add_argument("--envs", type=int, default=1, help="Envs, one thread each (torch: keeps the GPU busy)")
    ap.add_argument("--games", type=int, default=64, help="games in flight per Env")
    ap.add_argument("--playout", type=int, default=144, help="play-outs per candidate (the crowned bot's 144)")
    ap.add_argument("--playout-frac", type=float, default=0.25, help="share of decisions searched")
    ap.add_argument("--rows", type=int, default=64, help="batch rows per game for play-outs")
    ap.add_argument("--turns", type=int, default=2)
    ap.add_argument("--depth", type=int, default=40)
    ap.add_argument("--cap", type=int, default=16, help="candidates per searched decision")
    ap.add_argument("--tau", type=float, default=0.02, help="play-out choice temperature (the crowned bot's)")
    ap.add_argument("--target-tau", type=float, default=0.05, help="temperature of the stored tgt (rebuildable)")
    ap.add_argument("--go-threads", type=int, default=None, help="--go: goroutines per game for a play-out "
                    "round's rows (default: CORES if set, else 1; results do not depend on it)")
    ap.add_argument("--po-workers", type=int, default=0, help="goroutines stepping a game's play-out rows (0: default)")
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--shard-games", type=int, default=200, help="finished games per shard")
    ap.add_argument("--max-games", type=int, default=0, help="stop after this many games (0: --hours only)")
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--max-searched", type=int, default=0, help="stop once this many searched rows are kept (0: off)")
    ap.add_argument("--searched-only", action="store_true", help="keep searched rows (rec 1) only (exp 275)")
    ap.add_argument("--cpu-hours", type=float, default=0.0, help="stop at this process CPU (0: no cap)")
    ap.add_argument("--report-s", type=float, default=60.0)
    stoprule.add_args(ap)  # exp 126: on by default since 2026-12-13 (--stop-z 0: full search)
    ap.add_argument("--fork-log", default="", help="exp 166: JSON-lines fork log (library with fork_log, needs --go)")
    ap.add_argument("--risk-log", default="", help="exp 167: JSON-lines risk log (library with risk_log, needs --go)")
    ap.add_argument("--risk-frac", type=float, default=0.1, help="exp 167: share of searched decisions scored")
    ap.add_argument("--self-agree-log", default="", help="exp 188: JSON-lines log of re-searched decisions (library "
                    "with self_agree_log): every overruled searched decision of model 0 is searched again, fresh worlds")
    ap.add_argument("--self-agree-frac", type=float, default=0.0, help="exp 188: share of non-overruled searched "
                    "decisions also re-searched (for comparison)")
    ap.add_argument("--prefix-log", default="", help="exp 191: JSON-lines log of every searched decision of model 0 "
                    "(picks at 8/16/32/64-world caps; selected moves scored on 144 fresh worlds; library with prefix_log)")
    ap.add_argument("--prefix-depth-frac", type=float, default=0.0, help="exp 191 Part B: share of overrules re-searched "
                    "with imagined play cut to 1/2/4/8 decisions or one turn")
    ap.add_argument("--horizon-log", default="", help="exp 204: JSON-lines log of every searched decision of model 0 "
                    "with each --horizon-turns arm's pick on the same worlds and, where one differs, raw finishes of "
                    "every distinct pick (library with horizon_log, needs --go)")
    ap.add_argument("--horizon-turns", default="2,3,4", help="exp 204: imagined-game turns of each arm")
    ap.add_argument("--horizon-cap", type=int, default=64, help="exp 204: worlds per candidate at most, each arm")
    ap.add_argument("--horizon-depth-per-turn", type=int, default=20, help="exp 204: decision cap per imagined turn")
    ap.add_argument("--horizon-reps", type=int, default=2, help="exp 204: keyed-luck finishes per forked move")
    ap.add_argument("--root-log", default="", help="exp 210: JSON-lines log of every searched decision of model 0 "
                    "with every option's look-ahead value, each --root-arms arm's pick on the same worlds and, where one "
                    "differs, raw finishes of every distinct pick (library with root_log, needs --go)")
    ap.add_argument("--root-arms", default="0.03:0,0:16,0.03:16", help="exp 210: arms as tau:w (look value / tau "
                    "added to the root's log prior; look value blended into play-out means as w worlds)")
    ap.add_argument("--root-k", type=int, default=4, help="exp 210: re-dealt worlds per option of the root look")
    ap.add_argument("--root-reps", type=int, default=2, help="exp 210: keyed-luck finishes per forked move")
    ap.add_argument("--keyed-log", default="", help="exp 207: JSON-lines log of every searched decision of model 0: "
                    "fixed-world scores with ordinary vs position-keyed draws on the same worlds, stop-rule searches "
                    "both ways on the game's and a fresh world seed, and a reference search on a share (library with "
                    "keyed_log)")
    ap.add_argument("--keyed-fixed", type=int, default=32, help="exp 207: worlds per candidate of the fixed runs")
    ap.add_argument("--keyed-ref", type=int, default=144, help="exp 207: worlds per candidate of the reference search")
    ap.add_argument("--keyed-ref-frac", type=float, default=0.25, help="exp 207: share of decisions with a reference")
    ap.add_argument("--playout-keyed", action="store_true", help="exp 207: model 0's imagined games draw "
                    "position-keyed random numbers (library with playout_keyed)")
    ap.add_argument("--after-k", type=int, default=0, help="exp 203: store, per tried move of a searched row, the Go "
                    "network's value-head input, value and next-decider shares one decision later, averaged over this "
                    "many re-dealt worlds (library with after_k, needs --go; 0 off)")
    ap.add_argument("--after-275", action="store_true", help="exp 275: store, per searched row, the encoded positions "
                    "after its top-2 candidates on one shared re-dealt world (library with org_bind_record_after275, "
                    "needs --go)")
    ap.add_argument("--extra", default="", help="JSON of further Env config keys merged last (e.g. a8's opening rules "
                    "and look-ahead imagined games; exp 275)")
    ap.add_argument("--extra-file", nargs="*", default=[], help="JSON files of Env config keys merged in order before "
                    "--extra (keys starting with _ are dropped)")
    ap.add_argument("--no-shards", action="store_true", help="keep no rows (e.g. a fork-log-only run)")
    args = ap.parse_args()
    out = Path(args.out)
    if args.check:
        print(json.dumps(check(out)), flush=True)
        return
    out.mkdir(parents=True, exist_ok=True)

    pool = Path(args.deck_pool)
    prow = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == args.split]
    if not decks:
        raise SystemExit(f"no {args.split} decks in {pool}")

    R = args.rows
    extra = {"search": True, "record": True, "split_seats": False,
             "playout": args.playout, "playout_rows": R, "playout_turns": args.turns, "playout_depth": args.depth,
             "playout_tau": args.tau, "playout_target_tau": args.target_tau, "playout_cap": args.cap,
             "playout_frac": args.playout_frac, "opp_belief": args.belief, "opp_belief_pool": str(pool)}
    extra.update(stoprule.config(args))
    if args.fork_log:  # exp 166
        if not args.go:
            raise SystemExit("--fork-log needs --go (the forks are finished by the Go network)")
        extra["fork_log"] = str(Path(args.fork_log).resolve())
    if args.risk_log:  # exp 167: one-step option scores at a share of model 0's searched decisions
        if not args.go:
            raise SystemExit("--risk-log needs --go (the scorer runs the Go network)")
        extra.update(risk_log=str(Path(args.risk_log).resolve()), risk_net=str(args.go), risk_frac=args.risk_frac)
    if args.self_agree_log:  # exp 188
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"self_agree_log" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 188's self_agree_log: it would silently ignore it")
        extra.update(self_agree_log=str(Path(args.self_agree_log).resolve()), self_agree_frac=args.self_agree_frac)
    if args.prefix_log:  # exp 191
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"prefix_log" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 191's prefix_log: it would silently ignore it")
        extra.update(prefix_log=str(Path(args.prefix_log).resolve()), prefix_depth_frac=args.prefix_depth_frac)
    if args.horizon_log:  # exp 204
        if not args.go:
            raise SystemExit("--horizon-log needs --go (the forks are finished by the Go network)")
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"horizon_log" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 204's horizon_log: it would silently ignore it")
        extra.update(horizon_log=str(Path(args.horizon_log).resolve()),
                     horizon_turns=[int(x) for x in args.horizon_turns.split(",")], horizon_cap=args.horizon_cap,
                     horizon_depth_per_turn=args.horizon_depth_per_turn, horizon_reps=args.horizon_reps)
    if args.root_log:  # exp 210
        if not args.go:
            raise SystemExit("--root-log needs --go (the look and the forks run the Go network)")
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"root_log" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 210's root_log: it would silently ignore it")
        arms = [dict(zip(("tau", "w"), (float(x) for x in a.split(":")))) for a in args.root_arms.split(",")]
        extra.update(root_log=str(Path(args.root_log).resolve()), root_arms=arms, root_look_k=args.root_k,
                     root_reps=args.root_reps)
    if args.keyed_log or args.playout_keyed:  # exp 207
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"keyed_log" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 207's keyed draws: it would silently ignore them")
        if args.keyed_log:
            extra.update(keyed_log=str(Path(args.keyed_log).resolve()), keyed_fixed=args.keyed_fixed,
                         keyed_ref=args.keyed_ref, keyed_ref_frac=args.keyed_ref_frac)
        if args.playout_keyed:
            extra["playout_keyed"] = True
    after_f = 0
    if args.after_k:  # exp 203
        if not args.go:
            raise SystemExit("--after-k needs --go (the after-move features are the Go network's)")
        lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
        if b"after_k" not in lib.read_bytes():
            raise SystemExit(f"{lib} predates exp 203's after_k: it would silently ignore it")
        raw = Path(args.go).read_bytes()
        hl = int.from_bytes(raw[6:10], "little")
        after_f = 2 * int(json.loads(raw[10:10 + hl])["cfg"]["d"]) + 3
        extra["after_k"] = args.after_k
    if args.after_275 and not args.go:
        raise SystemExit("--after-275 needs --go (Go answers the model, so the after positions match its search)")
    for f in args.extra_file:  # exp 275
        extra.update({k: v for k, v in json.loads(Path(f).read_text()).items() if not k.startswith("_")})
    if args.extra:
        extra.update(json.loads(args.extra))
    if args.po_workers:
        extra["playout_workers"] = args.po_workers
    models = None
    if args.go:
        extra["go_net"] = [str(args.go), str(args.go)]
        extra["go_threads"] = args.go_threads = cores.go_threads(args.go_threads, old=1)
    else:
        import torch
        from model import load as load_model
        cores.threads(args.threads, old=4)
        probe = Env(decks[:2], batch=1)
        spec, tables = probe.spec, probe.cards()
        probe.close()
        m = load_model(args.ckpt, spec, tables, args.device)
        m.eval()
        m.set_cache()
        models = [m, m]

    gens = []
    for k in range(args.envs):
        env = Env(decks, batch=args.games * (1 + R), seed=args.seed + 7919 * k, opp=OPP_SELF, extra=extra)
        env.bind_search()
        env.bind_record()
        env.bind_record_act()
        env.bind_record_q()
        if after_f:
            env.bind_record_after(after_f)
        if args.after_275:
            env.bind_record_after275(args.games)
        assert not hasattr(env, "pbuf")
        gens.append(Gen(f"env{k}", env, k << 40, models, args.device))
    meta = {"args": vars(args), "decks": len(decks), "target_tau": args.target_tau, "device": args.device if not args.go else "go",
            "lib": os.environ.get("ORGANIC_LIB", "default"), "build": build_info(decks), "host": os.uname().nodename, "cpus": os.cpu_count()}
    (out / "config.json").write_text(json.dumps(meta, indent=1, default=str))
    print(json.dumps(meta, default=str), flush=True)
    log = open(out / "log.jsonl", "a")

    t0, c0 = time.time(), cpu_seconds()
    for g in gens:
        g.start()
    pend = {"rows": [], "games": 0}
    tot = {"games": 0, "rows": 0, "searched": 0, "shards": 0, "differs": 0}
    nshard = len(list(out.glob("shard_*.npz")))
    last = t0

    def flush(final=False):
        nonlocal nshard
        if args.no_shards:
            pend["rows"], pend["games"] = [], 0
            return
        if not pend["rows"] or (pend["games"] < args.shard_games and not final):
            return
        a = {k: np.concatenate([r[k] for r in pend["rows"]]) for k in pend["rows"][0]}
        write_shard(out / f"shard_{nshard:05d}.npz", a,
                    {"games": pend["games"], "target_tau": args.target_tau, "t": time.time() - t0, "after_k": args.after_k,
                     "after_275": int(args.after_275)})
        nshard += 1
        tot["shards"] += 1
        pend["rows"], pend["games"] = [], 0

    stop = None
    while stop is None:
        time.sleep(1.0)
        for g in gens:
            if g.error:
                raise g.error
            a, res = g.take()
            pend["games"] += len(res)
            tot["games"] += len(res)
            if a is not None and args.searched_only:  # exp 275: keep searched rows only (disk)
                tot["rows_dropped"] = tot.get("rows_dropped", 0) + int((a["rec"] != 1).sum())
                a = select(a, a["rec"] == 1) if (a["rec"] == 1).any() else None
            if a is not None:
                pend["rows"].append(a)
                tot["rows"] += len(a["game"])
                s = a["rec"] == 1
                tot["searched"] += int(s.sum())
                if s.any():  # does the search pick a different move from a4's top choice?
                    off = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])
                    for r in np.nonzero(s)[0]:
                        tot["differs"] += int(a["act"][r] != np.argmax(a["logpi"][off[r]:off[r + 1]]))
        flush()
        now = time.time()
        wall, cpu = now - t0, cpu_seconds() - c0
        if args.max_games and tot["games"] >= args.max_games:
            stop = "max_games"
        elif args.max_searched and tot["searched"] >= args.max_searched:
            stop = "max_searched"
        elif wall >= args.hours * 3600:
            stop = "hours"
        elif args.cpu_hours and cpu >= args.cpu_hours * 3600:
            stop = "cpu_hours"
        if now - last >= args.report_s or stop:
            last = now
            row = {"t": round(wall, 1), "cpu_h": round(cpu / 3600, 3), "games": tot["games"], "rows": tot["rows"],
                   "searched": tot["searched"], "searched_per_s": round(tot["searched"] / wall, 2),
                   "rows_per_s": round(tot["rows"] / wall, 1), "games_per_h": round(tot["games"] / wall * 3600),
                   "cpu_per_wall": round(cpu / wall, 2), "search_differs": round(tot["differs"] / max(1, tot["searched"]), 3),
                   "model_rows": sum(g.model_rows for g in gens),
                   "model_s_share": round(sum(g.model_s for g in gens) / max(1e-9, wall * len(gens)), 3),
                   "shards": nshard}
            if models is not None and args.device.startswith("cuda"):
                import torch
                row["gpu_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
            if stop:
                row["stop"] = stop
            log.write(json.dumps({**row, "build": meta["build"]}) + "\n")
            log.flush()
            print(json.dumps(row), flush=True)
    for g in gens:
        g.halt = True
    for g in gens:
        g.join(timeout=60)
    for g in gens:  # rows of games that finished while halting
        a, res = g.take()
        pend["games"] += len(res)
        if a is not None:
            pend["rows"].append(a)
    flush(final=True)
    for g in gens:
        g.env.close()


if __name__ == "__main__":
    main()
