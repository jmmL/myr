"""Replay 130's attack menus and measure frozen a5's response to input edits."""
import csv
import hashlib
import json
from pathlib import Path
import random
import sys

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "basilisk130"))
from a5 import MODEL, OUT as PREVIOUS, POOL, ROOT, load, open_attack, run, to_tensors
from env import LIB

OUT = ROOT / "organic/runs/132-a5-open-attacks"
A4 = ROOT / "organic/runs/074-a4/A/final.pt"
INPUTS = ("tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt")


def replace_tokens(inputs, order):
    """Drop or permute tokens, retaining player order and all legal endpoints."""
    remap = torch.zeros(int(inputs["ntok"][0]) + 1, dtype=inputs["tok_i"].dtype)
    remap[order + 1] = torch.arange(1, len(order) + 1, dtype=remap.dtype)
    tokens = inputs["tok_i"][:, order].clone()
    tokens[..., [4, 5, 7]] = remap[tokens[..., [4, 5, 7]]]
    options = inputs["opt_i"].clone()
    refs = options[..., [1, 2]]
    moved = remap[refs]
    assert torch.equal(refs > 0, moved > 0), "changed legal menu endpoint"
    options[..., [1, 2]] = moved
    return dict(inputs, tok_i=tokens, tok_f=inputs["tok_f"][:, order],
                opt_i=options, ntok=torch.tensor([len(order)]))


def with_life(inputs, side, life):
    board, glob = inputs["tok_f"].clone(), inputs["glo_f"].clone()
    board[0, side, 1] = glob[0, 13 + side] = life / 20
    return dict(inputs, tok_f=board, glo_f=glob)


def odds(model, inputs, attack, cards=None):
    logits, value = model(inputs, cards=cards)
    margin = logits[0, attack] - logits[0, 1 - attack]
    return {"margin": float(margin), "attack": float(margin.sigmoid()), "value": float(value[0])}


def catalogue(names, facts, tokens):
    def name(i):
        card = tokens[i, 0]
        return names[card - 1] if card else "unnamed"

    own_creatures = (tokens[:, 1] == 2) & (tokens[:, 2] == 0) & (facts[:, 20] > 0)
    enemies = (tokens[:, 1] == 2) & (tokens[:, 2] == 1) & (facts[:, 20] > 0)
    assert own_creatures.sum() == 1
    attacker, = np.flatnonzero(own_creatures)
    other_board = [int(((tokens[:, 1] == 2) & (tokens[:, 2] == i) & (facts[:, 20] <= 0)
                        & (facts[:, 12] == 0)).sum()) for i in (0, 1)]
    def creature(i):
        return {"name": name(i), "power": round(float(facts[i, 19]) * 5),
                "toughness": round(float(facts[i, 20]) * 5),
                "flying": bool(facts[i, 31]), "reach": bool(facts[i, 32]),
                "deathtouch": bool(facts[i, 35]), "lifelink": bool(facts[i, 36]),
                "vigilance": bool(facts[i, 38]), "cant_block": bool(facts[i, 50])}

    return dict(attacker=creature(attacker), enemy=[creature(i) for i in np.flatnonzero(enemies)],
                untapped_noncreatures=other_board)


def context_moves(model, inputs, attack, attacker, card_views):
    count = int(inputs["ntok"][0])
    ti, tf = inputs["tok_i"][0], inputs["tok_f"][0]
    enemy = (ti[:, 1] == 2) & (ti[:, 2] == 1) & (tf[:, 20] > 0)
    assert not enemy[:2].any() and (tf[enemy, 12] == 1).all()
    permutation = torch.cat([torch.arange(2), torch.arange(count-1, 1, -1)])
    own_life = round(float(tf[0, 1]) * 20)
    original = odds(model, inputs, attack)
    permuted = odds(model, replace_tokens(inputs, permutation), attack)
    np.testing.assert_allclose(permuted["margin"], original["margin"], atol=1e-4, rtol=0)
    changes = {"own-life-plus-10": with_life(inputs, 0, own_life + 10),
               "opponent-at-combat-lethal": with_life(inputs, 1, round(float(tf[attacker, 19]) * 5))}
    if not tf[attacker, 38]:
        facts = inputs["tok_f"].clone()
        facts[0, attacker, 38] = 1
        changes["give-vigilance"] = dict(inputs, tok_f=facts)
    if enemy.any():
        facts = inputs["tok_f"].clone()
        facts[0, enemy, 19] = 0
        changes["zero-enemy-creature-power"] = dict(inputs, tok_f=facts)
        changes["remove-enemy-creatures"] = replace_tokens(inputs, (~enemy).nonzero(as_tuple=True)[0])
    scores = {key: odds(model, changed, attack) for key, changed in changes.items()}
    card_id = int(ti[attacker, 0])
    if card_id:
        # Score this exact rules vector with its learned ID contribution removed.
        # Use a spare table row to confine the change to this battlefield token.
        card, abilities = model._cards
        used = set(ti[:, 0].tolist()) | {int(inputs["glo_i"][0, 3])}
        spare = next(k for k in range(len(card) - 1, 0, -1) if k not in used)
        cards, abs_copy = card.clone(), abilities.clone()
        cards[spare] = card_views[card_id]
        abs_copy[spare] = abilities[card_id]
        tokens = inputs["tok_i"].clone()
        tokens[0, attacker, 0] = spare
        scores["remove-attacker-id"] = odds(model, dict(inputs, tok_i=tokens), attack, (cards, abs_copy))
    return original, scores


class Collector:
    def __init__(self):
        self.prefixes = [[] for _ in range(64)]
        self.positions = []
        self.a4 = None
        self.model = None

    def __call__(self, model, obs, idx, p, actions):
        if self.a4 is None:
            self.model = model
            # The buffers include the zero padding card already. Pass tables
            # without that row to the Model constructor.
            tables = {name: getattr(model.cards, name)[1:].numpy()
                      for name in ("card_f", "ab_i", "ab_f", "ins_i", "ins_f")}
            self.a4 = load(A4, model.spec, tables).eval()
            self.a4.set_cache()
            saved = model.cards.ids.weight.clone()
            model.cards.ids.weight.zero_()
            try:
                self.no_id = model.cards()[0]
            finally:
                model.cards.ids.weight.copy_(saved)

        for j, i in enumerate(idx):
            deal = int(obs["deal"][i])
            prefix = self.prefixes[deal]
            decision = len(prefix)
            prefix.append(int(actions[i]))
            if obs["glo_i"][i, 0] != 2 or obs["glo_f"][i, 8] != 0:
                continue
            n = int(obs["ntok"][i])
            opt = obs["opt_i"][i, :obs["nopt"][i]]
            facts, tokens = obs["tok_f"][i, :n], obs["tok_i"][i, :n]
            attack = open_attack(opt, facts, tokens)
            if attack is None:
                continue
            inputs = to_tensors(obs, np.array([i]), "cpu")
            a = int(opt[attack, 1]) - 1
            original, scores = context_moves(model, inputs, attack, a, self.no_id)
            np.testing.assert_allclose(original["attack"], p[j, attack], atol=2e-6, rtol=0)
            case = {
                "deal": deal, "decision": decision, "attack_option": attack,
                "seat": int(obs["seat"][i]), "turn": round(float(obs["glo_f"][i, 0]) * 20),
                "life": [round(float(facts[k, 1]) * 20) for k in (0, 1)],
                "hand_sizes": [round(float(facts[k, 2]) * 7) for k in (0, 1)],
                "played_attack": bool(actions[i] == attack), "a5": original,
                "a4": odds(self.a4, inputs, attack), "edits": scores,
                **catalogue(model.spec["names"], facts, tokens),
            }
            self.positions.append((case, inputs))


def main():
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    with (POOL / "pool.tsv").open() as file:
        rows = [row for row in csv.DictReader(file, delimiter="\t") if row["split"] == "train"]
    for path, expected in (
        (LIB, "a4fdf833394982f52785ea696d5d694364b577b9ca7317dc83cb2b16d2d76422"),
        (MODEL, "a0dc3fdd080bc6bbfb8ab003607fb5e5a9fa443f1d022613b5c89828b1f1e78c"),
    ):
        with path.open("rb") as file:
            assert hashlib.file_digest(file, "sha256").hexdigest() == expected
    collector = Collector()
    run(rows, random.Random(21300), OUT / "replayed130.jsonl", 64, 4000, inspect=collector)
    assert (OUT / "replayed130.jsonl").read_bytes() == (PREVIOUS / "a5-play.jsonl").read_bytes()
    assert len(collector.positions) == 50
    positions = [case for case, _ in collector.positions]
    assert sum(row["a5"]["attack"] < .5 for row in positions) == 15
    (OUT / "positions.json").write_text(json.dumps(positions, indent=2) + "\n")
    torch.save({"positions": collector.positions, "prefixes": collector.prefixes}, OUT / "replay.pt")
    print("Reproduced all 50 open attack menus. Saved intervention odds and action prefixes.")


if __name__ == "__main__":
    main()
