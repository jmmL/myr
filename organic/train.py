"""Train the organic model by self-play, from wins and losses only (PPO with GAE over each player's decisions).

  python organic/train.py --run organic/runs/NAME --decks 0,5,9 [--hours 8 --cpu-hours 60] ...

No search, no heuristic and no imitation anywhere in the learner. The heuristic bot (hbot) appears only as an
evaluation opponent. Checkpoints are compared by game results, never by loss.
"""
from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, sample_decks, OPP_HBOT, OPP_RANDOM  # noqa: E402
from model import Model, ModelConfig, save  # noqa: E402
from rollout import SelfPlay, evaluate, head_to_head, paired_deals  # noqa: E402
from model import load as load_model  # noqa: E402


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def gae(batch, results, lam):
    """Advantages and λ-returns per (game, seat) sequence; the reward is +1 win, -1 loss, 0 draw/stall/cap."""
    a = batch.a
    v = a["value"].astype(np.float64)
    key = a["game"].astype(np.int64) * 2 + a["seat"].astype(np.int64)
    order = np.argsort(key, kind="stable")
    adv = np.zeros(batch.n)
    k_sorted = key[order]
    v_sorted = v[order]
    last = len(order) - 1
    run = 0.0
    for j in range(last, -1, -1):
        g, s = divmod(int(k_sorted[j]), 2)
        if j == last or k_sorted[j + 1] != k_sorted[j]:
            w, code, _ = results[g]
            R = 0.0 if (code != 1 or w < 0) else (1.0 if w == s else -1.0)
            delta = R - v_sorted[j]
            run = delta
        else:
            delta = v_sorted[j + 1] - v_sorted[j]
            run = delta + lam * run
        adv[order[j]] = run
    ret = adv + v
    return adv.astype(np.float32), ret.astype(np.float32)


def forward_rows(model, batch, rows, device, chunks=1):
    """Log-prob of the taken action, value and policy entropy for each row of a minibatch.

    The minibatch is sorted by token count and run in `chunks` pieces, each padded only to its own longest row
    (one long board otherwise pads all ~2,000 rows). Same rows, same per-row outputs, one card-encoder pass shared
    by all pieces, so the loss and gradients equal the single padded pass up to float rounding.
    Returns (lp, value, entropy, rows) in the sorted row order."""
    if chunks > 1:
        rows = rows[np.argsort(batch.a["ntok"][rows], kind="stable")]
    cards = model.cards() if model.training else None
    lps, vals, ents = [], [], []
    for part in np.array_split(rows, max(1, min(chunks, len(rows)))):
        if len(part) == 0:
            continue
        ob = batch.tensors(part, device)
        logits, value = model(ob, cards=cards)
        logp_all = torch.log_softmax(logits, -1)
        a = torch.from_numpy(batch.a["act"][part].astype(np.int64)).to(device)
        lps.append(logp_all.gather(1, a[:, None]).squeeze(1))
        p = logp_all.exp()
        ents.append(-(p * logp_all.masked_fill(p == 0, 0)).sum(-1))
        vals.append(value)
    return torch.cat(lps), torch.cat(vals), torch.cat(ents), rows


def ppo_update(model, opt, batch, adv, ret, args, device):
    model.train()
    model.clear_cache()
    n = batch.n
    stats = {"pi_loss": 0.0, "v_loss": 0.0, "entropy": 0.0, "kl": 0.0, "clip": 0.0, "mb": 0}
    old_lp = torch.from_numpy(batch.a["logp"]).to(device)
    act = torch.from_numpy(batch.a["act"].astype(np.int64)).to(device)
    adv_t = torch.from_numpy(adv).to(device)
    ret_t = torch.from_numpy(ret).to(device)
    if args.adv_norm:
        adv_t = (adv_t - adv_t.mean()) / (adv_t.std() + 1e-8)
    stop = False
    for epoch in range(args.epochs):
        perm = np.random.permutation(n)
        kls = []
        for s in range(0, n, args.minibatch):
            rows = perm[s:s + args.minibatch]
            if len(rows) < 32:
                continue
            lp, value, ent_rows, rows = forward_rows(model, batch, rows, device, args.len_chunks)
            r = torch.from_numpy(rows).to(device)
            ratio = torch.exp(lp - old_lp[r])
            A = adv_t[r]
            pi_loss = -torch.min(ratio * A, ratio.clamp(1 - args.clip, 1 + args.clip) * A).mean()
            v_loss = ((value - ret_t[r]) ** 2).mean()
            ent = ent_rows.mean()
            loss = pi_loss + args.vf * v_loss - args.ent * ent
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
            opt.step()
            with torch.no_grad():
                kl = (old_lp[r] - lp).mean().item()
                kls.append(kl)
                stats["pi_loss"] += pi_loss.item()
                stats["v_loss"] += v_loss.item()
                stats["entropy"] += ent.item()
                stats["kl"] += kl
                stats["clip"] += ((ratio - 1).abs() > args.clip).float().mean().item()
                stats["mb"] += 1
        if kls and np.mean(kls) > args.target_kl:
            stop = True
            break
    mb = max(stats.pop("mb"), 1)
    out = {k: v / mb for k, v in stats.items()}
    out["epochs_done"] = epoch + 1
    out["kl_stop"] = stop
    if str(device).startswith("mps"):
        torch.mps.empty_cache()
    model.eval()
    model.set_cache()
    return out


def explained_variance(v, ret):
    var = np.var(ret)
    return float(1 - np.var(ret - v) / var) if var > 0 else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--decks", default="", help="comma-separated indexes into the 80 sample decks (default all)")
    ap.add_argument("--mirror-only", action="store_true")
    ap.add_argument("--deck-pool", default="", help="pool.tsv of a deck corpus (decks in its decks/ dir): train on "
                    "--deck-split, evaluate on held-out --eval-split decks; overrides --decks")
    ap.add_argument("--deck-split", default="train")
    ap.add_argument("--eval-split", default="eval")
    ap.add_argument("--h2h-ref", default="", help="checkpoint each eval plays head to head on the eval decks")
    ap.add_argument("--batch", type=int, default=512, help="games in flight")
    ap.add_argument("--games", type=int, default=1000, help="finished games per update")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--minibatch", type=int, default=4096)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--vf", type=float, default=0.5)
    ap.add_argument("--ent", type=float, default=0.01)
    ap.add_argument("--lam", type=float, default=0.95)
    ap.add_argument("--target-kl", type=float, default=0.03)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--len-chunks", type=int, default=4,
                    help="run each minibatch in this many length-sorted pieces (less padding; same math)")
    ap.add_argument("--adv-norm", type=int, default=1)
    ap.add_argument("--d", type=int, default=64)
    ap.add_argument("--layers", type=int, default=2)
    ap.add_argument("--heads", type=int, default=4)
    ap.add_argument("--ff", type=int, default=128)
    ap.add_argument("--card-ids", type=int, default=1)
    ap.add_argument("--device", default="cpu", help="acting device")
    ap.add_argument("--train-device", default="cpu")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--eval-every", type=int, default=10, help="updates between evals")
    ap.add_argument("--eval-pairs", type=int, default=100)
    ap.add_argument("--eval-seed", type=int, default=777)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--cpu-hours", type=float, default=60.0)
    ap.add_argument("--updates", type=int, default=10**9)
    ap.add_argument("--plateau", type=int, default=8,
                    help="stop after this many evals without a new best window mean vs hbot")
    ap.add_argument("--plateau-window", type=int, default=5, help="evals averaged for the plateau rule")
    ap.add_argument("--plateau-delta", type=float, default=0.01)
    ap.add_argument("--plateau-metric", default="vs_hbot", choices=["vs_hbot", "vs_ref"])
    ap.add_argument("--init", default="")
    ap.add_argument("--opp-mix", default="", help="opponent mix (organic/league.py), e.g. "
                    "'self:0.6,ckpt:organic/runs/055-wide/final.pt:0.2,hbot:0.1,g011:0:0.1'; default: pure self-play")
    args = ap.parse_args()

    run = Path(args.run)
    (run / "ckpt").mkdir(parents=True, exist_ok=True)
    if args.threads:
        torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    if args.deck_pool:
        pool = Path(args.deck_pool)
        rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
        decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == args.deck_split]
        eval_decks = [pool.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == args.eval_split]
        ids, pairs = [], None
    else:
        all_decks = sample_decks()
        ids = [int(x) for x in args.decks.split(",")] if args.decks else list(range(len(all_decks)))
        decks = [all_decks[i] for i in ids]
        eval_decks = decks
    n = len(decks)
    if not args.deck_pool:
        pairs = [[i, i] for i in range(n)] if args.mirror_only else [[i, j] for i in range(n) for j in range(n)]
    env = Env(decks, batch=1 if args.opp_mix else args.batch, seed=args.seed, pairs=pairs)
    tables = env.cards()
    cfg = ModelConfig(d=args.d, layers=args.layers, heads=args.heads, ff=args.ff, card_ids=bool(args.card_ids))
    model = Model(env.spec, tables, cfg).to(args.train_device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr, eps=1e-5)
    if args.init:
        ck = torch.load(args.init, map_location=args.train_device, weights_only=False)
        model.load_state_dict(ck["state"])
        if ck.get("extra", {}).get("opt"):
            opt.load_state_dict(ck["extra"]["opt"])
            for g in opt.param_groups:
                g["lr"] = args.lr
    actor = model if args.device == args.train_device else None
    meta = {"args": vars(args), "decks": [str(d) for d in decks] if not args.deck_pool else [],
            "deck_pool": args.deck_pool, "n_decks": n, "eval_decks": [str(d) for d in eval_decks], "deck_ids": ids,
            "model": asdict(cfg),
            "params": sum(p.numel() for p in model.parameters())}
    (run / "config.json").write_text(json.dumps(meta, indent=1))
    log = open(run / "log.jsonl", "a")
    print(json.dumps({k: meta[k] for k in ("n_decks", "model", "params")} | {"eval_decks": len(eval_decks)}), flush=True)

    eval_deals = paired_deals(args.eval_pairs, len(eval_decks), args.eval_seed, None if args.deck_pool else pairs)
    ref = None
    if args.h2h_ref:
        ref = load_model(args.h2h_ref, env.spec, tables).to(args.device).eval()
        ref.set_cache()
    if args.opp_mix:
        from league import League, parse_mix
        mix = parse_mix(args.opp_mix)
        print(json.dumps({"opp_mix": mix}), flush=True)
        sp = League(mix, decks, args.batch, args.seed, args.device, (env.spec, tables), pairs)
    else:
        sp = SelfPlay(env, args.device)
    t0, c0 = time.time(), cpu_seconds()
    total_games = total_dec = 0
    best, since_best, evals = -1.0, 0, []
    model.eval()
    model.set_cache()

    def get_actor():
        if actor is not None:
            return actor
        m = Model(env.spec, tables, cfg).to(args.device)
        m.load_state_dict(model.state_dict())
        m.eval()
        m.set_cache()
        return m

    act_model = get_actor()
    for upd in range(args.updates):
        ta = time.time()
        per_opp = None
        if args.opp_mix:
            batch, res_map, steps, per_opp = sp.collect(act_model, args.games)
            results = list(res_map.values())
        else:
            batch, results, steps = sp.collect(act_model, args.games)
        tb = time.time()
        # collect returns results in sorted game-id order
        if not args.opp_mix:
            games = np.unique(batch.a["game"])
            res_map = dict(zip(games.tolist(), results))
        adv, ret = gae(batch, res_map, args.lam)
        st = ppo_update(model, opt, batch, adv, ret, args, args.train_device)
        act_model = get_actor()
        tc = time.time()
        total_games += len(results)
        total_dec += batch.n
        natural = [r for r in results if r[1] == 1]
        row = {"update": upd, "games": total_games, "decisions": total_dec, "wall_h": (tc - t0) / 3600,
               "cpu_h": (cpu_seconds() - c0) / 3600, "play_s": tb - ta, "train_s": tc - tb, "rows": batch.n,
               "turns": float(np.mean([r[2] for r in results])) if results else 0,
               "seat0_win": float(np.mean([r[0] == 0 for r in natural])) if natural else float("nan"),
               "unfinished": 1 - len(natural) / max(len(results), 1), "land_drop": sp.land_rate() if args.opp_mix else sp.lands.rate(),
               "adv_abs": float(np.abs(adv).mean()), "ret_mean": float(ret.mean()),
               "ev": explained_variance(batch.a["value"], ret), **st}
        if per_opp is not None:
            row["per_opp"] = per_opp
        if upd % args.eval_every == 0 or upd == args.updates - 1:
            emodel = act_model
            ev_r = evaluate(emodel, eval_decks, eval_deals, OPP_RANDOM, args.device)
            ev_h = evaluate(emodel, eval_decks, eval_deals, OPP_HBOT, args.device)
            row.update({"vs_random": ev_r["score"], "vs_random_ci": ev_r["ci95"], "vs_hbot": ev_h["score"],
                        "vs_hbot_ci": ev_h["ci95"], "eval_land_drop": ev_h["land_drop"]})
            if ref is not None:
                hh = head_to_head(emodel, ref, eval_decks, eval_deals, args.device)
                row.update({"vs_ref": hh["score"], "vs_ref_ci": hh["ci95"]})
            save(model, run / "ckpt" / f"u{upd:05d}.pt", {"update": upd, "games": total_games, "opt": opt.state_dict()})
            evals.append(row[args.plateau_metric])
            if len(evals) >= args.plateau_window:
                w = float(np.mean(evals[-args.plateau_window:]))
                row["window_hbot"], row["window_metric"] = w, args.plateau_metric
                if w > best + args.plateau_delta:
                    best, since_best = w, 0
                    save(model, run / "best.pt", {"update": upd, "games": total_games, "window_vs_hbot": best})
                else:
                    since_best += 1
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}), flush=True)
        (run / "status.json").write_text(json.dumps({"update": upd, "games": total_games, "best_vs_hbot": best,
                                                      "since_best": since_best, **{k: row[k] for k in ("wall_h", "cpu_h")}}))
        if since_best >= args.plateau:
            print("plateau stop", flush=True)
            break
        if row["wall_h"] >= args.hours or row["cpu_h"] >= args.cpu_hours:
            print("budget stop", flush=True)
            break
    save(model, run / "final.pt", {"games": total_games, "opt": opt.state_dict()})


if __name__ == "__main__":
    main()
