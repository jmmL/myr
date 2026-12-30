"""Extract policy probabilities from frozen a5 on its native Foundations menus."""
import csv
import hashlib
import json
from pathlib import Path
import random
import sys

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "organic"))
from env import Env
from model import load, to_tensors

OUT = ROOT / "organic/runs/130-basilisk-behavior"
POOL = ROOT / "draft-zero/data/gorge"
MODEL = ROOT / "organic/runs/080-a5/L/final.pt"


def open_attack(options, facts, tokens):
    kinds = list(options[:, 0])
    if sorted(kinds) != [4, 6]:
        return None
    attack = kinds.index(4)
    if options[attack, 2] != 2:
        return None
    creature = (tokens[:, 1] == 2) & (facts[:, 20] > 0)
    own = creature & (tokens[:, 2] == 0)
    ready_enemy = creature & (tokens[:, 2] == 1) & (facts[:, 12] == 0)
    attacker = facts[options[attack, 1] - 1]
    if own.sum() == 1 and not ready_enemy.any() and attacker[19] > 0 and not facts[:, 13].any():
        return attack
    return None


def collect(obs, idx, probabilities, actions, files, card_f, rng, seen_openings):
    for i, row in zip(idx, probabilities, strict=True):
        n = int(obs["nopt"][i])
        p = row[:n].astype(np.float64)
        p /= p.sum()
        j = actions[i] = rng.choice(n, p=p)
        opt = obs["opt_i"][i, :n]
        tf = obs["tok_f"][i, :obs["ntok"][i]]
        ti = obs["tok_i"][i, :obs["ntok"][i]]
        gf = obs["glo_f"][i]
        kind, subtype, step = map(int, obs["glo_i"][i, :3])
        kinds = list(map(int, opt[:, 0]))
        own_hand = (ti[:, 1] == 1) & (ti[:, 2] == 0)
        lands = int(card_f[ti[own_hand, 0], 0].sum())
        base = {"game": int(obs["deal"][i]), "seat": int(obs["seat"][i]), "turn": round(float(gf[0]) * 20)}

        def record(family, prob, **extra):
            files.write(json.dumps({"family": family, "p": float(prob), **base, **extra}) + "\n")

        if kind == 8 and len(kinds) == 2:
            assert sorted(kinds) == [10, 11], "unexpected keep/redraw ABI"
            key = (base["game"], base["seat"])
            if key not in seen_openings:
                assert own_hand.sum() == 7
                seen_openings.add(key)
                record("opening", p[kinds.index(11)], lands=lands, hand=7, on_play=bool(gf[3]))
        elif kind == 6 and subtype == 5:
            record("bottom", p[card_f[ti[opt[:, 1] - 1, 0], 0] == 1].sum(), lands=lands, hand=int(own_hand.sum()))
        if n != 2 or gf[8] != 0:
            continue
        if kind == 1 and gf[1] == 1 and step in (4, 11) and 0 in kinds:
            phase = "main1" if step == 4 else "main2"
            if 1 in kinds:
                record("land", p[kinds.index(1)], phase=phase)
            if 2 in kinds:
                k = kinds.index(2)
                token = opt[k, 1] - 1
                if token >= 2 and ti[token, 1] == 1 and card_f[ti[token, 0], 1]:
                    record("creature", p[k], phase=phase)
        attack = open_attack(opt, tf, ti) if kind == 2 else None
        if attack is not None:
            record("unblocked-attack", p[attack])
        if kind == 3 and sorted(kinds) == [5, 6] and (tf[:, 13] > 0).sum() == 1 and not tf[:, 14].any():
            k = kinds.index(5)
            blocker, attacker = tf[opt[k, 1:3] - 1]
            if blocker[19] > 0 and attacker[19] > 0:
                kills = blocker[19] + attacker[18] >= attacker[20] - 1e-6
                dies = attacker[19] + blocker[18] >= blocker[20] - 1e-6
                record("block", p[k], kills=bool(kills), dies=bool(dies))


def run(rows, rng, output, games, max_decisions, inspect=None):
    selected = rng.sample(rows, 2 * games)
    paths = [POOL / "decks" / (r["deck"] + ".json") for r in selected]
    deals = [(2*i, 2*i + 1, 21300 + i, i % 2) for i in range(games)]
    env = Env(paths, deals=deals, batch=32, workers=1, max_decisions=max_decisions,
              extra={"deal_rng": True})
    tables = env.cards()
    card_f = np.pad(tables["card_f"], ((1, 0), (0, 0)))
    model = load(MODEL, env.spec, tables).eval()
    model.set_cache()
    obs = env.reset()
    actions = np.zeros(env.B, np.int32)
    policy_rng = np.random.default_rng(22300)
    finished = 0
    decisions = 0
    seen_openings = set()
    with output.open("w") as file, torch.inference_mode():
        while finished < games:
            idx = np.nonzero(obs["active"])[0]
            assert len(idx) > 0
            logits, _ = model(to_tensors(obs, idx, "cpu"))
            p = torch.softmax(logits, dim=-1).numpy()
            collect(obs, idx, p, actions, file, card_f, policy_rng, seen_openings)
            if inspect is not None:
                inspect(model, obs, idx, p, actions)
            decisions += len(idx)
            obs = env.step(actions)
            ends = obs["end_game"] >= 0
            finished += int(ends.sum())
            if max_decisions > 8:
                assert all(obs["end_code"][ends] < 3), "unexpected truncated game"
    env.close()
    assert len(seen_openings) == 2 * games
    print(output.name, finished, "games,", decisions, "decisions")


if __name__ == "__main__":
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    with (POOL / "pool.tsv").open() as file:
        rows = [row for row in csv.DictReader(file, delimiter="\t") if row["split"] == "train"]
    with MODEL.open("rb") as checkpoint:
        print("a5 final.pt", hashlib.file_digest(checkpoint, "sha256").hexdigest())
    run(rows, random.Random(21300), OUT / "a5-play.jsonl", 64, 4000)
    run(rows, random.Random(31300), OUT / "a5-openings.jsonl", 2048, 8)
