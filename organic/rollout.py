"""Self-play rollouts with compact (ragged) storage, and evaluation against fixed opponents on fixed deals."""
from __future__ import annotations

import numpy as np
import torch

from env import Env, END_NATURAL, OPP_HBOT, OPP_RANDOM
from model import to_tensors

AK_PLAY_LAND = 1


OPT_RAGGED = ("opt_i", "opt_f", "tgt")  # per-option arrays, flattened with the rows' option offsets


class Store:
    """Ragged decision rows: tokens and options flattened with offsets; one row per decision."""

    KEYS = ["glo_f", "glo_i", "act", "logp", "value", "game", "seat", "ntok", "nopt"]

    def __init__(self):
        self.chunks = []  # dicts of arrays, one per env step

    def add(self, obs, idx, act, logp, value):
        ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
        T, O = int(ntok.max()), int(nopt.max())
        tm = np.arange(T)[None] < ntok[:, None]
        om = np.arange(O)[None] < nopt[:, None]
        self.chunks.append({
            "tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16), "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
            "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16), "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
            "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
            "act": act.astype(np.int16), "logp": logp.astype(np.float32), "value": value.astype(np.float32),
            "game": obs["game"][idx].copy(), "seat": obs["seat"][idx].astype(np.int8),
            "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16)})

    def build(self):
        """Concatenate chunks into one Batch."""
        return Batch({k: np.concatenate([c[k] for c in self.chunks]) for k in self.chunks[0]})


class Batch:
    def __init__(self, a: dict):
        self.a = a
        self.n = len(a["act"])
        self.tok_off = np.concatenate([[0], np.cumsum(a["ntok"].astype(np.int64))])
        self.opt_off = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])

    def select(self, keep):
        """A new Batch of the rows where keep is true."""
        a = self.a
        rows = np.nonzero(keep)[0]
        tok_idx = _ranges(self.tok_off[rows], a["ntok"][rows])
        opt_idx = _ranges(self.opt_off[rows], a["nopt"][rows])
        out = {k: a[k][rows] for k in a if k not in ("tok_f", "tok_i") + OPT_RAGGED}
        out.update(tok_f=a["tok_f"][tok_idx], tok_i=a["tok_i"][tok_idx])
        out.update({k: a[k][opt_idx] for k in OPT_RAGGED if k in a})
        b = Batch(out)
        for k, v in self.__dict__.items():
            if k.startswith("x_"):
                setattr(b, k, v[rows])
        return b

    def tensors(self, rows, device):
        """Padded tensors for rows (a minibatch)."""
        a = self.a
        ntok, nopt = a["ntok"][rows].astype(np.int64), a["nopt"][rows].astype(np.int64)
        # pad to fixed buckets so the GPU allocator sees few distinct shapes
        T = -(-int(ntok.max()) // 16) * 16
        O = -(-int(nopt.max()) // 8) * 8
        n = len(rows)
        tm = np.arange(T)[None] < ntok[:, None]
        om = np.arange(O)[None] < nopt[:, None]
        tok_idx = _ranges(self.tok_off[rows], ntok)
        opt_idx = _ranges(self.opt_off[rows], nopt)
        tf = np.zeros((n, T, a["tok_f"].shape[1]), np.float32)
        ti = np.zeros((n, T, a["tok_i"].shape[1]), np.int32)
        oi = np.zeros((n, O, a["opt_i"].shape[1]), np.int32)
        of = np.zeros((n, O, a["opt_f"].shape[1]), np.float32)
        tf[tm], ti[tm] = a["tok_f"][tok_idx], a["tok_i"][tok_idx]
        oi[om], of[om] = a["opt_i"][opt_idx], a["opt_f"][opt_idx]
        out = {"tok_f": tf, "tok_i": ti, "ntok": ntok.astype(np.int32), "glo_f": a["glo_f"][rows],
               "glo_i": a["glo_i"][rows].astype(np.int32), "opt_i": oi, "opt_f": of, "nopt": nopt.astype(np.int32)}
        bi, oj = np.nonzero(om)  # row-major, the same order as torch's nonzero on the device
        out["opt_bi"], out["opt_oj"] = bi.astype(np.int64), oj.astype(np.int64)
        return {k: torch.from_numpy(np.ascontiguousarray(v)).to(device) for k, v in out.items()}


def _ranges(starts, lens):
    lens = lens.astype(np.int64)
    if lens.sum() == 0:
        return np.zeros(0, np.int64)
    offs = np.repeat(starts - np.concatenate([[0], np.cumsum(lens)[:-1]]), lens)
    return offs + np.arange(lens.sum())


@torch.inference_mode()
def act(model, obs, device, greedy=False):
    """Choose for every active slot. Returns (idx, actions, logp, value)."""
    idx = np.nonzero(obs["active"])[0]
    if len(idx) == 0:
        return idx, np.zeros(0, np.int32), np.zeros(0, np.float32), np.zeros(0, np.float32)
    logits, value = model(to_tensors(obs, idx, device))
    logp_all = torch.log_softmax(logits.float(), -1)
    if greedy:
        a = logits.argmax(-1)
    else:
        a = torch.distributions.Categorical(logits=logp_all).sample()
    lp = logp_all.gather(1, a[:, None]).squeeze(1)
    return idx, a.cpu().numpy().astype(np.int32), lp.cpu().numpy(), value.float().cpu().numpy()


class SelfPlay:
    """Keeps an Env running across iterations; collect() returns finished games' rows with returns attached."""

    def __init__(self, env: Env, device):
        self.env, self.device = env, device
        self.obs = env.reset()
        self.pending = Store()
        self.results = {}  # game id -> (winner seat or -1, end code, turns)
        self.lands = LandDrops()

    def collect(self, model, games: int):
        env, B = self.env, self.env.B
        done = 0
        steps = 0
        acts = np.zeros(B, np.int32)
        while done < games:
            idx, a, lp, v = act(model, self.obs, self.device)
            if len(idx) == 0:
                break
            self.lands.see(self.obs, idx, a)
            self.pending.add(self.obs, idx, a, lp, v)
            acts[:] = 0
            acts[idx] = a
            self.obs = env.step(acts)
            steps += 1
            ended = np.nonzero(self.obs["end_game"] >= 0)[0]
            for i in ended:
                self.results[int(self.obs["end_game"][i])] = (int(self.obs["end_winner"][i]),
                                                              int(self.obs["end_code"][i]), int(self.obs["end_turns"][i]))
            done += len(ended)
        batch = self.pending.build()
        fin = np.array([g in self.results for g in batch.a["game"]])
        train = batch.select(fin)
        rest = batch.select(~fin)
        self.pending = Store()
        if rest.n:
            self.pending.chunks.append(rest.a)
        res = [self.results.pop(int(g)) for g in np.unique(train.a["game"])]
        return train, res, steps


class LandDrops:
    """Behaviour check: of the turns where a player could play a land, how often did they?"""

    def __init__(self):
        self.turns = {}  # (game, seat, turn) -> [could, did]

    def see(self, obs, idx, a):
        oi = obs["opt_i"]
        turn = np.rint(obs["glo_f"][idx, 0] * 20).astype(int)
        for j, i in enumerate(idx):
            kinds = oi[i, :obs["nopt"][i], 0]
            if (kinds == AK_PLAY_LAND).any():
                k = (int(obs["game"][i]), int(obs["seat"][i]), int(turn[j]))
                t = self.turns.setdefault(k, [1, 0])
                if kinds[a[j]] == AK_PLAY_LAND:
                    t[1] = 1

    def rate(self, reset=True):
        if not self.turns:
            return float("nan")
        r = sum(v[1] for v in self.turns.values()) / len(self.turns)
        if reset:
            self.turns = {}
        return r


def _all_scored(score, deals):
    """Every deal must have reported its end; a missing one used to count silently as a draw (054 check1s2)."""
    missing = [i for i in range(len(deals)) if i not in score]
    if missing:
        raise RuntimeError(f"{len(missing)} of {len(deals)} deals reported no end (first: {missing[:5]})")


def evaluate(model, decks, deals, opp, device, batch=256, greedy=False, pairs_of=None, behaviour=False, extra=None):
    """Play fixed deals against a built-in opponent; deals are (a, b, seed, learner seat).
    Returns the model's score (win 1, draw/stall 0.5, loss 0), per-pair scores and the land-drop rate."""
    env = Env(decks, batch=batch, opp=opp, deals=deals, mulligans=2, extra=extra)
    obs = env.reset()
    score = {}
    lands = LandDrops()
    beh = Behaviour(env.spec, env.cards()) if behaviour else None
    acts = np.zeros(batch, np.int32)
    while True:
        idx, a, _, _ = act(model, obs, device, greedy=greedy)
        if len(idx) == 0 and not obs["active"].any():
            break
        lands.see(obs, idx, a)
        if beh is not None:
            beh.see(obs, idx, a)
        acts[:] = 0
        acts[idx] = a
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
    env_stats = env.stats()
    env.close()
    _all_scored(score, deals)
    s = np.array([score.get(i, 0.5) for i in range(len(deals))])
    pair = s.reshape(-1, 2).mean(1) if len(s) % 2 == 0 else s
    m = pair.mean()
    ci = 1.96 * pair.std(ddof=1) / np.sqrt(len(pair)) if len(pair) > 1 else float("nan")
    out = {"score": float(m), "ci95": float(ci), "games": len(score), "land_drop": lands.rate()}
    if beh is not None:
        out["behaviour"] = beh.report()
    out["env_stats"] = env_stats
    out["breakdown"] = [int((pair == 1).sum()), int(((pair > 0) & (pair < 1)).sum()), int((pair == 0).sum())]  # sweep, split, loss
    return out


@torch.no_grad()
def answer_search(env, models, obs, device):
    """Fill env.sbuf for every active row from models[model id]. Returns the number of rows evaluated."""
    idx = np.nonzero(obs["active"])[0]
    sb = env.sbuf
    for m in (0, 1):
        rows = idx[sb["model"][idx] == m]
        if len(rows) == 0:
            continue
        logits, value = models[m](to_tensors(obs, rows, device))
        lg = torch.nan_to_num(logits.float(), neginf=-30.0).clamp(min=-30.0).cpu().numpy()
        w = min(lg.shape[1], sb["logits"].shape[1])
        sb["logits"][rows, :w] = lg[:, :w]
        sb["value"][rows] = value.float().cpu().numpy()
    return len(idx)


def evaluate_search(models, decks, deals, opp, device, batch=128, extra=None):
    """Play fixed deals in search mode (extra carries sims, opp_model_sims, opp_belief, ...): models[0] plays the
    deal's learner seat, models[1] the other seat when opp is OPP_SELF. Returns the learner's paired score."""
    cfg = {"search": True}
    cfg.update(extra or {})
    env = Env(decks, batch=batch, opp=opp, deals=deals, mulligans=2, extra=cfg)
    env.bind_search()
    obs = env.search_reset()
    score, evals, steps = {}, 0, 0
    while True:
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        for i in ends:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
        if not obs["active"].any() and len(ends) == 0:
            break
        evals += answer_search(env, models, obs, device)
        steps += 1
        obs = env.search_step()
    st = env.stats()
    env.close()
    _all_scored(score, deals)
    sc = np.array([score.get(i, 0.5) for i in range(len(deals))])
    pair = sc.reshape(-1, 2).mean(1)
    ci = 1.96 * pair.std(ddof=1) / np.sqrt(len(pair)) if len(pair) > 1 else float("nan")
    return {"score": float(pair.mean()), "ci95": float(ci), "games": len(score),
            "breakdown": [int((pair == 1).sum()), int(((pair > 0) & (pair < 1)).sum()), int((pair == 0).sum())],
            "model_evals": evals, "steps": steps, "env_stats": st}


def paired_deals(n_pairs, n_decks, seed, pairs=None):
    """n_pairs seat-swapped deals: the same decks and seed with the model in seat 0, then in seat 1."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n_pairs):
        if pairs:
            a, b = pairs[rng.integers(len(pairs))]
        else:
            a, b = rng.integers(n_decks), rng.integers(n_decks)
        s = int(rng.integers(1, 2**62))
        out += [(int(a), int(b), s, 0), (int(a), int(b), s, 1)]
    return out


__all__ = ["Store", "Batch", "SelfPlay", "evaluate", "paired_deals", "act", "OPP_HBOT", "OPP_RANDOM"]


def head_to_head(model_a, model_b, decks, deals, device, batch=256, greedy=False):
    """Model A vs model B on fixed deals (a, b, seed, seat of A). Returns A's paired score and its breakdown
    (per pair of seat-swapped deals: sweep = A won both, split, loss = B won both)."""
    from env import OPP_SELF
    env = Env(decks, batch=batch, opp=OPP_SELF, deals=deals, mulligans=2)
    seat_a = np.array([d[3] for d in deals])
    obs = env.reset()
    score = {}
    acts = np.zeros(batch, np.int32)
    while obs["active"].any():
        idx = np.nonzero(obs["active"])[0]
        is_a = obs["seat"][idx] == seat_a[obs["deal"][idx]]
        acts[:] = 0
        for model, rows in ((model_a, idx[is_a]), (model_b, idx[~is_a])):
            if len(rows):
                sub = {k: v for k, v in obs.items()}
                mask = np.zeros(batch, np.int32)
                mask[rows] = 1
                sub["active"] = mask
                r, a, _, _ = act(model, sub, device, greedy=greedy)
                acts[r] = a
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
    env.close()
    _all_scored(score, deals)
    s = np.array([score.get(i, 0.5) for i in range(len(deals))]).reshape(-1, 2)
    pair = s.mean(1)
    return {"score": float(pair.mean()), "ci95": float(1.96 * pair.std(ddof=1) / np.sqrt(len(pair))),
            "sweep": int((pair == 1).sum()), "split": int((pair == 0.5).sum()), "loss": int((pair == 0).sum()),
            "pairs": len(pair)}


class Behaviour:
    """Behaviour checks on the model's own decisions (measurement only; nothing here feeds training).

    - etb_hold: for creatures whose enters trigger removes an opponent's permanent, how often it casts one when the
      opponent has a creature vs when the opponent has none (holding it for a target shows as a lower second rate).
    - removal_aim: when a removal effect picks among opponent creatures, how often it hits the most powerful one,
      against the rate a random pick would.
    - curve: of its own turns 1-6 with a castable spell in hand, how often it cast at least one.
    """

    def __init__(self, spec, tables):
        c, ops = tables, spec["ops"]
        rem = np.isin(c["ins_i"][..., 0], list(ops.values())) & np.isin(c["ins_i"][..., 1], [2, 3, 4])  # targets 0-2
        not_mine = c["ab_i"][..., 5] != 2                                                                   # CtrlYou+1
        kinds, trigs = spec["kinds"], spec["trigs"]
        creature = c["card_f"][:, 1] > 0
        spell = (c["ab_i"][..., 0] == kinds["Spell"]) & not_mine
        etb = (c["ab_i"][..., 0] == kinds["Triggered"]) & (c["ab_i"][..., 1] == trigs["ETB"]) & not_mine
        # pool id + 1 = token card id
        self.etb = np.concatenate([[False], (rem.any(-1) & etb).any(1) & creature])
        self.removal = np.concatenate([[False], (rem.any(-1) & spell).any(1) & ~creature]) | self.etb
        self.creature = np.concatenate([[False], creature])
        self.names = ["-"] + spec["names"]
        self.etb_cast = {True: [0, 0], False: [0, 0]}  # opp has creature -> [chances, casts]
        self.aim = [0, 0, 0.0]                          # choices, hit the most powerful, random expectation
        self.turns = {}

    def see(self, obs, idx, a):
        for j, i in enumerate(idx):
            n = obs["nopt"][i]
            oi = obs["opt_i"][i, :n]
            ti = obs["tok_i"][i, :obs["ntok"][i]]
            tf = obs["tok_f"][i, :obs["ntok"][i]]
            cid = ti[:, 0]
            opp_cre = (ti[:, 1] == 2) & (ti[:, 2] == 1) & self.creature[cid]
            kinds = oi[:, 0]
            src_card = np.where(oi[:, 1] > 0, cid[np.maximum(oi[:, 1] - 1, 0)], 0)
            chosen = a[j]
            # ETB removal: cast it or not, by whether the opponent has a creature
            etb_opts = (kinds == 2) & self.etb[src_card]
            if etb_opts.any():
                t = self.etb_cast[bool(opp_cre.any())]
                t[0] += 1
                t[1] += int(etb_opts[chosen])
            # removal aim
            gi = obs["glo_i"][i]
            if gi[0] == 4 and self.removal[gi[3]]:
                tgt = np.where(oi[:, 2] > 0, oi[:, 2] - 1, -1)
                cand = (kinds == 7) & (tgt >= 0)
                cand[cand] &= opp_cre[tgt[cand]]
                if cand.sum() >= 2 and cand[chosen]:
                    pw = np.full(n, -99.0)
                    pw[cand] = tf[tgt[cand], 19]
                    self.aim[0] += 1
                    self.aim[1] += int(pw[chosen] >= pw.max() - 1e-6)
                    self.aim[2] += (pw >= pw.max() - 1e-6).sum() / cand.sum()
            # curve: own turn, castable spell from hand
            if obs["glo_f"][i, 1] == 1:
                turn = int(round(obs["glo_f"][i, 0] * 20))
                hand_cast = (kinds == 2) & (oi[:, 1] > 0)
                hand_cast[hand_cast] &= ti[oi[hand_cast, 1] - 1, 1] == 1
                if hand_cast.any() and turn <= 12:
                    k = (int(obs["game"][i]), int(obs["seat"][i]), turn)
                    t = self.turns.setdefault(k, [0])
                    t[0] |= int(hand_cast[chosen])

    def report(self):
        y, n = self.etb_cast[True], self.etb_cast[False]
        return {"etb_cast_with_target": y[1] / max(y[0], 1), "etb_cast_no_target": n[1] / max(n[0], 1),
                "etb_chances": [y[0], n[0]],
                "aim_best": self.aim[1] / max(self.aim[0], 1), "aim_random": self.aim[2] / max(self.aim[0], 1),
                "aim_choices": self.aim[0],
                "curve_cast_turns": float(np.mean([v[0] for v in self.turns.values()])) if self.turns else float("nan"),
                "etb_cards": [self.names[k] for k in np.nonzero(self.etb)[0]]}
