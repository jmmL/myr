#!/usr/bin/env python3
"""Averages the weights of several saves of one run, each with the same say (exp 341: the average of the last five played 1.0 point better than the
last save). What a run hands on to be judged and played is this average; training goes on from the last save itself, which has the optimizer's state.

  avg_saves.py OUT.pt SAVE.pt SAVE.pt ...
  avg_saves.py OUT.pt --run RUN [RUN2 ...] [--last 5] [--every 250000]     the last five saves about 250,000 games apart, of the trainer's folder
                                                                          (a run that went on in new folders: all of them, in order)
A run too short for that spacing gets five saves over its last half."""
import argparse
import json
from pathlib import Path

import torch


def average(out, files):
    saves = [torch.load(f, map_location="cpu", weights_only=False) for f in files]
    first = saves[0]["state"]
    if any(s["cfg"] != saves[0]["cfg"] or s["state"].keys() != first.keys() for s in saves):
        raise SystemExit("[avg] the saves are not of one kind of network")
    if any(torch.equal(saves[i]["state"][k], saves[j]["state"][k]) for k in ("cards.ids.weight",) for i in range(len(saves)) for j in range(i)):
        raise SystemExit("[avg] two of the saves are the same")
    state = {k: torch.stack([s["state"][k].double() for s in saves]).mean(0).to(v.dtype) if v.is_floating_point() else v for k, v in first.items()}
    torch.save({"cfg": saves[-1]["cfg"], "state": state, "extra": {"averaged": [str(f) for f in files]}}, out)
    print(f"[avg] {out}: {len(files)} saves")


def last_spaced(saves, last=5, every=250_000):
    """Of [(games so far, file)], the last one and those nearest to `every`, 2 x `every`, ... games before it."""
    saves = sorted(dict(saves).items())   # one file for each count
    if len(saves) < last:
        raise SystemExit(f"[avg] {len(saves)} saves, {last} needed")
    end = saves[-1][0]
    every = min(every, end / 2 / (last - 1))
    got = []
    for k in range(last):
        left = [s for s in saves if s not in got]
        got.append(min(left, key=lambda s: abs(s[0] - (end - k * every))))
    return sorted(got)


def saves_of(runs):
    """[(games since the first folder's start, file)] of the trainer's folders, by their logs."""
    out, before = [], 0
    for run in map(Path, runs):
        games = {r["update"]: r["games"] for r in map(json.loads, (x for x in open(run / "log.jsonl") if x.startswith('{"update"')))}
        if not games:
            continue
        out += [(before + games[u], str(p)) for p in (run / "ckpt").glob("u*.pt") if (u := int(p.stem[1:])) in games]
        if (run / "final.pt").exists():
            out.append((before + max(games.values()), str(run / "final.pt")))
        before += max(games.values())
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("saves", nargs="*")
    ap.add_argument("--run", nargs="+")
    ap.add_argument("--last", type=int, default=5)
    ap.add_argument("--every", type=float, default=250_000)
    a = ap.parse_args()
    if bool(a.run) == (len(a.saves) > 1) or a.last < 2 or (a.run and a.saves):
        ap.error("two saves or more, or --run")
    files = a.saves
    if a.run:
        picked = last_spaced(saves_of(a.run), a.last, a.every)
        print("[avg] saves at", ", ".join(f"{g:,}" for g, _ in picked), "games")
        files = [f for _, f in picked]
    average(a.out, files)
