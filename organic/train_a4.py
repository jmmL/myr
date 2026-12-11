"""a4 training (exp 074): PPO self-play from a3, plus any of four additions, each switchable so arms differ only in
the parts being tested.

  python organic/train_a4.py --run organic/runs/074-a4/B --init organic/runs/055-wide/final.pt \
      --playout 48 --playout-frac 0.25 --pool-share 0.3 --ref-beta 0.02 --aux 0.05 --value-blend 0.5

Every decision is made in Go (the model's Go export, organic/export_go.py), and every decision of the learner with
two or more options comes back as a training row with the move taken (gorge-organic search.go recordAct).

The additions (all off by default; off = plain PPO self-play as 055, on the same code path):
  - search targets (--playout K --playout-frac F): the learner's seat runs play-out search (exp 060) on a share F of
    its decisions, K imagined games per candidate, and plays the search's move. Those rows train the policy toward
    the search's improved policy p'(c) ∝ p(c) exp(Q(c)/tau_t) (cross-entropy, weight --search-w) instead of PPO;
    the other rows train by PPO as usual. Options the search did not try keep the model's own probability.
  - value blend (--value-blend b): a searched row's value target is (1 - b) x its PPO return + b x the search's Q of
    the move played (exp 068's idea; 0..1 mapped to -1..1).
  - past copies (--pool-share s): a share s of games are played against a frozen past copy (a3 or a snapshot of this
    run, one picked at random each update), learner seat drawn per game; only the learner's rows are trained.
  - reference pull (--ref-beta beta): beta x KL(policy || reference) on every row, the reference starting as the init
    model and moved to the current model every --ref-every updates (the "magnet" of Ataraxos-style training).
  - entropy floor (--ent-floor f, exp 080 refresh): each decision kind k (priority, attackers, blockers, target,
    modes, choose, trigger order, mulligan) gets its own entropy weight alpha_k, starting at --ent. After every update,
    if kind k's mean policy entropy is below f x the mean log(options) of its rows, alpha_k rises (up to --ent-max);
    when above, it falls back toward --ent, never below. The model chooses where within a kind to stay unsure; nothing
    says which move. Off (f = 0): every alpha_k = --ent, the plain loss exactly.
  - hand guess (--aux w): two training-only outputs on the model's summary vector predict the opponent's main colours
    (32 masks) and the cards in their hand, weight w each. Targets come from the real game (peek.go) and are never
    model input; the outputs are not exported and play no part in choosing moves.

Nothing hand-written proposes, picks or scores a move. Checkpoints are judged by games (head to head against the init
model on held-out decks), never by loss.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import resource
import sys
import threading
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, OPP_SELF, END_NATURAL  # noqa: E402
from export_go import export, go_ok  # noqa: E402
from guesser import deck_counts, hand_loss, main_colours  # noqa: E402
from model import Model, ModelConfig, save  # noqa: E402
from rollout import Batch, LandDrops, _ranges, head_to_head, paired_deals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "data/fdn/pool.tsv"


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


class Collector(threading.Thread):
    """One search-mode Env playing on its own thread (the Go calls release the GIL). Keeps the learner's record rows
    and finished games' results; pauses while `cap` finished games wait to be taken."""

    ROW_KEYS = ("glo_f", "glo_i", "game", "seat", "ntok", "nopt")

    def __init__(self, name, env: Env, offset: int, cap: int, peek: bool):
        super().__init__(daemon=True, name=name)
        self.env, self.offset, self.cap, self.peek = env, offset, cap, peek
        self.lock = threading.Lock()
        self.chunks, self.results = [], {}
        self.swaps = []
        self.halt = False
        self.error = None
        self.lands = LandDrops()
        self.steps = 0

    def swap(self, model_id, path):
        with self.lock:
            self.swaps.append((model_id, str(path)))

    def finished(self):
        with self.lock:
            return len(self.results)

    def _harvest(self, obs):
        rb = self.env.rbuf
        idx = np.nonzero(rb["record"] > 0)[0]
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        if len(idx) == 0 and len(ends) == 0:
            return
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
                  "tgt": rb["target"][idx, :O][om].astype(np.float16),
                  "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
                  "game": obs["game"][idx] + self.offset, "seat": obs["seat"][idx].astype(np.int8),
                  "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16),
                  "act": rb["act"][idx].astype(np.int16), "logp": rb["logp"][idx].copy(),
                  "value": rb["val"][idx].copy(), "rec": rb["record"][idx].astype(np.int8),
                  "rootq": rb["rootq"][idx].copy()}
            if self.peek:
                pb = self.env.pbuf
                ch["opp_deck"] = pb["opp_deck"][idx].copy()
                ch["opp_hand"] = pb["opp_hand"][idx].astype(np.int16)
            self.lands.see(obs, idx, rb["act"][idx])
        with self.lock:
            if ch is not None:
                self.chunks.append(ch)
            for i in ends:
                self.results[int(obs["end_game"][i]) + self.offset] = (
                    int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_turns"][i]))

    def run(self):
        try:
            env = self.env
            obs = env.search_reset()
            self._harvest(obs)
            while not self.halt:
                with self.lock:
                    swaps, self.swaps = self.swaps, []
                for m, p in swaps:
                    env.set_go_net(m, p)
                if len(self.results) >= self.cap:
                    time.sleep(0.02)
                    continue
                obs = env.search_step()
                self.steps += 1
                if obs["active"].any():
                    raise RuntimeError("a row asks Python for an answer: every model must have a Go network")
                self._harvest(obs)
        except Exception as ex:  # surfaced by the main thread
            self.error = ex

    def take(self):
        """Rows of finished games (as one Batch) and their results; rows of unfinished games stay."""
        with self.lock:
            chunks, results = self.chunks, self.results
            self.chunks, self.results = [], {}
        if not chunks:
            return None, results
        a = {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]}
        b = Batch(a)
        fin = np.isin(a["game"], np.fromiter(results.keys(), np.int64, len(results)))
        done, rest = b.select(fin), b.select(~fin)
        if rest.n:
            with self.lock:
                self.chunks.insert(0, rest.a)
        # results of games whose rows are all here (a game with no learner rows still counts as played)
        return (done if done.n else None), results


class EvalWorker(threading.Thread):
    """Plays the head-to-head checks against the init model on the CPU in the background, so the training loop
    never waits for them (exp 076). One at a time, in order."""

    def __init__(self, make_model, ref_model, decks, deals, threads):
        super().__init__(daemon=True, name="eval")
        self.make, self.ref, self.decks, self.deals, self.threads = make_model, ref_model, decks, deals, threads
        self.q, self.out, self.cv = [], [], threading.Condition()
        self.busy = False
        self.start()

    def submit(self, upd, state):
        with self.cv:
            self.q.append((upd, state))
            self.cv.notify()

    def done(self):
        with self.cv:
            out, self.out = self.out, []
        return out

    def drain(self):
        with self.cv:
            while self.q or self.busy:
                self.cv.wait()
            out, self.out = self.out, []
        return out

    def run(self):
        torch.set_num_threads(self.threads)
        while True:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                upd, state = self.q.pop(0)
                self.busy = True
            m = self.make()
            m.load_state_dict(state)
            m.eval()
            m.set_cache()
            hh = head_to_head(m, self.ref, self.decks, self.deals, "cpu")
            with self.cv:
                self.out.append((upd, hh))
                self.busy = False
                self.cv.notify_all()


def gae(a, results, lam):
    """Advantages and λ-returns per (game, seat) row sequence; reward +1 win, -1 loss, 0 draw/stall/cap (as train.py)."""
    v = a["value"].astype(np.float64)
    key = a["game"].astype(np.int64) * 2 + a["seat"].astype(np.int64)
    order = np.argsort(key, kind="stable")
    n = len(v)
    adv = np.zeros(n)
    ks, vs = key[order], v[order]
    run = 0.0
    for j in range(n - 1, -1, -1):
        g, s = divmod(int(ks[j]), 2)
        if j == n - 1 or ks[j + 1] != ks[j]:
            w, code, _ = results[g]
            R = 0.0 if (code != END_NATURAL or w < 0) else (1.0 if w == s else -1.0)
            run = R - vs[j]
        else:
            run = vs[j + 1] - vs[j] + lam * run
        adv[order[j]] = run
    return adv.astype(np.float32), (adv + v).astype(np.float32)


class Aux(nn.Module):
    """Training-only outputs on the model's summary vector (the value head's input): opponent main colours, hand."""

    def __init__(self, model: Model, n_cards: int):
        super().__init__()
        d2 = 2 * model.cfg.d
        self.colours = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, 32))
        self.hand = nn.Sequential(nn.Linear(d2, d2), nn.GELU(), nn.Linear(d2, n_cards))
        self._x = {}
        model.value.register_forward_pre_hook(lambda m, inp: self._x.__setitem__("x", inp[0]))

    def forward(self):
        x = self._x["x"]
        return self.colours(x), self.hand(x)


def padded(a, key, off, rows, O, fill=0.0):
    """A ragged per-option array as [len(rows), O]."""
    nopt = a["nopt"][rows].astype(np.int64)
    out = np.full((len(rows), O), fill, np.float32)
    om = np.arange(O)[None] < nopt[:, None]
    out[om] = a[key][_ranges(off[rows], nopt)]
    return out


STAT_KEYS = ("kl_raw", "pi_loss", "ce", "v_loss", "entropy", "ref_kl", "aux_col", "aux_hand", "clip")
# decision kinds (glo_i[:, 0]; as organic/policy_look.py); per-kind entropy sums ride after STAT_KEYS in the stat vector
KINDS = ("none", "priority", "attackers", "blockers", "target", "modes", "choose", "trig-order", "mulligan")
NK = 16
NSTAT = len(STAT_KEYS) + NK


def _part_loss(mdl, cards, part, dev, cx):
    """Summed losses of one length chunk on one device; every sum is divided by the whole minibatch's counts, so
    chunk losses (on any device) add up to the minibatch loss exactly."""
    a, args, batch = cx["a"], cx["args"], cx["batch"]
    n_rows, cnt_raw, cnt_s, cnt_aux = cx["n_rows"], cx["cnt_raw"], cx["cnt_s"], cx["cnt_aux"]
    ob = batch.tensors(part, dev)
    amp = getattr(args, "amp", "none")
    if amp != "none":
        with torch.autocast(device_type=str(dev).split(":")[0], dtype=getattr(torch, amp)):
            logits, value = mdl(ob, cards=cards)
        logits, value = logits.float(), value.float()
    else:
        logits, value = mdl(ob, cards=cards)
    O = logits.shape[1]
    valid = torch.isfinite(logits)
    logp = torch.log_softmax(logits, -1).masked_fill(~valid, 0)
    p = logp.exp() * valid
    act = torch.from_numpy(a["act"][part].astype(np.int64)).to(dev)
    lp = logp.gather(1, act[:, None]).squeeze(1)
    mraw = torch.from_numpy(cx["raw_rows"][part]).to(dev)
    ms = torch.from_numpy(cx["srch"][part]).to(dev)
    # PPO on raw rows
    old = torch.from_numpy(a["logp"][part]).to(dev)
    ratio = torch.exp(lp - old)
    A = torch.from_numpy(cx["adv"][part]).to(dev)
    pi = -torch.min(ratio * A, ratio.clamp(1 - args.clip, 1 + args.clip) * A)
    pi_sum = (pi * mraw).sum()
    loss = pi_sum / cnt_raw
    # search targets on searched rows
    ce_sum = torch.zeros((), device=dev)
    if cx["srch"][part].any():  # host-side check: no device sync
        tg = torch.from_numpy(padded(a, "tgt", batch.opt_off, part, O)).to(dev)
        keep = (tg < 0) & valid
        pd = p.detach()
        mass = 1 - (pd * keep).sum(1, keepdim=True)
        target = torch.where(keep, pd, tg.clamp(min=0) * mass)
        ce = -(target * logp).sum(1)
        ce_sum = (ce * ms).sum()
        loss = loss + args.search_w * ce_sum / cnt_s
    v_sum = ((value - torch.from_numpy(cx["vt"][part]).to(dev)) ** 2).sum()
    ent_row = -(p * logp).sum(1)
    ent_sum = ent_row.sum()
    kind = torch.from_numpy(cx["kind"][part]).to(dev)
    alpha = torch.from_numpy(cx["alpha"][cx["kind"][part]]).to(dev)  # = args.ent on every row unless --ent-floor
    loss = loss + (args.vf * v_sum - (alpha * ent_row).sum()) / n_rows
    rk_sum = torch.zeros((), device=dev)
    ref = cx["ref"]
    if ref is not None and args.ref_beta > 0:
        with torch.no_grad():
            rl, _ = ref(ob)
            rlogp = torch.log_softmax(rl, -1).masked_fill(~valid, 0)
        rk_sum = (p * (logp - rlogp)).sum()
        loss = loss + args.ref_beta * rk_sum / n_rows
    ac_sum = ah_sum = torch.zeros((), device=dev)
    aux = cx["aux"]
    if aux is not None and args.aux > 0:
        cl, hl = aux()
        ycol = torch.from_numpy(cx["deck_main"][a["opp_deck"][part]]).to(dev)
        ac_sum = nn.functional.cross_entropy(cl, ycol, reduction="sum")
        hand = torch.from_numpy(a["opp_hand"][part].astype(np.int64)).to(dev)
        has = (hand > 0).any(1)
        if has.any():
            ah_sum = hand_loss(hl[has], hand[has]) * has.sum()
        loss = loss + args.aux * (ac_sum / n_rows + ah_sum / cnt_aux)
    with torch.no_grad():  # kept on the device; read once per minibatch (each .item() stalls the GPU queue)
        st = torch.stack([((old - lp) * mraw).sum(), pi_sum / cnt_raw, ce_sum / cnt_s, v_sum / n_rows,
                          ent_sum / n_rows, rk_sum / n_rows, ac_sum / n_rows, ah_sum / cnt_aux,
                          (((ratio - 1).abs() > args.clip) & mraw).sum() / cnt_raw]).float()
        st = torch.cat([st, torch.zeros(NK, device=dev).index_add_(0, kind, ent_row.detach().float())])
    return loss, st


class CpuTwin:
    """A CPU copy of the model that trains a share of each minibatch in its own thread while the GPU trains the rest
    (exp 076). Its gradients are added to the GPU model's before the one optimizer step, then the new weights are
    copied back, so the result is the same update as training the whole minibatch on one device."""

    def __init__(self, model, threads):
        import copy
        self.m = copy.deepcopy(model).to("cpu")
        self.threads = threads
        self.gp = list(model.parameters())
        self.cp = list(self.m.parameters())

    def pull(self, model):
        with torch.no_grad():
            for c, g in zip(self.cp, self.gp):
                c.copy_(g.detach().to("cpu"))

    def run(self, parts, cx, out):
        try:
            torch.set_num_threads(self.threads)
            for p in self.cp:
                p.grad = None
            self.m.train()
            self.m.clear_cache()
            cards = self.m.cards()
            loss = torch.zeros(())
            sts = torch.zeros(NSTAT)
            for part in parts:
                l, st = _part_loss(self.m, cards, part, "cpu", cx)
                loss = loss + l
                sts = sts + st
            loss.backward()
            out["sts"] = sts
        except Exception as ex:  # re-raised by the caller
            out["error"] = ex

    def add_grads(self, dev):
        for c, g in zip(self.cp, self.gp):
            if c.grad is not None:
                cg = c.grad.to(dev)
                g.grad = cg if g.grad is None else g.grad + cg


def update(model, aux, ref, opt, batch, adv, ret, deck_main, args, dev, twin=None, alpha=None):
    a = batch.a
    n = batch.n
    model.train()
    model.clear_cache()
    rec = a["rec"].astype(np.int64)
    raw_rows = rec == 2
    if args.adv_norm and raw_rows.any():
        m, s = adv[raw_rows].mean(), adv[raw_rows].std() + 1e-8
        adv = (adv - m) / s
    vt = ret.copy()
    srch = rec == 1
    if args.value_blend > 0 and srch.any():
        q = 2 * a["rootq"][srch].astype(np.float32) - 1
        vt[srch] = (1 - args.value_blend) * ret[srch] + args.value_blend * q
    if twin is not None and (aux is not None or ref is not None):
        raise ValueError("the CPU twin trains plain PPO / search targets only (no aux outputs, no reference pull)")
    st = {k: 0.0 for k in ("pi_loss", "ce", "v_loss", "entropy", "kl", "ref_kl", "aux_col", "aux_hand", "clip")}
    nmb = 0
    stop = False
    kind_all = np.minimum(a["glo_i"][:, 0].astype(np.int64), NK - 1)
    if alpha is None:
        alpha = np.full(NK, args.ent, np.float32)
    ent_k, cnt_k = np.zeros(NK), np.zeros(NK)
    params = list(model.parameters()) + (list(aux.parameters()) if aux is not None else [])
    cpu_share = getattr(args, "cpu_share", 0.0) if twin is not None else 0.0
    if twin is not None:
        twin.pull(model)
    for epoch in range(args.epochs):
        perm = np.random.permutation(n)
        kls = []
        for s0 in range(0, n, args.minibatch):
            rows = perm[s0:s0 + args.minibatch]
            if len(rows) < 32:
                continue
            cx = {"a": a, "args": args, "batch": batch, "adv": adv, "vt": vt, "raw_rows": raw_rows, "srch": srch,
                  "ref": ref, "aux": aux, "deck_main": deck_main, "n_rows": len(rows),
                  "kind": kind_all, "alpha": alpha.astype(np.float32),
                  "cnt_raw": max(int(raw_rows[rows].sum()), 1), "cnt_s": max(int(srch[rows].sum()), 1),
                  "cnt_aux": max(int((a["opp_hand"][rows] > 0).any(1).sum()), 1) if aux is not None else 1}
            cnt_k += np.bincount(kind_all[rows], minlength=NK)
            # the CPU's share: every k-th row of the length order, so both devices see the same length mix
            n_cpu = int(round(len(rows) * cpu_share))
            if n_cpu >= 32:
                take = np.zeros(len(rows), bool)
                take[np.linspace(0, len(rows) - 1, n_cpu).round().astype(int)] = True
                cpu_rows, rows = rows[take], rows[~take]
            else:
                cpu_rows = rows[:0]
            rows = rows[np.argsort(a["ntok"][rows], kind="stable")]
            opt.zero_grad(set_to_none=True)
            out, th = {}, None
            if len(cpu_rows):
                cpu_rows = cpu_rows[np.argsort(a["ntok"][cpu_rows], kind="stable")]
                cparts = [p for p in np.array_split(cpu_rows, max(1, min(args.len_chunks, len(cpu_rows)))) if len(p)]
                import threading as _th
                th = _th.Thread(target=twin.run, args=(cparts, cx, out), daemon=True)
                th.start()
            cards = model.cards()
            sts = torch.zeros(NSTAT, device=dev)
            loss_mb = torch.zeros((), device=dev)
            for part in np.array_split(rows, max(1, min(args.len_chunks, len(rows)))):
                if len(part) == 0:
                    continue
                loss, pst = _part_loss(model, cards, part, dev, cx)
                loss_mb = loss_mb + loss
                sts = sts + pst
            loss_mb.backward()  # one pass: the chunks share the card encoder's graph
            if th is not None:
                th.join()
                if "error" in out:
                    raise out["error"]
                twin.add_grads(dev)
            torch.nn.utils.clip_grad_norm_(params, args.grad_clip)
            opt.step()
            if twin is not None:
                twin.pull(model)
            sv = sts.cpu().numpy()  # the one device sync of the minibatch
            if th is not None:
                sv = sv + out["sts"].numpy()
            ent_k += sv[len(STAT_KEYS):]
            tot = dict(zip(STAT_KEYS, sv.tolist()))
            kl = tot.pop("kl_raw") / cx["cnt_raw"]
            tot["kl"] = kl
            kls.append(kl)
            for k in st:
                st[k] += tot[k]
            nmb += 1
        if kls and np.mean(kls) > args.target_kl:
            stop = True
            break
    out = {k: v / max(nmb, 1) for k, v in st.items()}
    out["epochs_done"], out["kl_stop"] = epoch + 1, stop
    out["ent_kind_raw"] = np.where(cnt_k > 0, ent_k / np.maximum(cnt_k, 1), np.nan)
    if str(dev).startswith("mps"):
        torch.mps.empty_cache()
    model.eval()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--init", default=str(ROOT / "organic/runs/055-wide/final.pt"))
    ap.add_argument("--init-go", default=str(ROOT / "organic/runs/069-speed/a3.orgw"),
                    help="the init model's Go export (the first past copy)")
    ap.add_argument("--deck-pool", default=str(POOL_TSV))
    ap.add_argument("--games", type=int, default=1000, help="finished games per update")
    ap.add_argument("--slots", type=int, default=256, help="games in flight (all envs)")
    ap.add_argument("--seed", type=int, default=1)
    # PPO (055's settings)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--minibatch", type=int, default=2048)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--vf", type=float, default=0.5)
    ap.add_argument("--ent", type=float, default=0.01)
    ap.add_argument("--lam", type=float, default=0.95)
    ap.add_argument("--target-kl", type=float, default=0.03)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--len-chunks", type=int, default=8, help="length chunks per minibatch (076: 8 is ~12%% faster than 4)")
    ap.add_argument("--adv-norm", type=int, default=1)
    # additions
    ap.add_argument("--playout", type=int, default=0, help="play-outs per candidate on searched decisions (0: off)")
    ap.add_argument("--playout-frac", type=float, default=0.25)
    ap.add_argument("--playout-rows", type=int, default=16)
    ap.add_argument("--playout-workers", type=int, default=1)
    ap.add_argument("--tau", type=float, default=0.02, help="play-out choice temperature (the crowned bot's)")
    ap.add_argument("--target-tau", type=float, default=0.05, help="temperature of the search's policy target")
    ap.add_argument("--search-w", type=float, default=1.0)
    ap.add_argument("--value-blend", type=float, default=0.0)
    ap.add_argument("--belief", type=int, default=28366)
    ap.add_argument("--pool-share", type=float, default=0.0)
    ap.add_argument("--snap-every", type=int, default=10,
                    help="updates between past copies added to the pool (0: never; with --pool-share 1 every game is "
                         "against --init-go, frozen: the hunter of exp 077)")
    ap.add_argument("--ref-beta", type=float, default=0.0)
    ap.add_argument("--ref-every", type=int, default=50)
    ap.add_argument("--aux", type=float, default=0.0)
    ap.add_argument("--explore-mull", type=float, default=0.0,
                    help="exp 080: share of model 0's mulligan decisions drawn uniformly in training games (needs "
                    "liborganic-078 or later); the row keeps the policy's own log-prob")
    ap.add_argument("--ent-floor", type=float, default=0.0,
                    help="exp 080 refresh: per decision kind, keep mean entropy >= f x mean log(options) by raising "
                    "that kind's entropy weight (0: off, plain loss)")
    ap.add_argument("--ent-max", type=float, default=0.3, help="largest per-kind entropy weight")
    ap.add_argument("--ent-rate", type=float, default=0.5, help="step of the per-kind weight's log per update")
    ap.add_argument("--ent-min-rows", type=int, default=200, help="rows of a kind needed to adjust its weight")
    ap.add_argument("--cpu-share", type=float, default=0.0,
                    help="share of each minibatch trained on a CPU copy in parallel (076: ~4%% faster; memory-bound)")
    ap.add_argument("--cpu-threads", type=int, default=4)
    ap.add_argument("--eval-threads", type=int, default=4, help="torch threads of the background eval")
    # devices, evals, stops
    ap.add_argument("--train-device", default="mps")
    ap.add_argument("--threads", type=int, default=2, help="torch threads")
    ap.add_argument("--go-threads", type=int, default=1)
    ap.add_argument("--eval-every", type=int, default=10)
    ap.add_argument("--eval-pairs", type=int, default=100)
    ap.add_argument("--eval-seed", type=int, default=777)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--cpu-hours", type=float, default=26.0)
    ap.add_argument("--updates", type=int, default=10**9)
    ap.add_argument("--plateau", type=int, default=8)
    ap.add_argument("--plateau-window", type=int, default=5)
    ap.add_argument("--plateau-delta", type=float, default=0.01)
    args = ap.parse_args()

    if not go_ok():
        sys.exit("liborganic has no Go network (build gorge-organic after 069)")
    run = Path(args.run)
    (run / "ckpt").mkdir(parents=True, exist_ok=True)
    (run / "go").mkdir(exist_ok=True)
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    dev = args.train_device

    pool = Path(args.deck_pool)
    prow = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    decks = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "train"]
    eval_decks = [pool.parent / "decks" / f"{r[0]}.json" for r in prow if r[1] == "eval"]

    probe = Env(decks[:2], batch=1)
    spec, tables = probe.spec, probe.cards()
    n_pool = len(spec["names"])
    col = probe.pool_colours(n_pool).astype(np.int64)
    probe.close()

    ck = torch.load(args.init, map_location=dev, weights_only=False)
    cfg = ModelConfig(**ck["cfg"])
    model = Model(spec, tables, cfg).to(dev)
    model.load_state_dict(ck["state"])
    model.eval()
    aux = None
    deck_main = None
    if args.aux > 0:
        aux = Aux(model, n_pool + 1).to(dev)
        cache = run.parent / "deck_main_train.npy"
        if cache.exists():
            deck_main = np.load(cache)
        else:
            D = deck_counts({"decks": [str(d) for d in decks]}, spec["names"])
            land = np.concatenate([[False], tables["card_f"][:, 0] > 0])
            deck_main = main_colours(D, col, land)
            np.save(cache, deck_main)
    opt = torch.optim.Adam(list(model.parameters()) + (list(aux.parameters()) if aux is not None else []),
                           lr=args.lr, eps=1e-5)
    if ck.get("extra", {}).get("opt"):
        # the init's optimizer state covers the model's parameters (first group); aux starts fresh
        sd = ck["extra"]["opt"]
        if aux is None:
            opt.load_state_dict(sd)
        else:
            own = opt.state_dict()
            n_model = len(list(model.parameters()))
            own["state"] = {k: v for k, v in sd["state"].items() if int(k) < n_model}
            opt.load_state_dict(own)
        for g in opt.param_groups:
            g["lr"] = args.lr
    ref = None
    if args.ref_beta > 0:
        ref = Model(spec, tables, cfg).to(dev)
        ref.load_state_dict(model.state_dict())
        ref.eval()
    a3_cpu = Model(spec, tables, cfg)
    a3_cpu.load_state_dict({k: v.cpu() for k, v in ck["state"].items()})
    a3_cpu.eval()
    a3_cpu.set_cache()

    twin = CpuTwin(model, args.cpu_threads) if args.cpu_share > 0 else None
    learner_go = run / "go" / "learner.orgw"
    export(model, learner_go)
    snaps = [str(args.init_go)]

    # envs: self-play (model 0 both seats) and, with a pool share, past copies (model 1 opposite the learner)
    G = args.slots
    R = args.playout_rows if args.playout > 0 else 0
    def make_env(games, split, seed):
        extra = {"search": True, "record": True, "go_net": [str(learner_go), snaps[0]], "go_threads": args.go_threads,
                 "split_seats": split}
        if args.explore_mull > 0:
            extra["explore_mull"] = args.explore_mull  # exp 080: training-only exploration of mulligan decisions
        if args.playout > 0:
            extra.update(playout=args.playout, playout_rows=R, playout_turns=2, playout_depth=40,
                         playout_tau=args.tau, playout_target_tau=args.target_tau, playout_cap=16,
                         playout_frac=args.playout_frac, playout_workers=args.playout_workers,
                         opp_belief=args.belief, opp_belief_pool=str(POOL_TSV))
        env = Env(decks, batch=games * (1 + R), seed=seed, opp=OPP_SELF, extra=extra)
        env.bind_search()
        env.bind_record()
        env.bind_record_act()
        if args.aux > 0:
            env.bind_peek()
        return env

    g_pool = int(round(G * args.pool_share))
    g_self = G - g_pool
    cap_self = max(1, int(round(args.games * (1 - args.pool_share)))) if g_self else 0
    cols = [Collector("self", make_env(g_self, False, args.seed), 0, cap_self, args.aux > 0)] if g_self else []
    if g_pool:
        cols.append(Collector("pool", make_env(g_pool, True, args.seed + 1), 1 << 40, args.games - cap_self,
                              args.aux > 0))
    for c in cols:
        c.start()

    eval_deals = paired_deals(args.eval_pairs, len(eval_decks), args.eval_seed, None)
    meta = {"args": vars(args), "n_decks": len(decks), "deck_pool": args.deck_pool,  # run_decks / h2h.py read these
            "eval_decks": [str(d) for d in eval_decks], "model": cfg.__dict__,
            "params": sum(p.numel() for p in model.parameters()), "slots": {"self": g_self, "pool": g_pool}}
    (run / "config.json").write_text(json.dumps(meta, indent=1, default=str))
    log = open(run / "log.jsonl", "a")
    print(json.dumps({k: v for k, v in meta.items() if k != "eval_decks"}, default=str), flush=True)

    evq = EvalWorker(lambda: Model(spec, tables, cfg), a3_cpu, eval_decks, eval_deals, args.eval_threads)
    t0, c0 = time.time(), cpu_seconds()
    total_games = total_rows = total_srch = 0
    evals, best, since_best = [], -1.0, 0
    alpha = np.full(NK, args.ent, np.float32)
    for upd in range(args.updates):
        ta = time.time()
        while sum(c.finished() for c in cols) < args.games:
            for c in cols:
                if c.error:
                    raise c.error
            time.sleep(0.05)
        parts, results, per = [], {}, {}
        for c in cols:
            b, res = c.take()
            results.update(res)
            per[c.name] = len(res)
            if b is not None:
                parts.append(b.a)
        a = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
        batch = Batch(a)
        tb = time.time()
        adv, ret = gae(a, results, args.lam)
        st = update(model, aux, ref, opt, batch, adv, ret, deck_main, args, dev, twin, alpha)
        # per-kind entropy (always logged, descriptive) and, with --ent-floor, the per-kind weight's adjustment
        ent_kind = st.pop("ent_kind_raw")
        kind_all = np.minimum(a["glo_i"][:, 0].astype(np.int64), NK - 1)
        logn = np.log(np.maximum(a["nopt"].astype(np.float64), 1))
        ek, fk, ak, nk = {}, {}, {}, {}
        for k in range(NK):
            m = kind_all == k
            if not m.any():
                continue
            name = KINDS[k] if k < len(KINDS) else str(k)
            ek[name], nk[name] = round(float(ent_kind[k]), 4), int(m.sum())
            if args.ent_floor > 0:
                T = args.ent_floor * float(logn[m].mean())
                fk[name] = round(T, 4)
                if m.sum() >= args.ent_min_rows and T > 0 and np.isfinite(ent_kind[k]):
                    step = float(np.clip(args.ent_rate * (T - ent_kind[k]) / T, -0.5, 0.5))
                    alpha[k] = float(np.clip(alpha[k] * np.exp(step), args.ent, args.ent_max))
                ak[name] = round(float(alpha[k]), 4)
        export(model, learner_go)
        for c in cols:
            c.swap(0, learner_go)
        if g_pool:
            if args.snap_every > 0 and upd % args.snap_every == args.snap_every - 1:
                snaps.append(export(model, run / "go" / f"snap_u{upd:05d}.orgw"))
            cols[-1].swap(1, random.choice(snaps))
        if ref is not None and upd % args.ref_every == args.ref_every - 1:
            ref.load_state_dict(model.state_dict())
        tc = time.time()
        srch = a["rec"] == 1
        total_games += len(results)
        total_rows += batch.n
        total_srch += int(srch.sum())
        nat = [r for r in results.values() if r[1] == END_NATURAL]
        row = {"update": upd, "games": total_games, "rows_total": total_rows, "searched_total": total_srch,
               "wall_h": (tc - t0) / 3600, "cpu_h": (cpu_seconds() - c0) / 3600, "wait_s": tb - ta,
               "train_s": tc - tb, "rows": batch.n, "searched": int(srch.sum()), "games_by_env": per,
               "turns": float(np.mean([r[2] for r in results.values()])) if results else 0.0,
               "unfinished": 1 - len(nat) / max(len(results), 1),
               "land_drop": float(np.nanmean([c.lands.rate() for c in cols])),
               "ret_mean": float(ret.mean()), "adv_abs": float(np.abs(adv).mean()),
               "rootq_mean": float(a["rootq"][srch].mean()) if srch.any() else float("nan"),
               "ev": float(1 - np.var(ret - a["value"]) / max(np.var(ret), 1e-9)), **st,
               "ent_kind": ek, "rows_kind": nk}
        if args.ent_floor > 0:
            row["ent_floor_kind"], row["alpha_kind"] = fk, ak
        # exp 080: mulligan decisions in this update's rows and how many were mulligans (descriptive; exploration check)
        mr = np.nonzero(a["glo_i"][:, 0] == 8)[0]
        if len(mr):
            off = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])[:-1]
            row["mull_rows"] = int(len(mr))
            row["mull_taken"] = int((a["opt_i"][off[mr] + a["act"][mr].astype(np.int64), 0] == 11).sum())
        if srch.any():
            # how far the search's target moves from the played-model policy: share of searched rows whose target's
            # top option is not the move a raw sample would most likely pick (approximated by the target's mode vs
            # the move played) is not observable here; report the target's entropy instead
            off = batch.opt_off
            ent = []
            for r in np.nonzero(srch)[0][:2000]:
                t = a["tgt"][off[r]:off[r + 1]].astype(np.float64)
                t = t[t > 0]
                ent.append(float(-(t * np.log(t)).sum()))
            row["target_entropy"] = float(np.mean(ent))
        if upd % args.eval_every == 0:
            extra = {"update": upd, "games": total_games, "opt": opt.state_dict(), "alpha_kind": alpha.tolist()}
            if aux is not None:
                extra["aux"] = aux.state_dict()
            save(model, run / "ckpt" / f"u{upd:05d}.pt", extra)
            evq.submit(upd, {k: v.detach().cpu().clone() for k, v in model.state_dict().items()})
        for eu, hh in evq.done():  # background evals that finished since the last update (they lag by a bit)
            row.setdefault("evals", []).append({"eval_update": eu, "vs_ref": hh["score"], "vs_ref_ci": hh["ci95"]})
            row.update({"vs_ref": hh["score"], "vs_ref_ci": hh["ci95"], "vs_ref_update": eu})
            evals.append(hh["score"])
            if len(evals) >= args.plateau_window:
                w = float(np.mean(evals[-args.plateau_window:]))
                row["window_vs_ref"] = w
                if w > best + args.plateau_delta:
                    best, since_best = w, 0
                else:
                    since_best += 1
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}), flush=True)
        (run / "status.json").write_text(json.dumps({"update": upd, "games": total_games, "best_window": best,
                                                     "since_best": since_best, "wall_h": row["wall_h"],
                                                     "cpu_h": row["cpu_h"]}))
        if since_best >= args.plateau:
            print("plateau stop", flush=True)
            break
        if (run / "STOP").exists():  # graceful early stop: finishes the update, saves final.pt
            print("stop file", flush=True)
            break
        if row["wall_h"] >= args.hours or row["cpu_h"] >= args.cpu_hours:
            print("budget stop", flush=True)
            break
    for c in cols:
        c.halt = True
    for eu, hh in evq.drain():
        log.write(json.dumps({"eval_update": eu, "vs_ref": hh["score"], "vs_ref_ci": hh["ci95"], "late": True}) + "\n")
    log.flush()
    extra = {"games": total_games, "opt": opt.state_dict(), "alpha_kind": alpha.tolist()}
    if aux is not None:
        extra["aux"] = aux.state_dict()
    save(model, run / "final.pt", extra)
    export(model, run / "final.orgw")
    os._exit(0)  # collector threads may sit inside a Go step


if __name__ == "__main__":
    main()
