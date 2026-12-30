"""Count simple, card-name independent policy choices. Card labels join objects to menus."""
from collections import defaultdict
import json
from pathlib import Path
import sys

import numpy as np


def rows(file):
    with file.open() as stream:
        for line in stream:
            yield json.loads(line)


def basilisk_play(file):
    for game in rows(file):
        cards, frames = game["cards"], game["frames"]
        for before, f in zip(frames, frames[1:]):
            options = {o["label"]: o["p"] for o in f.get("candidates", [])}
            if not 1 < len(options) < 5 or len(options) != len(f["candidates"]):
                continue
            if abs(sum(options.values()) - 1) > 1e-6 or before["state"]["stack"]:
                continue
            base = {"game": int(game["seed"]), "seat": f["actor"], "turn": f["turn"]}
            kind = f["choice"]["kind"]
            own, opp = [before["state"]["players"][i]["battlefield"]
                        for i in (f["actor"], 1-f["actor"])]
            if f["active_seat"] == f["actor"] and f["step"] in ("main1", "main2") and "Pass" in options:
                action, = (s for s in options if s != "Pass") if len(options) == 2 else ("",)
                if action.startswith("Play "):
                    yield dict(base, family="land", phase=f["step"], p=options[action])
                if action.startswith("Cast ") and "Creature" in cards.get(action[5:], {}).get("types", []):
                    if any(c["card"] == action[5:] for c in before["state"]["players"][f["actor"]]["hand"]):
                        yield dict(base, family="creature", phase=f["step"], p=options[action])
            if kind == "choose_attacker" and len(options) == 2:
                player_creatures = [o for o in own if "power" in o]
                if len(player_creatures) != 1 or player_creatures[0]["power"] <= 0:
                    continue
                if any("power" in o and not o["tapped"] for o in opp):
                    continue
                yield dict(base, family="unblocked-attack",
                           enemy_creatures=sum("power" in o for o in opp),
                           p=sum(p for label, p in options.items() if label.startswith("Attack with ")))
            if kind == "choose_blocker" and len(options) == 2:
                attacking = [o for o in opp if o.get("attacking")]
                defenders = [o for o in own if "power" in o and not o["tapped"]]
                if len(attacking) != 1 or len(defenders) != 1:
                    continue
                attacker, blocker = attacking[0], defenders[0]
                if attacker["power"] <= 0 or blocker["power"] <= 0:
                    continue
                if not any(label == f'Block {attacker["card"]} with {blocker["card"]}' for label in options):
                    continue
                kills = blocker["power"] + attacker.get("damage", 0) >= attacker["toughness"]
                dies = attacker["power"] + blocker.get("damage", 0) >= blocker["toughness"]
                yield dict(base, family="block", kills=kills, dies=dies,
                           p=sum(p for label, p in options.items() if label.startswith("Block ")))


def summarize(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r.get("game", r.get("seed"))].append(r["p"])
    values = [p for game in groups.values() for p in game]
    a = np.asarray([(len(p), sum(p)) for p in groups.values()])
    if not len(a):
        return None
    n = round(a[:, 0].sum())
    boot = np.random.default_rng(130).integers(len(a), size=(2000, len(a)))
    sums = a[boot].sum(axis=1)
    return {"menus": n, "games": len(a), "mean": a[:, 1].sum()/n,
            "min": min(values), "max": max(values),
            "above_half": sum(p > .5 for p in values), "below_tenth": sum(p < .1 for p in values),
            "interval_95": np.quantile(sums[:, 1]/sums[:, 0], [.025, .975]).tolist()}


def play_stats(records):
    groups = defaultdict(list)
    for r in records:
        if r["family"] not in ("land", "creature", "unblocked-attack", "block"):
            continue
        group = r["family"]
        if "phase" in r:
            group += " " + r["phase"]
        if "kills" in r:
            group += f' kills={r["kills"]} dies={r["dies"]}'
        groups[group].append(r)
    return {group: summarize(rs) for group, rs in sorted(groups.items())}


def opening_stats(records, by_deck=False):
    groups = defaultdict(list)
    all_first = [r for r in records if (r.get("phase") == "announce" and r["mulls"] == 0)
                 or r.get("family") == "opening"]
    for r in all_first:
        groups[f'{r["lands"]} lands'].append(r)
        if by_deck:
            groups[f'{r["deck"]}, {r["lands"]} lands'].append(r)
    groups["all"] = all_first
    if by_deck:
        for r in records:
            if r["phase"] == "bottom" and r["mulls"] == 1 and r["hand"] == 7:
                groups[f'bottom a land after first redraw, {r["lands"]} lands'].append(r)
    return {group: summarize(rs) for group, rs in sorted(groups.items())}


if __name__ == "__main__":
    run = Path(sys.argv[1])
    result = {"Basilisk 3 play": play_stats(basilisk_play(run / "basilisk.jsonl")),
              "a5 play": play_stats(rows(run / "a5-play.jsonl")),
              "a5 openings": opening_stats(list(rows(run / "a5-openings.jsonl")))}
    native = run / "openings.jsonl"
    if native.exists() and native.stat().st_size:
        opening = list(rows(native))
        assert sum(r["phase"] == "announce" and r["mulls"] == 0 for r in opening) == 4096
        result["Basilisk 3 openings"] = opening_stats(opening, by_deck=True)
    print(json.dumps(result, indent=2, allow_nan=False))
