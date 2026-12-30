"""Human-first policy/value pretraining for the dirac net (experiment 283).

Uses only public 17Lands records: exact candidate-hand choices, approximate
turn-start choices (land, cast, attack, block), and game outcomes. The public
turn records do not encode exact legal menus. Approximate rows are deliberately
weighted below opening choices; unknown actions never become negative targets.
The output is a regular .pt and .orgw, directly usable by train_a4 and dirac.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import hashlib
import json
import math
import os
from pathlib import Path
import random
import tempfile
import time

import numpy as np

# Values agree with dirac/types.go, dirac/kop/triggers.go, organic/encode.go.
PASS, LAND, CAST, ATTACK, BLOCK, DONE, CHOOSE, KEEP, MULL = 0, 1, 2, 4, 5, 6, 9, 10, 11
PRIORITY, ATTACKERS, BLOCKERS, CHOICE, MULLIGAN = 1, 2, 3, 6, 8
MAIN1, ATTACK_STEP, BLOCK_STEP, END_STEP = 4, 6, 7, 12  # encoded step+1
PLAYER, HAND, BATTLEFIELD = 0, 1, 2
KEY = ("draft_id", "build_index", "match_number", "game_number")
KINDS = ("value", "mulligan", "bottom", "land", "cast", "attack", "block")
SETS = ("FDN", "MH3")
POOLS = {"FDN": Path("draft-zero/data/gorge/pool.tsv"), "MH3": Path("draft-zero/data/gorge-mh3/pool.tsv")}


def game_key(row):
    return tuple(row[k] for k in KEY)


def ids(raw):
    if raw is None or raw == "":
        return []
    if not isinstance(raw, str):
        raise ValueError(f"Expected pipe-separated Arena card IDs, got {type(raw).__name__}")
    return [int(x) for x in raw.split("|") if x]


def draft_hash(draft):
    return int.from_bytes(hashlib.blake2b(draft.encode(), digest_size=8).digest(), "little")


def number(raw):
    try:
        value = float(raw)
        return value if math.isfinite(value) else 0.0
    except (ValueError, TypeError):
        return 0.0


@dataclass(frozen=True)
class Card:
    pool: int
    land: bool
    creature: bool
    mv: float
    power: float
    toughness: float
    mana_cost: str
    mana: tuple[str, ...]
    basic: bool = False


class Cards:
    def __init__(self, ref, names):
        import pyarrow.parquet as pq

        self.by_id = {}
        pool = {name.casefold(): i + 1 for i, name in enumerate(names)}
        cols = ["arena_id", "name", "front_name", "is_land", "is_creature", "mana_value", "power", "toughness", "mana_cost", "produced_mana"]
        for r in pq.read_table(ref, columns=cols).to_pylist():
            if r["arena_id"] is None:
                continue
            index = pool.get((r["name"] or "").casefold()) or pool.get((r["front_name"] or "").casefold(), 0)
            self.by_id[r["arena_id"]] = Card(index, bool(r["is_land"]), bool(r["is_creature"]), number(r["mana_value"]),
                                           number(r["power"]), number(r["toughness"]), r["mana_cost"] or "", tuple(r["produced_mana"] or ()),
                                           r["name"] in {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"})
        self.unknown = Card(0, False, False, 0, 0, 0, "", ())

    def __getitem__(self, arena_id):
        return self.by_id.get(arena_id, self.unknown)


@dataclass
class View:
    hand: list[int]
    creatures: list[int]
    lands: list[int]
    permanents: list[int]
    opp_creatures: list[int]
    opp_lands: list[int]
    opp_permanents: list[int]
    life: float
    opp_life: float
    opp_hand: int
    turn: int
    my_turn: bool
    on_play: bool
    lands_played: int = 0

    @classmethod
    def opening(cls, hand, opp_hand, on_play):
        return cls(hand, [], [], [], [], [], [], 20, 20, opp_hand, 0, on_play, on_play)

    @classmethod
    def eot(cls, row, on_play, turn):
        if row["eot_user_life"] is None or row["eot_oppo_life"] is None or row["eot_oppo_cards_in_hand"] is None:
            return None
        if not all(math.isfinite(float(row[k])) for k in ("eot_user_life", "eot_oppo_life", "eot_oppo_cards_in_hand")):
            return None
        return cls(ids(row["eot_user_cards_in_hand"]), ids(row["eot_user_creatures_in_play"]),
                   ids(row["eot_user_lands_in_play"]), ids(row["eot_user_non_creatures_in_play"]),
                   ids(row["eot_oppo_creatures_in_play"]), ids(row["eot_oppo_lands_in_play"]),
                   ids(row["eot_oppo_non_creatures_in_play"]), float(row["eot_user_life"]),
                   float(row["eot_oppo_life"]), int(row["eot_oppo_cards_in_hand"]), turn, row["side"] == "user", on_play)


class Encoder:
    """Reproduce the visible subset of the dirac encoder on partial snapshots.

    Missing information is zeroed. No opponent hand IDs, deck lists, future
    draws or game outcomes are included in the feature arrays. Outcome is a label.
    Source indices refer to exactly the tokens emitted in the same row.
    """
    def __init__(self, cards, tokens=80, options=32):
        self.cards = cards
        self.tokens = tokens
        self.options = options
        self.counts = Counter()

    def row(self, view, kind, menu, selected, outcome, decision, step, choice=0, weight=0.5, attacked=(), opp_attacking=()):
        # Menu entries: (action, source group, source index, target group, index).
        # Empty groups denote no object. The group order is the live encoder's.
        lists = [("creatures", view.creatures, 0, BATTLEFIELD), ("lands", view.lands, 0, BATTLEFIELD),
                 ("permanents", view.permanents, 0, BATTLEFIELD), ("opp_creatures", view.opp_creatures, 1, BATTLEFIELD),
                 ("opp_lands", view.opp_lands, 1, BATTLEFIELD), ("opp_permanents", view.opp_permanents, 1, BATTLEFIELD),
                 ("hand", view.hand, 0, HAND)]
        n = 2 + sum(len(group) for _, group, _, _ in lists)
        if n > self.tokens or len(menu) > self.options:
            self.counts["oversize"] += 1
            return None
        tf = np.zeros((n, 64), np.float16)
        ti = np.zeros((n, 8), np.int16)
        gf = np.zeros(24, np.float16)
        gi = np.zeros(8, np.int16)
        of = np.zeros((len(menu), 4), np.float16)
        oi = np.zeros((len(menu), 6), np.int16)
        target = np.zeros(len(menu), np.float32)
        for j, (life, hand) in enumerate(((view.life, len(view.hand)), (view.opp_life, view.opp_hand))):
            tf[j, 0:3] = [1, life / 20, hand / 7]
            tf[j, 29:31] = 1 - j
            ti[j, 1:3] = [PLAYER, j]
        tf[0, 5] = view.lands_played
        # The replay gives no exact library/graveyard counts or tappedness.
        offsets = {}
        k = 2
        for group, cards, side, zone in lists:
            offsets[group] = k
            for j, arena_id in enumerate(cards):
                card = self.cards[arena_id]
                self.counts["tokens"] += 1
                self.counts["mapped_tokens"] += bool(card.pool)
                ti[k, :3] = [card.pool, zone, side]
                tf[k, 29:31] = 1 - side
                if zone == BATTLEFIELD and card.creature:
                    tf[k, 19:21] = [card.power / 5, card.toughness / 5]
                if group == "creatures" and j in attacked:
                    tf[k, 13] = 1
                    tf[1, 25] = 1
                if group == "opp_creatures" and j in opp_attacking:
                    tf[k, 13] = 1
                    tf[0, 25] = 1
                k += 1
        gf[:4] = [view.turn / 20, view.my_turn, len(menu) / 20, view.on_play]
        gf[6] = view.lands_played
        gf[9:11] = [len(view.hand) / 7, view.opp_hand / 7]
        gf[13:16] = [view.life / 20, view.opp_life / 20, view.turn == 0]
        gi[:3] = [decision, choice, step]
        for j, (action, group, source, target_group, target_index) in enumerate(menu):
            oi[j, 0] = action
            if group:
                oi[j, 1] = offsets[group] + source + 1
            if target_group:
                oi[j, 2] = offsets[target_group] + target_index + 1
            elif action == ATTACK:
                oi[j, 2] = 2
        if selected:
            target[selected] = 1 / len(selected)
        self.counts[kind] += 1
        return {"tok_f": tf, "tok_i": ti, "glo_f": gf, "glo_i": gi, "opt_f": of, "opt_i": oi,
                "ntok": n, "nopt": len(menu), "target": target, "z": outcome, "weight": weight if selected else 0.,
                "kind": KINDS.index(kind)}


def option(action, group="", index=0, target_group="", target_index=0):
    return (action, group, index, target_group, target_index)


def positions(cards, chosen):
    """Assign copies without treating indistinguishable duplicate cards as distinct evidence."""
    left = Counter(chosen)
    result = []
    for i, card in enumerate(cards):
        if left[card]:
            result.append(i)
            left[card] -= 1
    return result if not any(left.values()) else None


def affordable(card, lands, cards):
    """Conservative ordinary mana estimate. Complex costs and alternate casts are omitted."""
    import re

    symbols = re.findall(r"\{([^}]+)\}", card.mana_cost)
    if not symbols or any(not (s.isdigit() or s in "WUBRGC") for s in symbols):
        return False
    mana = [set(cards[x].mana) for x in lands if cards[x].pool and cards[x].mana]
    if card.mv > len(mana):
        return False
    colored = [s for s in symbols if not s.isdigit()]
    colored.sort(key=lambda s: sum(s in p for p in mana))
    # Bipartite matching, respecting that a land supplies at most one mana.
    def match(i, used):
        if i == len(colored):
            return True
        return any(colored[i] in p and j not in used and match(i + 1, used | {j}) for j, p in enumerate(mana))
    return match(0, set())


def after_basic_land(view, played, cards):
    if len(played) != 1 or played[0] not in view.hand or not cards[played[0]].basic:
        return view
    hand = list(view.hand)
    hand.remove(played[0])
    return replace(view, hand=hand, lands=view.lands + played, lands_played=1)


def opening_rows(meta, candidates, enc, outcome):
    n = int(meta["num_mulligans"])
    on_play = bool(meta["on_play"])
    opp_hand = max(0, 7 - int(meta["opp_num_mulligans"]))
    hands = [ids(r["hand"]) for r in sorted(candidates, key=lambda r: r["candidate"])]
    if len(hands) != n + 1 or not all(len(h) == 7 for h in hands):
        enc.counts["missing_candidates"] += 1
        return
    for i, hand in enumerate(hands):
        if not all(enc.cards[x].pool for x in hand):
            continue
        view = View.opening(hand, 7, on_play)
        yield enc.row(view, "mulligan", [option(KEEP), option(MULL)], [int(i < n)], outcome, MULLIGAN, 1, weight=1.)
    # For exactly one London bottom, the kept multiset identifies the choice.
    final = ids(meta["opening_hand"])
    removed = list((Counter(hands[-1]) - Counter(final)).elements())
    if n == 1 and len(final) == 6 and len(removed) == 1 and all(enc.cards[x].pool for x in hands[-1]):
        view = View.opening(hands[-1], opp_hand, on_play)
        menu = [option(CHOOSE, "hand", i) for i in range(len(view.hand))]
        target = [i for i, x in enumerate(view.hand) if x == removed[0]]
        yield enc.row(view, "bottom", menu, target, outcome, CHOICE, 1, choice=5, weight=1.)


def action_rows(view, raw, enc, outcome):
    cards = enc.cards
    if raw["side"] == "user":
        # One normal draw at most. A turn with extra draws or tutors is ambiguous.
        drawn = ids(raw.get("cards_drawn"))
        other_draws = ids(raw.get("cards_drawn_or_tutored"))
        expected_draws = int(view.turn > 1)
        if len(drawn) == expected_draws and (not other_draws or other_draws == drawn) and not ids(raw.get("cards_tutored")):
            view = replace(view, hand=view.hand + drawn)
            lands = ids(raw["lands_played"])
            choices = [i for i, x in enumerate(view.hand) if cards[x].pool and cards[x].land]
            if len(lands) == 1 and lands[0] in [view.hand[i] for i in choices]:
                # Include pass and affordable spells. A land played in the
                # observed turn is evidence to make the land drop, including
                # when there is only one land in hand. Order within the turn
                # remains approximate.
                spells = [i for i, x in enumerate(view.hand) if cards[x].pool and not cards[x].land and affordable(cards[x], view.lands, cards)]
                menu = [option(LAND, "hand", i) for i in choices] + [option(CAST, "hand", i) for i in spells] + [option(PASS)]
                yield enc.row(view, "land", menu, [j for j, i in enumerate(choices) if view.hand[i] == lands[0]],
                              outcome, PRIORITY, MAIN1, weight=0.6)
            cast = ids(raw["creatures_cast"]) + ids(raw["non_creatures_cast"]) + ids(raw["user_instants_sorceries_cast"])
            # A logged basic land play is a known event. Use the post-land
            # snapshot for quiet turns and for spells that needed that mana.
            # Avoid this inference when visible nonlands can supply extra mana.
            cast_view = view
            mana_permanent = any(cards[x].mana for x in view.creatures + view.permanents)
            if not mana_permanent:
                cast_view = after_basic_land(view, lands, cards)
            # A recorded spell can be a later cast or use an alternate cost. Restrict
            # the imitation target to one known source present in the prior hand.
            if len(set(cast)) == 1 and cards[cast[0]].pool and cast[0] in cast_view.hand:
                choices = [i for i, x in enumerate(cast_view.hand) if cards[x].pool and not cards[x].land and affordable(cards[x], cast_view.lands, cards)]
                if cast[0] in [cast_view.hand[i] for i in choices]:
                    menu = [option(CAST, "hand", i) for i in choices] + [option(PASS)]
                    yield enc.row(cast_view, "cast", menu, [j for j, i in enumerate(choices) if cast_view.hand[i] == cast[0]],
                                  outcome, PRIORITY, MAIN1, weight=0.35)
            # A quiet turn with an affordable conventional spell is weak evidence of
            # choosing to pass. Exclude turns with any reported activation.
            elif not cast and not raw.get("user_abilities"):
                choices = [i for i, x in enumerate(cast_view.hand) if cards[x].pool and not cards[x].land and affordable(cards[x], cast_view.lands, cards)]
                if choices:
                    menu = [option(CAST, "hand", i) for i in choices] + [option(PASS)]
                    yield enc.row(cast_view, "cast", menu, [len(choices)], outcome, PRIORITY, MAIN1, weight=0.25)
        # Previous end-step creatures are a partial approximation of an attack menu.
        # No targets, restrictions, or tapped state are invented. Skip games whose
        # observed attackers require creatures absent from the earlier battlefield.
        attacks = ids(raw["creatures_attacked"])
        chosen = positions(view.creatures, attacks)
        if chosen is not None and view.creatures and all(cards[x].pool for x in view.creatures):
            remaining = list(range(len(view.creatures)))
            done = []
            # Any ordering of the human's declared attacker set is acceptable.
            for i in chosen:
                menu = [option(ATTACK, "creatures", j) for j in remaining] + [option(DONE)]
                targets = [j for j, src in enumerate(remaining) if src in chosen and src not in done]
                yield enc.row(view, "attack", menu, targets, outcome, ATTACKERS, ATTACK_STEP, weight=0.35, attacked=done)
                done.append(i)
                remaining.remove(i)
            if remaining:
                menu = [option(ATTACK, "creatures", j) for j in remaining] + [option(DONE)]
                yield enc.row(view, "attack", menu, [len(remaining)], outcome, ATTACKERS, ATTACK_STEP, weight=0.35, attacked=done)
    else:
        # Single-block assignment is identifiable when only a single attacker is
        # recorded. We refrain from inventing multi-block pairings.
        attacks = ids(raw["creatures_attacked"])
        blocking = ids(raw["creatures_blocking"])
        blocked = ids(raw["creatures_blocked"])
        ap = positions(view.opp_creatures, attacks)
        bp = positions(view.creatures, blocking)
        if len(attacks) == 1 and ap is not None and bp is not None and len(blocking) <= 1 and view.creatures and all(cards[x].pool for x in view.creatures + attacks):
            if (blocking and blocked != attacks) or (not blocking and blocked):
                return
            menu = [option(BLOCK, "creatures", i, "opp_creatures", ap[0]) for i in range(len(view.creatures))] + [option(DONE)]
            chosen = bp if blocking else [len(menu) - 1]
            yield enc.row(view, "block", menu, chosen, outcome, BLOCKERS, BLOCK_STEP, weight=0.2, opp_attacking=ap)


def replay_rows(meta, turns, candidates, enc):
    outcome = 1. if meta["won"] else -1.
    yield from opening_rows(meta, candidates, enc, outcome)
    order = {"user": 0 if meta["on_play"] else 1, "oppo": 1 if meta["on_play"] else 0}
    turns.sort(key=lambda r: (r["turn"], order[r["side"]]))
    view = View.opening(ids(meta["opening_hand"]), max(0, 7 - int(meta["opp_num_mulligans"])), bool(meta["on_play"]))
    for raw in turns:
        active = raw["side"] == "user"
        turn = 2 * (int(raw["turn"]) - 1) + order[raw["side"]] + 1
        if view is not None and turn == view.turn + 1:
            at_start = replace(view, turn=turn, my_turn=active)
            yield from action_rows(at_start, raw, enc, outcome)
        view = View.eot(raw, bool(meta["on_play"]), turn)
        if view and view.life > 0 and view.opp_life > 0:
            yield enc.row(view, "value", [option(PASS)], [], outcome, PRIORITY, END_STEP)


class Shards:
    def __init__(self, out, prefix, size=1024):
        self.out, self.prefix, self.size = out, prefix, size
        self.rows = []
        self.n = 0
        self.parts = 0

    def add(self, row):
        if row is None:
            return
        self.rows.append(row)
        self.n += 1
        if len(self.rows) == self.size:
            self.flush()

    def flush(self):
        if not self.rows:
            return
        T = max(r["ntok"] for r in self.rows)
        O = max(r["nopt"] for r in self.rows)
        n = len(self.rows)
        data = {}
        shapes = {"tok_f": (T, 64), "tok_i": (T, 8), "opt_f": (O, 4), "opt_i": (O, 6), "target": (O,)}
        for key, shape in shapes.items():
            data[key] = np.zeros((n, *shape), dtype=self.rows[0][key].dtype)
            for i, r in enumerate(self.rows):
                data[key][i, :len(r[key])] = r[key]
        for key in ("glo_f", "glo_i", "ntok", "nopt", "kind", "z", "weight"):
            data[key] = np.array([r[key] for r in self.rows])
        target = self.out / f"{self.prefix}_{self.parts:05d}.npz"
        with target.with_suffix(".partial").open("wb") as file:
            np.savez_compressed(file, **data)
        target.with_suffix(".partial").replace(target)
        self.parts += 1
        self.rows.clear()


def batches(path, columns=None, drafts=None, row_groups=None):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    draft_values = pa.array(sorted(drafts), type=pa.string()) if drafts is not None else None
    for batch in pq.ParquetFile(path).iter_batches(batch_size=16384, columns=columns, row_groups=row_groups):
        if draft_values is not None:
            batch = batch.filter(pc.is_in(batch.column("draft_id"), value_set=draft_values))
        yield from batch.to_pylist()


def sealed_drafts():
    """Drafts of the sealed crown decks (organic/sealed_lists.py): no network learns from their games. Read here without
    deck_lists.py, so the Kaggle boxes need only the files. Every crown file, the one in use and the retired ones."""
    files = [[x for x in f.read_text().splitlines() if not x.startswith("#")][1:]
             for f in sorted((Path(__file__).resolve().parent / "sealed").glob("*.tsv"))]
    if len(files) < 3:
        raise SystemExit("organic/sealed lacks a crown file: the box must carry them all")
    return frozenset(ln.split("\t")[1] for body in files for ln in body)


def selected_games(path, train_games, held_games, seed, only_keys=None):
    # Hold out whole human drafts by a stable hash. Within each partition choose
    # a deterministic uniform sample without loading the entire corpus in RAM.
    from heapq import heappush, heapreplace
    rng = random.Random(seed)
    heaps = {"train": [], "held": []}
    caps = {"train": train_games, "held": held_games}
    cols = list(KEY) + ["on_play", "won", "opening_hand", "num_mulligans", "opp_num_mulligans"]
    drafts = {key[0] for key in only_keys} if only_keys is not None else None
    sealed = sealed_drafts()
    for row in batches(path, cols, drafts):
        if row["draft_id"] in sealed or row["won"] is None or row["num_mulligans"] is None or row["opp_num_mulligans"] is None:
            continue
        if only_keys is not None and game_key(row) not in only_keys:
            continue
        split = "held" if draft_hash(row["draft_id"]) % 10 == 0 else "train"
        entry = (rng.random(), game_key(row), row)
        heap = heaps[split]
        if len(heap) < caps[split]:
            heappush(heap, entry)
        elif entry > heap[0]:
            heapreplace(heap, entry)
    return {k: {key: row for _, key, row in heap} for k, heap in heaps.items()}


def prepare(args):
    """Publish shards atomically, so a failed preparation can be retried."""
    destination = args.out
    destination.parent.mkdir(parents=True, exist_ok=True)
    config = {"source": str(args.data), "games": args.games, "held": args.held, "seed": args.seed, "smoke": args.smoke}
    if destination.exists():
        cfg = destination / "prepare_config.json"
        if cfg.is_file() and json.loads(cfg.read_text()) == config and (destination / "prepare.json").is_file():
            print(f"Already prepared: {destination}", flush=True)
            return
        raise SystemExit(f"{destination} exists with a different or incomplete preparation")
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as temp:
        # Rename the completed child directory into place, leaving the temporary
        # parent for the context manager to clean up on success or error.
        args.out = Path(temp) / "complete"
        _prepare(args)
        (args.out / "prepare_config.json").write_text(json.dumps(config, indent=2))
        args.out.rename(destination)


def _prepare(args):
    import pyarrow as pa
    from env import Env, build_info
    import torch
    import cores

    pa.set_cpu_count(cores.threads(None))

    probe = Path("draft-zero/data/gorge/decks/FDN_top_00004_RG.json")
    with_env = Env([probe, probe], batch=1)
    spec, tables = with_env.spec, with_env.cards()
    with_env.close()
    args.out.mkdir(parents=True, exist_ok=True)
    torch.save({"spec": spec, "tables": tables, "build": build_info()}, args.out / "cards_meta.pt")
    cards = Cards(args.data / "cards.parquet", spec["names"])
    summary = {}
    for expansion in SETS:
        source = args.data / expansion
        row_groups = [0] if args.smoke else None
        only_keys = None
        if args.smoke:
            only_keys = {game_key(row) for row in batches(source / "replay_turns.parquet", list(KEY), row_groups=row_groups)}
        games = selected_games(source / "replay_games.parquet", args.games, args.held, args.seed, only_keys)
        selected = {k: (split, meta) for split, rows in games.items() for k, meta in rows.items()}
        assert not ({key[0] for key in games["train"]} & {key[0] for key in games["held"]})
        hands = defaultdict(list)
        drafts = {key[0] for key in selected}
        for row in batches(source / "replay_hands.parquet", drafts=drafts):
            key = game_key(row)
            if key in selected:
                hands[key].append(row)
        turns = defaultdict(list)
        fields = list(KEY) + ["side", "turn", "cards_drawn", "cards_drawn_or_tutored", "cards_tutored", "creatures_attacked", "creatures_blocked",
                             "creatures_blocking", "creatures_cast", "non_creatures_cast", "user_instants_sorceries_cast",
                             "lands_played", "user_abilities", "eot_oppo_cards_in_hand", "eot_oppo_creatures_in_play",
                             "eot_oppo_lands_in_play", "eot_oppo_life", "eot_oppo_non_creatures_in_play", "eot_user_cards_in_hand",
                             "eot_user_creatures_in_play", "eot_user_lands_in_play", "eot_user_life", "eot_user_non_creatures_in_play"]
        for row in batches(source / "replay_turns.parquet", fields, drafts, row_groups):
            key = game_key(row)
            if key in selected:
                turns[key].append(row)
        enc = Encoder(cards)
        for split, metas in games.items():
            shard = Shards(args.out, f"{expansion}_{split}")
            before = enc.counts.copy()
            replayed = 0
            for key, meta in metas.items():
                ts = turns.pop(key, [])
                if not ts:
                    enc.counts["missing_game"] += 1
                else:
                    replayed += 1
                for row in replay_rows(meta, ts, hands.pop(key, []), enc):
                    shard.add(row)
            shard.flush()
            summary[f"{expansion}_{split}"] = {"games": len(metas), "replayed": replayed, "rows": shard.n,
                                                  "counts": dict(enc.counts - before)}
            print(json.dumps({"summary": summary[f"{expansion}_{split}"], "split": split, "set": expansion}), flush=True)
        (args.out / "prepare.json").write_text(json.dumps(summary, indent=2))


def minibatches(paths, batch, rng, shuffle):
    order = list(paths)
    if shuffle:
        rng.shuffle(order)
    for path in order:
        with np.load(path) as z:
            arrays = {name: z[name] for name in z.files}
        indices = np.arange(len(arrays["ntok"]))
        if shuffle:
            rng.shuffle(indices)
        for i in range(0, len(indices), batch):
            ix = indices[i:i + batch]
            yield {key: val[ix] for key, val in arrays.items()}


def fit(args):
    import torch
    import torch.nn.functional as F
    from model import Model, ModelConfig, save
    from export_go import export
    import cores

    cores.setup()
    cores.threads(None)
    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    src = torch.load(args.shards / "cards_meta.pt", map_location="cpu", weights_only=False)
    spec, tables = src["spec"], src["tables"]
    cfg = ModelConfig(d=48, layers=2, heads=4, ff=96, d_ins=24, inputs=spec["dims"]["inputs"],
                      plctr=bool(spec["config"].get("plctr")), card_x=False)
    model = Model(spec, tables, cfg)
    # These signals have components absent from the public replay schema. Start
    # at zero so unobserved live-only inputs don't initially inject random noise;
    # the ordinary self-play trainer can learn them after pretraining.
    with torch.no_grad():
        for layer in (model.tok_lin, model.glo_lin, model.opt_lin, model.zone, model.stack_kind, model.decision,
                      model.choice, model.step, model.act, model.mode, model.tgt_slot):
            layer.weight.zero_()
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
    train = sorted(args.shards.glob("*_train_*.npz"))
    held = {s: sorted(args.shards.glob(f"{s}_held_*.npz")) for s in SETS}
    if not train or not all(held.values()):
        raise SystemExit("Missing train or held-out shards")
    args.out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    step = 0

    def checkpoint():
        model.eval()
        meta = {"human_pretrain": True, "expansions": list(SETS), "pool": "fdnblbmh3", "steps": step,
                "source": str(args.shards), "seed": args.seed}
        temporary = args.out / "final.pt.partial"
        save(model, temporary, meta)
        os.replace(temporary, args.out / "final.pt")
        export(model, args.out / "final.orgw")

    def pass_batches(paths, training, max_steps=0):
        nonlocal step
        model.train(training)
        sums = Counter()
        for x in minibatches(paths, args.batch, rng, training):
            tmax, omax = int(max(x["ntok"])), int(max(x["nopt"]))
            ob = {}
            for key in ("tok_f", "tok_i", "glo_f", "glo_i", "opt_f", "opt_i", "ntok", "nopt"):
                v = x[key]
                if key.startswith("tok_"):
                    v = v[:, :tmax]
                elif key.startswith("opt_"):
                    v = v[:, :omax]
                ob[key] = torch.from_numpy(np.ascontiguousarray(v)).float() if key.endswith("_f") else torch.from_numpy(np.ascontiguousarray(v)).long()
            z = torch.tensor(x["z"], dtype=torch.float32)
            weight = torch.tensor(x["weight"], dtype=torch.float32)
            target = torch.tensor(x["target"][:, :omax], dtype=torch.float32)
            with torch.set_grad_enabled(training):
                logits, value = model(ob)
                # Mask padding before multiplying, since 0 * -inf is NaN.
                logp = F.log_softmax(logits, dim=-1).masked_fill(target == 0, 0.)
                row_loss = -(target * logp).sum(-1)
                policy = (row_loss * weight).sum() / weight.sum().clamp_min(1)
                value_loss = F.mse_loss(value, z)
                loss = policy + 0.5 * value_loss
                if not torch.isfinite(loss):
                    raise FloatingPointError("Nonfinite human pretraining loss")
                if training:
                    opt.zero_grad(set_to_none=True)
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
                    opt.step()
                    step += 1
                hits = target.gather(1, logits.argmax(1, keepdim=True)).squeeze(1) > 0
                sums["rows"] += len(z)
                sums["value_squared_error"] += value_loss.detach().item() * len(z)
                sums["outcome_sum"] += float(z.sum())
                for k, name in enumerate(KINDS):
                    selected = (torch.tensor(x["kind"]) == k) & (weight > 0)
                    sums[name + "_n"] += int(selected.sum())
                    sums[name + "_hits"] += int(hits[selected].sum())
                    sums[name + "_ce"] += row_loss[selected].detach().sum().item()
                    sums[name + "_uniform_hits"] += ((target[selected] > 0).sum(1) / ob["nopt"][selected]).sum().item()
            if training and (step == 1 or step % 100 == 0):
                print(json.dumps({"step": step, "rows": len(z), "value_target_mean": float(z.mean()), "policy_rows": int((weight > 0).sum()),
                                  "policy_loss": policy.detach().item(), "value_loss": value_loss.detach().item(), "lr": args.lr}), flush=True)
            if training and step % 500 == 0:
                checkpoint()
                model.train()
            if training and ((max_steps and step >= max_steps) or time.monotonic() - start >= args.hours * 3600):
                break
        return dict(sums)

    for epoch in range(args.epochs):
        stats = {"epoch": epoch + 1, "train": pass_batches(train, True, args.steps)}
        checkpoint()
        stats["held"] = {s: pass_batches(paths, False) for s, paths in held.items()}
        stats["step"] = step
        stats["wall_s"] = time.monotonic() - start
        print(json.dumps(stats), flush=True)
        with (args.out / "log.jsonl").open("a") as f:
            f.write(json.dumps(stats) + "\n")
        if (args.steps and step >= args.steps) or time.monotonic() - start >= args.hours * 3600:
            break


def verify(args):
    """Exercise the exported Go model on complete legal games in both card sets."""
    from env import Env, OPP_SELF, build_info
    from model import Model, load, save
    from export_go import export
    from rollout import evaluate_search

    result = {}
    for expansion, pool in POOLS.items():
        row = next(line.split("\t") for line in pool.read_text().splitlines()[1:] if line.split("\t")[1] == "eval")
        deck = pool.parent / "decks" / (row[0] + ".json")
        decks = [deck]
        probe = Env(decks, batch=1)
        joint_spec, joint_tables = probe.spec, probe.cards()
        model = load(args.model, joint_spec, joint_tables).eval()
        model.set_cache()
        probe.close()
        go = str(args.model.with_suffix(".orgw"))
        config = {"sims": 0, "opp_model_sims": 0, "go_net": [go, go], "go_threads": 1}
        if expansion == "FDN":
            # The existing FDN arena uses the smaller card table. Export the
            # exact projection of the joint model to that table, with no fit.
            fdn = Env(decks, batch=1, extra={"set": "fdn"})
            small_spec, small_tables = fdn.spec, fdn.cards()
            fdn.close()
            n = len(small_spec["names"])
            if joint_spec["names"][:n] != small_spec["names"] or joint_spec["vocab"] != small_spec["vocab"]:
                raise RuntimeError("FDN table is not the matching prefix of the combined table")
            for key, table in small_tables.items():
                if not np.array_equal(joint_tables[key][:n], table):
                    raise RuntimeError(f"FDN table mismatch: {key}")
            state = model.state_dict()
            state["cards.ids.weight"] = state["cards.ids.weight"][:n + 1].clone()
            fdn_model = Model(small_spec, small_tables, model.cfg)
            fdn_model.load_state_dict(state)
            fdn_model.eval()
            path = args.model.with_name("fdn.pt")
            save(fdn_model, path, {"human_pretrain": True, "pool": "fdn", "projected_from": str(args.model)})
            export(fdn_model, path.with_suffix(".orgw"))
            go = str(path.with_suffix(".orgw"))
            model = fdn_model
            model.set_cache()
            config.update(set="fdn", go_net=[go, go])
        deals = [(0, 0, seed, seat) for seed in (28301, 28302) for seat in (0, 1)]
        result[expansion] = evaluate_search([model, model], decks, deals, OPP_SELF, "cpu", batch=1,
                                            extra=config)
        estats = result[expansion]["env_stats"]
        if (result[expansion]["games"] != len(deals) or result[expansion]["model_evals"] != 0
                or estats.get("Panics", 0) or not estats.get("GoEvals", 0)):
            raise RuntimeError(f"{expansion}: the Go export did not complete every game in native inference")
        print(json.dumps({"set": expansion, "build": build_info(decks), **result[expansion]}), flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))


def hbot_smoke(args):
    """Paired, same-deck games against dirac's built-in heuristic, for a pilot."""
    from env import Env, OPP_HBOT, build_info
    from model import load
    from rollout import evaluate_search

    rng = random.Random(args.seed)
    result = {}
    for expansion, pool in POOLS.items():
        rows = [r.split("\t") for r in pool.read_text().splitlines()[1:] if r.split("\t")[1] == "eval"]
        decks = [pool.parent / "decks" / (row[0] + ".json") for row in rng.sample(rows, args.pairs)]
        seeds = [rng.randrange(1, 2**62) for _ in decks]
        deals = [(i, i, seed, seat) for i, seed in enumerate(seeds) for seat in (0, 1)]
        probe = Env(decks, batch=1)
        model = load(args.model, probe.spec, probe.cards()).eval()
        model.set_cache()
        probe.close()
        r = evaluate_search([model], decks, deals, OPP_HBOT, "cpu", batch=4,
                            extra={"sims": 0, "go_net": [str(args.model.with_suffix(".orgw"))], "go_threads": 1})
        result[expansion] = {"build": build_info(decks), "pairs": args.pairs, "seed": args.seed, "opponent": "dirac hbot", **r}
        print(json.dumps({"set": expansion, "score": r["score"], "ci95": r["ci95"], "breakdown": r["breakdown"],
                          "games": r["games"], "panics": r["env_stats"]["Panics"]}), flush=True)
    args.out.write_text(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--games", type=int, default=5000, help="training games per expansion")
    p.add_argument("--held", type=int, default=500, help="held-out games per expansion")
    p.add_argument("--seed", type=int, default=28301)
    p.add_argument("--smoke", action="store_true", help="use only the first human turn row group in each expansion")
    f = sub.add_parser("fit")
    f.add_argument("--shards", required=True, type=Path)
    f.add_argument("--out", required=True, type=Path)
    f.add_argument("--batch", type=int, default=128)
    f.add_argument("--epochs", type=int, default=3)
    f.add_argument("--steps", type=int, default=0)
    f.add_argument("--hours", type=float, default=3.)
    f.add_argument("--lr", type=float, default=3e-4)
    f.add_argument("--seed", type=int, default=28301)
    v = sub.add_parser("verify")
    v.add_argument("--model", required=True, type=Path)
    v.add_argument("--out", required=True, type=Path)
    h = sub.add_parser("hbot-smoke")
    h.add_argument("--model", required=True, type=Path)
    h.add_argument("--out", required=True, type=Path)
    h.add_argument("--seed", type=int, default=28306)
    h.add_argument("--pairs", type=int, default=20)
    args = parser.parse_args()
    if args.mode == "prepare":
        if min(args.games, args.held) <= 0:
            parser.error("positive sample sizes are required")
        prepare(args)
    elif args.mode == "fit":
        fit(args)
    elif args.mode == "verify":
        verify(args)
    else:
        hbot_smoke(args)


if __name__ == "__main__":
    main()
