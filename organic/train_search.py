"""Train the organic model with lookahead (054 step B: expert iteration).

  python organic/train_search.py --run organic/runs/NAME --init START.pt --sims 16 [--deck-pool pool.tsv] ...

Both seats play every game through dirac/search with the model as the search's prior, value and bot (closed-list
belief: the opponent's hidden cards are dealt from real decklists, never seen). Every real decision the search
looked at becomes a training row whose policy target is the share of simulations each option got at the root; every
decision's value target is the game's result for the player deciding (+1 win, -1 loss, 0 draw or cut off). Nothing
hand-written proposes, picks or scores a move. Checkpoints are judged by games: head to head against the starting
model at equal simulations, never by loss.
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, OPP_SELF, OPP_HBOT, sample_decks  # noqa: E402
from export_go import export, go_ok  # noqa: E402
from model import load as load_model, save  # noqa: E402
from rollout import Batch, _ranges, answer_search, evaluate, evaluate_search, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


class SearchSelfPlay:
    """A search-mode Env kept running across updates; collect() returns finished games' record rows."""

    def __init__(self, env: Env, device):
        self.env, self.device = env, device
        env.bind_search()
        env.bind_record()
        self.obs = env.search_reset()
        self.chunks = []
        self.results = {}  # game id -> (winner seat or -1, end code, turns)
        self.evals = self.steps = 0
        self.nn_s = self.go_s = 0.0  # time answering the network requests / inside the Go step

    def _take(self, obs, idx):
        rb = self.env.rbuf
        ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
        T, O = int(ntok.max()), int(nopt.max())
        tm = np.arange(T)[None] < ntok[:, None]
        om = np.arange(O)[None] < nopt[:, None]
        self.chunks.append({
            "tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16), "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
            "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16), "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
            "tgt": rb["target"][idx, :O][om].astype(np.float16),
            "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
            "rec": rb["record"][idx].astype(np.int8), "rootq": rb["rootq"][idx].copy(),
            "act": np.zeros(len(idx), np.int16),  # unused (Batch counts rows by it)
            "game": obs["game"][idx].copy(), "seat": obs["seat"][idx].astype(np.int8),
            "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16)})

    def collect(self, model, games: int):
        env = self.env
        models = [model, model]
        done = 0
        while done < games:
            obs = self.obs
            rec = np.nonzero(env.rbuf["record"] > 0)[0]
            if len(rec):
                self._take(obs, rec)
            for i in np.nonzero(obs["end_game"] >= 0)[0]:
                self.results[int(obs["end_game"][i])] = (int(obs["end_winner"][i]), int(obs["end_code"][i]),
                                                         int(obs["end_turns"][i]))
                done += 1
            t0 = time.perf_counter()
            self.evals += answer_search(env, models, obs, self.device)
            t1 = time.perf_counter()
            self.steps += 1
            self.obs = env.search_step()
            self.nn_s += t1 - t0
            self.go_s += time.perf_counter() - t1
        a = {k: np.concatenate([c[k] for c in self.chunks]) for k in self.chunks[0]}
        batch = Batch(a)
        fin = np.array([g in self.results for g in a["game"]])
        train, rest = batch.select(fin), batch.select(~fin)
        self.chunks = [rest.a] if rest.n else []
        res = {int(g): self.results.pop(int(g)) for g in np.unique(train.a["game"])}
        return train, res

    def new_model(self):
        self.env.search_flush()


def value_targets(batch, results):
    """+1 if the row's deciding seat won its game, -1 if it lost, 0 for a draw or a cut-off game."""
    z = np.zeros(batch.n, np.float32)
    for k, (g, s) in enumerate(zip(batch.a["game"].tolist(), batch.a["seat"].tolist())):
        w, code, _ = results[g]
        z[k] = 0.0 if (code != 1 or w < 0) else (1.0 if w == s else -1.0)
    return z


def concat(batches):
    return Batch({k: np.concatenate([b.a[k] for b in batches]) for k in batches[0].a})


def train_update(model, opt, window, args, device):
    """Minibatch steps over the replay window (the last --window updates' rows): policy cross-entropy against the
    visit targets (rows with one) plus value MSE against the game result."""
    model.train()
    model.clear_cache()
    batch = concat([b for b, _ in window])
    z = np.concatenate([zz for _, zz in window])
    new_rows = window[-1][0].n
    steps = max(1, int(round(args.reuse * new_rows / args.minibatch)))
    st = {"pi_loss": 0.0, "v_loss": 0.0, "pi_entropy": 0.0, "tgt_entropy": 0.0, "agree": 0.0, "covered": 0.0}
    rec = batch.a["rec"]
    for _ in range(steps):
        rows = np.random.randint(0, batch.n, args.minibatch)
        ob = batch.tensors(rows, device)
        O = ob["opt_i"].shape[1]
        nopt = batch.a["nopt"][rows].astype(np.int64)
        om = np.arange(O)[None] < nopt[:, None]
        tg = np.zeros((len(rows), O), np.float32)
        tg[om] = batch.a["tgt"][_ranges(batch.opt_off[rows], nopt)]
        tg = torch.from_numpy(tg).to(device)
        has = torch.from_numpy(rec[rows] == 1).to(device)
        zt = torch.from_numpy(z[rows]).to(device)
        logits, value = model(ob)
        logp = torch.log_softmax(logits, -1)
        # -1 = an option no search candidate starts with (land plays, options past the candidate limit): it keeps
        # the model's own probability, and the candidates share theirs by visits, so the gradient only moves
        # probability between options the search weighed (step B1 trained land drops away without this).
        omt = torch.from_numpy(om).to(device)
        cover = (tg >= 0) & omt
        with torch.no_grad():
            p0 = torch.where(omt, logp.exp(), torch.zeros_like(logp))
            m = (p0 * cover).sum(-1, keepdim=True)
            tg = torch.where(cover, m * tg, p0)
        ce = -torch.where(tg > 0, tg * logp, torch.zeros_like(logp)).sum(-1)
        nh = has.sum().clamp(min=1)
        pi_loss = (ce * has).sum() / nh
        v_loss = ((value - zt) ** 2).mean()
        loss = pi_loss + args.vf * v_loss
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
        opt.step()
        with torch.no_grad():
            p = logp.exp()
            ent = -torch.where(p > 0, p * logp, torch.zeros_like(p)).sum(-1)
            tent = -torch.where(tg > 0, tg * torch.log(tg.clamp(min=1e-8)), torch.zeros_like(tg)).sum(-1)
            agree = (logits.argmax(-1) == tg.argmax(-1)).float()
            st["pi_loss"] += pi_loss.item()
            st["v_loss"] += v_loss.item()
            st["pi_entropy"] += ((ent * has).sum() / nh).item()
            st["tgt_entropy"] += ((tent * has).sum() / nh).item()
            st["agree"] += ((agree * has).sum() / nh).item()
            st["covered"] += ((m.squeeze(-1) * has).sum() / nh).item()  # model probability on search candidates
    out = {k: v / steps for k, v in st.items()}
    out["sgd_steps"] = steps
    out["window_rows"] = batch.n
    if str(device).startswith("mps"):
        torch.mps.empty_cache()
    model.eval()
    model.set_cache()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--init", required=True, help="starting checkpoint (also the head-to-head reference)")
    ap.add_argument("--ref", default="", help="head-to-head reference (default --init)")
    ap.add_argument("--decks", default="", help="indexes into the 80 sample decks (every ordered pair)")
    ap.add_argument("--deck-pool", default="", help="pool.tsv: train on --deck-split decks, evaluate on --eval-split")
    ap.add_argument("--deck-split", default="train")
    ap.add_argument("--eval-split", default="eval")
    ap.add_argument("--sims", type=int, default=16)
    ap.add_argument("--cpuct", type=float, default=0.5)
    ap.add_argument("--noise", type=int, default=1, help="Dirichlet noise on searched roots' priors")
    ap.add_argument("--sample-moves", type=int, default=15,
                    help="each seat's first N searched decisions pick a move in proportion to its visits (-1 all)")
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--belief-pool", default=str(ROOT / "data/fdn/pool.tsv"))
    ap.add_argument("--batch", type=int, default=256, help="games in flight")
    ap.add_argument("--games", type=int, default=300, help="finished games per update")
    ap.add_argument("--window", type=int, default=3, help="updates of rows kept for training")
    ap.add_argument("--reuse", type=float, default=2.0, help="times each new row is sampled, on average")
    ap.add_argument("--minibatch", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--vf", type=float, default=0.5)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--device", default="cpu", help="acting device")
    ap.add_argument("--train-device", default="mps")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--eval-every", type=int, default=10, help="updates between evals")
    ap.add_argument("--eval-pairs", type=int, default=100)
    ap.add_argument("--eval-seed", type=int, default=2041)
    ap.add_argument("--hbot-pairs", type=int, default=100, help="raw policy vs hbot each eval (diagnostic; 0 off)")
    ap.add_argument("--no-go", action="store_true",
                    help="answer the model through the Python bridge instead of its Go forward pass, re-exported after "
                         "every update (069: same outputs to ~1e-5; tree search 5.9x faster, half the CPU)")
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--cpu-hours", type=float, default=45.0)
    ap.add_argument("--updates", type=int, default=10**9)
    ap.add_argument("--min-land-drop", type=float, default=0.85, help="stop if the raw policy's land-drop rate vs hbot falls below")
    ap.add_argument("--plateau", type=int, default=6, help="evals without the window of vs_ref gaining --plateau-delta")
    ap.add_argument("--plateau-window", type=int, default=5)
    ap.add_argument("--plateau-delta", type=float, default=0.01)
    args = ap.parse_args()

    run = Path(args.run)
    (run / "ckpt").mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    if args.deck_pool:
        pool = Path(args.deck_pool)
        rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
        decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == args.deck_split]
        eval_decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == args.eval_split]
        pairs = None
    else:
        all_decks = sample_decks()
        ids = [int(x) for x in args.decks.split(",")] if args.decks else list(range(len(all_decks)))
        decks = eval_decks = [all_decks[i] for i in ids]
        pairs = [[i, j] for i in range(len(decks)) for j in range(len(decks))]
    common = {"opp_belief": args.belief, "opp_belief_pool": args.belief_pool, "cpuct": args.cpuct}
    extra = {"search": True, "sims": args.sims, "opp_model_sims": args.sims, "record": True,
             "noise": bool(args.noise), "sample_moves": args.sample_moves} | common
    env = Env(decks, batch=args.batch, seed=args.seed, pairs=pairs, opp=OPP_SELF, mulligans=2, extra=extra)
    tables = env.cards()
    model = load_model(args.init, env.spec, tables, args.train_device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr, eps=1e-5)
    ref = load_model(args.ref or args.init, env.spec, tables, args.device).eval()
    ref.set_cache()
    meta = {"args": vars(args), "decks": [] if args.deck_pool else [str(d) for d in decks], "deck_pool": args.deck_pool,
            "n_decks": len(decks), "eval_decks": [str(d) for d in eval_decks], "model": model.cfg.__dict__
            if hasattr(model, "cfg") else None, "search_extra": extra}
    (run / "config.json").write_text(json.dumps(meta, indent=1, default=str))
    log = open(run / "log.jsonl", "a")
    eval_deals = paired_deals(args.eval_pairs, len(eval_decks), args.eval_seed, None if args.deck_pool else pairs)
    eval_extra = {"sims": args.sims, "opp_model_sims": args.sims} | common

    def actor():
        m = load_model(args.init, env.spec, tables)  # architecture; weights copied below
        m.load_state_dict({k: v.cpu() for k, v in model.state_dict().items()})
        m = m.to(args.device).eval()
        m.set_cache()
        return m

    use_go = not args.no_go and go_ok()
    (run / "go").mkdir(exist_ok=True)
    ref_orgw = export(ref, run / "go" / "ref.orgw") if use_go else None

    def go_actor(m):
        """Self-play answers both seats (model ids 0 and 1: the same actor) in Go with m's weights."""
        if use_go:
            p = export(m, run / "go" / "actor.orgw")
            env.set_go_net(0, p)
            env.set_go_net(1, p)
            return p
        return None

    act_model = actor()
    act_orgw = go_actor(act_model)  # before the first reset, so no position goes through the bridge
    sp = SearchSelfPlay(env, args.device)
    t0, c0 = time.time(), cpu_seconds()
    total_games = total_rows = 0
    best, since_best, evals, window = -1.0, 0, [], []
    print(json.dumps({"decks": len(decks), "eval_decks": len(eval_decks), "sims": args.sims}), flush=True)
    for upd in range(args.updates):
        ta = time.time()
        ev0, sp0, nn0, go0 = sp.evals, sp.steps, sp.nn_s, sp.go_s
        ge0 = env.stats().get("GoEvals", 0)
        batch, results = sp.collect(act_model, args.games)
        tb = time.time()
        z = value_targets(batch, results)
        window = (window + [(batch, z)])[-args.window:]
        st = train_update(model, opt, window, args, args.train_device)
        act_model = actor()
        sp.new_model()
        act_orgw = go_actor(act_model)
        tc = time.time()
        total_games += len(results)
        total_rows += batch.n
        res = list(results.values())
        natural = [r for r in res if r[1] == 1]
        rec = batch.a["rec"]
        row = {"update": upd, "games": total_games, "rows": batch.n, "rows_total": total_rows,
               "wall_h": (tc - t0) / 3600, "cpu_h": (cpu_seconds() - c0) / 3600, "play_s": tb - ta, "train_s": tc - tb,
               "games_per_h": len(res) / max(tb - ta, 1e-9) * 3600, "evals": sp.evals - ev0, "steps": sp.steps - sp0,
               "nn_s": sp.nn_s - nn0, "go_s": sp.go_s - go0, "go": use_go,
               "go_evals": env.stats().get("GoEvals", 0) - ge0,
               "searched_share": float((rec == 1).mean()), "turns": float(np.mean([r[2] for r in res])),
               "unfinished": 1 - len(natural) / max(len(res), 1),
               "seat0_win": float(np.mean([r[0] == 0 for r in natural])) if natural else float("nan"),
               "z_mean": float(z.mean()), "rootq_mean": float(batch.a["rootq"][rec == 1].mean()) if (rec == 1).any()
               else float("nan"), **st}
        if upd % args.eval_every == 0 or upd == args.updates - 1:
            te = time.time()
            hh = evaluate_search([act_model, ref], eval_decks, eval_deals, OPP_SELF, args.device, batch=args.batch,
                                 extra=eval_extra | ({"go_net": [act_orgw, ref_orgw]} if use_go else {}))
            row.update({"vs_ref": hh["score"], "vs_ref_ci": hh["ci95"], "vs_ref_ssl": hh["breakdown"]})
            if args.hbot_pairs:
                hd = paired_deals(args.hbot_pairs, len(eval_decks), args.eval_seed + 1, None if args.deck_pool else pairs)
                eh = evaluate(act_model, eval_decks, hd, OPP_HBOT, args.device)
                row.update({"raw_vs_hbot": eh["score"], "raw_vs_hbot_ci": eh["ci95"], "raw_land_drop": eh["land_drop"]})
            row["eval_s"] = time.time() - te
            save(model, run / "ckpt" / f"u{upd:05d}.pt", {"update": upd, "games": total_games, "opt": opt.state_dict()})
            evals.append(row["vs_ref"])
            if len(evals) >= args.plateau_window:
                w = float(np.mean(evals[-args.plateau_window:]))
                row["window_vs_ref"] = w
                if w > best + args.plateau_delta:
                    best, since_best = w, 0
                    save(model, run / "best.pt", {"update": upd, "games": total_games, "window_vs_ref": best})
                else:
                    since_best += 1
            row["wall_h"], row["cpu_h"] = (time.time() - t0) / 3600, (cpu_seconds() - c0) / 3600
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}), flush=True)
        (run / "status.json").write_text(json.dumps({"update": upd, "games": total_games, "best_window": best,
                                                      "since_best": since_best, "wall_h": row["wall_h"],
                                                      "cpu_h": row["cpu_h"]}))
        if since_best >= args.plateau:
            print("plateau stop", flush=True)
            break
        if row.get("raw_land_drop", 1.0) < args.min_land_drop:
            print("land-drop guard stop", flush=True)  # step B1's failure: the policy stopped playing lands
            break
        if row["wall_h"] >= args.hours or row["cpu_h"] >= args.cpu_hours:
            print("budget stop", flush=True)
            break
    save(model, run / "final.pt", {"games": total_games, "opt": opt.state_dict()})


if __name__ == "__main__":
    main()
