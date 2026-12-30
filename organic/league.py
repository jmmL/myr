"""Training against a mix of opponents (backlog: "train a4 against other opponents, not only itself").

  --opp-mix "self:0.6,ckpt:organic/runs/055-wide/final.pt:0.2,hbot:0.1,g011:0:0.1"

Entries (weights are shares of the games in flight and of the finished games per update; they are normalised):
  self:W             the learner plays both seats (as before)
  ckpt:PATH:W        a frozen organic checkpoint plays one seat (by game id parity), the learner the other; only the
                     learner's rows are trained on. Older a-line copies, or an exploiter of a3.
  hbot:W / random:W  dirac's built-in heuristic / random seat (Go plays it; only the learner's rows exist)
  g011:SIMS:W        g011 (.dzgw) through dirac/search at SIMS (0: raw policy; 100 costs ~2.9 CPU-s/game vs ~0.04)

One Env per entry. Game ids are offset per entry so GAE and results never mix games across entries.
Nothing here decides moves for the learner: opponents only supply games, as self-play does.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from env import Env, OPP_HBOT, OPP_NET, OPP_RANDOM, OPP_SELF
from rollout import Batch, LandDrops, Store, act

ROOT = Path(__file__).resolve().parent.parent
G011 = ROOT / "runs/gym/baseline-3h/gens/g011/model.dzgw"
BELIEF_POOL = ROOT / "draft-zero/data/gorge/pool.tsv"
GAME_OFFSET = 10 ** 12  # per entry; game ids within one Env stay far below this


def parse_mix(spec: str):
    out = []
    for part in spec.split(","):
        f = part.strip().split(":")
        kind = f[0]
        if kind in ("self", "hbot", "random"):
            out.append({"kind": kind, "w": float(f[1])})
        elif kind == "ckpt":
            out.append({"kind": kind, "path": ":".join(f[1:-1]), "w": float(f[-1])})
        elif kind == "g011":
            out.append({"kind": kind, "sims": int(f[1]), "w": float(f[2])})
        else:
            raise ValueError(f"--opp-mix: unknown opponent '{kind}' in '{part}'")
    tot = sum(e["w"] for e in out)
    if tot <= 0:
        raise ValueError("--opp-mix: weights sum to 0")
    for e in out:
        e["w"] /= tot
    return [e for e in out if e["w"] > 0]


def label(e):
    return {"self": "self", "hbot": "hbot", "random": "random"}.get(e["kind"]) or (
        f"g011@{e['sims']}" if e["kind"] == "g011" else f"ckpt:{Path(e['path']).parent.name}/{Path(e['path']).name}")


class Slot:
    """One opponent entry: its Env and its in-progress rows. A frozen model, if any, plays seat (game id % 2)."""

    def __init__(self, env: Env, device, opp_model=None):
        self.env, self.device, self.opp = env, device, opp_model
        self.obs = env.reset()
        self.pending = Store()
        self.results = {}
        self.lands = LandDrops()

    def collect(self, model, games: int):
        env, B = self.env, self.env.B
        done = steps = 0
        acts = np.zeros(B, np.int32)
        while done < games:
            obs = self.obs
            idx = np.nonzero(obs["active"])[0]
            if len(idx) == 0:
                break
            acts[:] = 0
            if self.opp is None:
                idx, a, lp, v = act(model, obs, self.device)
                self.lands.see(obs, idx, a)
                self.pending.add(obs, idx, a, lp, v)
                acts[idx] = a
            else:
                frozen = obs["seat"][idx] == (obs["game"][idx] % 2)
                for m, rows, learn in ((model, idx[~frozen], True), (self.opp, idx[frozen], False)):
                    if len(rows) == 0:
                        continue
                    sub = dict(obs)
                    mask = np.zeros(B, np.int32)
                    mask[rows] = 1
                    sub["active"] = mask
                    r, a, lp, v = act(m, sub, self.device)
                    acts[r] = a
                    if learn:
                        self.lands.see(obs, r, a)
                        self.pending.add(obs, r, a, lp, v)
            self.obs = env.step(acts)
            steps += 1
            ended = np.nonzero(self.obs["end_game"] >= 0)[0]
            for i in ended:
                self.results[int(self.obs["end_game"][i])] = (int(self.obs["end_winner"][i]),
                                                              int(self.obs["end_code"][i]), int(self.obs["end_turns"][i]))
            done += len(ended)
        if not self.pending.chunks:
            return None, {}, steps
        batch = self.pending.build()
        fin = np.array([g in self.results for g in batch.a["game"]])
        train = batch.select(fin)
        rest = batch.select(~fin)
        self.pending = Store()
        if rest.n:
            self.pending.chunks.append(rest.a)
        res = {int(g): self.results.pop(int(g)) for g in np.unique(train.a["game"])}
        # every ended game's rows were in pending, so what is left had no learner row at all: drop it
        self.results.clear()
        return train, res, steps


class League:
    """Collects a share of each update's games from every entry; returns one Batch with game ids offset per entry,
    a {game: result} map, and per-entry learner scores (natural ends only; self-play entries report none)."""

    def __init__(self, mix, decks, batch, seed, device, spec_tables=None, pairs=None, belief=28366):
        from model import load as load_model
        self.mix, self.device, self.slots = mix, device, []
        for k, e in enumerate(mix):
            b = max(8, int(round(batch * e["w"])))
            opp, extra, frozen = OPP_SELF, None, None
            if e["kind"] == "hbot":
                opp = OPP_HBOT
            elif e["kind"] == "random":
                opp = OPP_RANDOM
            elif e["kind"] == "g011":
                opp = OPP_NET
                extra = {"opp_net": str(G011), "opp_sims": e["sims"], "opp_cpuct": 0.5,
                         "opp_belief": belief, "opp_belief_pool": str(BELIEF_POOL)}
            env = Env(decks, batch=b, seed=seed + 7919 * k, pairs=pairs, opp=opp, extra=extra)
            if e["kind"] == "ckpt":
                spec, tables = spec_tables or (env.spec, env.cards())
                frozen = load_model(e["path"], spec, tables).to(device).eval()
                frozen.set_cache()
            self.slots.append(Slot(env, device, frozen))
        self.lands = self.slots[0].lands

    def collect(self, model, games: int):
        parts, res_all, steps, per = [], {}, 0, {}
        for k, (e, s) in enumerate(zip(self.mix, self.slots)):
            want = max(1, int(round(games * e["w"])))
            b, res, st = s.collect(model, want)
            steps += st
            if b is None or b.n == 0:
                continue
            off = k * GAME_OFFSET
            b.a["game"] = b.a["game"].astype(np.int64) + off
            res_all.update({g + off: r for g, r in res.items()})
            parts.append(b.a)
            if e["kind"] != "self":
                seat = {}
                for g, sv in zip(b.a["game"].tolist(), b.a["seat"].tolist()):
                    seat.setdefault(g, sv)
                nat = [(res_all[g][0] == sv) for g, sv in seat.items() if res_all[g][1] == 1]
                per[label(e)] = {"games": len(seat), "learner_win": float(np.mean(nat)) if nat else float("nan")}
            else:
                per[label(e)] = {"games": len(res)}
        batch = Batch({key: np.concatenate([p[key] for p in parts]) for key in parts[0]})
        return batch, res_all, steps, per

    def land_rate(self):
        r = [s.lands.rate() for s in self.slots]
        r = [x for x in r if x == x]
        return float(np.mean(r)) if r else float("nan")
