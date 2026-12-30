#!/usr/bin/env python3
"""Packs the next long Kaggle T4 sessions, on exp 355's package. Pushes nothing by itself; each session needs approval.

  kaggle_next.py pack OUT --user U --plan go-on --resume mtg-rl-355-a-k --need-games N [--name mtg-rl-308-b] [--pick 0.33]
      exp 308: goes on from 355's last save (optimizer state, checks and learning curve included), half of the games on each set
  kaggle_next.py pack OUT --user U --plan wide --start nets/312/wide.pt --floor N [--name mtg-rl-312-a] [--pick 0.33]
      exp 312: a new run from the widened network. Its second session: --resume mtg-rl-312-a-k --need-games N
      --floor: about 0.75 of the games an hour that a T4 was timed at with this network. It has no default: an untimed run could waste a session
Then, as for 355: kaggle datasets create -p OUT/dataset; wait for "ready"; kaggle kernels push -p OUT/kernel --accelerator NvidiaTeslaT4.

Run it in 355's launch checkout (branch claude/355-launch), with these copied in from top/main: this file, watch_next.py, score_next.py,
widen_312.py and matches/{308-go-on,312-wide}.json. Engine, deck lists, self-check, saves,
time limit and stop rules are 355's. A session ends by time, never by a number of games, unless --goal is given.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import kaggle_355 as K  # noqa: E402

k = K.k
LR = {"go-on": 1.5e-4, "wide": 1.0e-4}   # wide: measured on a processor, exp 312's report
# wide: decks and games of its own (355's seeds would deal its start the decks it has just trained on), and a check on new cards that only stops a
# broken run: this start knows those cards already, so 355's mark of 0.50 would stop a healthy run now and then
OWN = {"go-on": [], "wide": ["--seed", "312000", "--gate2-min", "0.49"]}
NAME = {"go-on": "mtg-rl-308-b", "wide": "mtg-rl-312-a"}
GOAL = 50_000_000


def pack(a):
    args = ["--play-threads", "4", "--fdn-share", str(a.fdn_share), "--lr", str(a.lr or LR[a.plan]), *(["--pick", str(a.pick)] if a.pick else []), *OWN[a.plan], *a.more]
    K.ENV["FLOOR_GAMES"] = str(a.floor or K.FLOOR)
    if a.plan == "wide":
        K.ENV["MATCH_S"] = "5400"   # 10,000 pairs between two wide networks on four slow cores: 40 to 45 minutes (estimate)
    given = k.SETUP.read_text()
    if a.plan == "wide":   # the machine reads setup_355.json, so the package's copy names the new start; this checkout's is put back
        s = json.loads(given)
        s.update(start=a.start, start_sha256=k.sha(k.ROOT / a.start), start_what="exp 312: a trained network widened by widen_312.py, optimizer state included")
        k.SETUP.write_text(json.dumps(s, indent=1) + "\n")
    try:
        K.pack(a.out, a.user, a.name or NAME[a.plan], a.resume, a.need_games, a.limit_h, goal=a.goal, args=args, copy_s=a.copy_s)
    finally:
        k.SETUP.write_text(given)
    run = a.out / "kernel/run.py"
    text = run.read_text()
    assert text.count('"organic/watch_355.py"') == 1, "kaggle_355_box.py has changed"
    run.write_text(text.replace('"organic/watch_355.py"', '"organic/watch_next.py"'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["pack"])
    ap.add_argument("out", type=Path)
    ap.add_argument("--user", required=True)
    ap.add_argument("--plan", required=True, choices=list(LR))
    ap.add_argument("--start", default="", help="wide: the widened network, inside this checkout")
    ap.add_argument("--name", default="", help="a name never used before")
    ap.add_argument("--resume", default="", help="an earlier session's kernel")
    ap.add_argument("--need-games", type=int, default=0)
    ap.add_argument("--fdn-share", type=float, default=0.5)
    ap.add_argument("--lr", type=float, default=0.0)
    ap.add_argument("--pick", type=float, default=0.0)
    ap.add_argument("--floor", type=int, default=0)
    ap.add_argument("--goal", type=int, default=GOAL)
    ap.add_argument("--limit-h", type=float, default=K.LIMIT_H)
    ap.add_argument("--copy-s", type=int, default=600)
    ap.add_argument("--more", nargs=argparse.REMAINDER, default=[], help="rehearsals, last: further options of watch_next.py")
    a = ap.parse_args(argv)
    if a.plan == "go-on" and not a.resume:
        ap.error("--plan go-on needs --resume, 355's kernel: without it the run would start again from 355's start")
    if bool(a.resume) != bool(a.need_games):
        ap.error("--resume and --need-games go together")
    if (a.plan == "wide") != bool(a.start):
        ap.error("--start goes with --plan wide, in every session of it")
    if a.plan == "wide" and not a.floor:
        ap.error("--plan wide needs --floor: time the network on a T4 first")
    K.x.apply()
    k.configure()
    pack(a)


if __name__ == "__main__":
    main()
