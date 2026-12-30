"""Replay each hold-favoured attack, forcing both branches on the original deal."""
import csv
import json
import random

import numpy as np
import torch

from probe import INPUTS, MODEL, OUT, POOL, load, to_tensors
from env import Env


def main():
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    recording = torch.load(OUT / "replay.pt", weights_only=True)
    positions = [(row, inputs) for row, inputs in recording["positions"] if row["a5"]["attack"] < .5]
    with (POOL / "pool.tsv").open() as file:
        rows = [row for row in csv.DictReader(file, delimiter="\t") if row["split"] == "train"]
    selected = random.Random(21300).sample(rows, 128)
    paths = [POOL / "decks" / (r["deck"] + ".json") for r in selected]
    branches = [(case, rep, attack) for case in range(len(positions))
                for rep in range(4) for attack in (False, True)]
    game_indices = [positions[case][0]["deal"] for case, _, _ in branches]
    deals = [(2*g, 2*g+1, 21300+g, g % 2) for g in game_indices]
    env = Env(paths, deals=deals, batch=32, workers=1, max_decisions=4000,
              extra={"deal_rng": True})
    model = load(MODEL, env.spec, env.cards()).eval()
    model.set_cache()
    obs = env.reset()
    steps = np.zeros(len(branches), dtype=int)
    checked = set()
    actions = np.zeros(env.B, np.int32)
    streams = [np.random.default_rng(np.random.SeedSequence([23200, case, rep]))
               for case, rep, _ in branches]
    completed = 0
    decisions = 0
    with (OUT / "endings.jsonl").open("w") as out, torch.inference_mode():
        while completed < len(branches):
            active = np.flatnonzero(obs["active"])
            assert len(active), "simulation stopped early"
            continuations = []
            for i in active:
                deal = int(obs["deal"][i])
                case_id, _, attack = branches[deal]
                row, expected = positions[case_id]
                step = steps[deal]
                if step < row["decision"]:
                    actions[i] = recording["prefixes"][row["deal"]][step]
                    assert actions[i] < obs["nopt"][i]
                elif step == row["decision"]:
                    replay = to_tensors(obs, np.array([i]), "cpu")
                    assert all(torch.equal(replay[k], expected[k]) for k in INPUTS), (deal, step)
                    assert int(obs["seat"][i]) == row["seat"]
                    actions[i] = row["attack_option"] if attack else 1 - row["attack_option"]
                    checked.add(deal)
                else:
                    continuations.append(i)
                steps[deal] += 1
            if continuations:
                idx = np.array(continuations)
                logits, _ = model(to_tensors(obs, idx, "cpu"))
                p = logits.softmax(-1).numpy().astype(np.float64)
                for i, ps in zip(idx, p, strict=True):
                    n = obs["nopt"][i]
                    actions[i] = streams[obs["deal"][i]].choice(n, p=ps[:n] / ps[:n].sum())
            decisions += len(active)
            obs = env.step(actions)
            for i in np.flatnonzero(obs["end_game"] >= 0):
                deal = int(obs["end_deal"][i])
                assert deal in checked and obs["end_code"][i] in (1, 2)
                case_id, rep, attack = branches[deal]
                case, _ = positions[case_id]
                score = 0.5 if obs["end_code"][i] == 2 else int(obs["end_winner"][i] == case["seat"])
                print(json.dumps({"case": case_id, "deal": case["deal"], "rep": rep,
                                  "forced_attack": attack, "score": score}), file=out, flush=True)
                completed += 1
    env.close()
    print(completed, "completed continuations,", len(checked), "exact prefix checks,", decisions, "decisions")


if __name__ == "__main__":
    main()
