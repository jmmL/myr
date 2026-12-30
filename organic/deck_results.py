"""Per-game deck results, collected as a side effect of every match that goes through organic/rollout.py
(evaluate, evaluate_search, head_to_head: playout_eval.py, the Kaggle runner, ...).

Purpose (2026-12-14): store which decks won, without special runs, to see which decks play strong or weak and which
deck pairings are lopsided. One JSON line per game:

  {"batch": id of the evaluate call, "t": unix time, "src": script, "tag": --tag if any,
   "m0": the learner model (--ckpt), "m1": the other side (--opp-ckpt, --vs, or the built-in opponent),
   "deal": index in the batch, "d0": deck in seat 0, "d1": deck in seat 1, "seed": deal seed,
   "learner": seat m0 played, "winner": 0 / 1 for the winning seat, -1 for a draw or a game stopped early}

Seat 0 always gets the deal's first deck. In a seat-swapped pair (same d0, d1, seed; learner 0 then 1) the same seat
winning both games means the deck won whoever played it: a "deck sweep". organic/deck_report.py summarises.

Where it goes: $DECK_RESULTS if set ("0" or "off" turns it off); on Kaggle /kaggle/working/deck_results.jsonl (it
comes home with the kernel's output); otherwise runs/deck_results/deck_results.jsonl at the repo root. Logging never
stops a match: an error is printed and the match goes on.
"""
import fcntl
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = "deck_results.jsonl"


def path():
    env = os.environ.get("DECK_RESULTS", "")
    if env.lower() in ("0", "off", "no", "false"):
        return None
    if env:
        return Path(env)
    if Path("/kaggle/working").is_dir():
        return Path("/kaggle/working") / FILE
    return ROOT / "runs" / "deck_results" / FILE


def _arg(name):
    a = sys.argv
    for i, x in enumerate(a):
        if x == name and i + 1 < len(a):
            return a[i + 1]
        if x.startswith(name + "="):
            return x.split("=", 1)[1]
    return ""


def _models(opp):
    m0 = _arg("--ckpt") or _arg("--model") or ""
    m1 = _arg("--opp-ckpt") or _arg("--opp") or ""
    vs = _arg("--vs")
    if not m1:
        builtin = {1: "random", 2: "heuristic", 3: "g011"}  # env.OPP_RANDOM, OPP_HBOT, OPP_NET; OPP_SELF (0) = m0
        m1 = {"g011": "g011", "tree": m0, "playout": m0}.get(vs, vs) if vs else builtin.get(opp, m0)
    return m0, m1


def record(decks, deals, winners, opp=None):
    """decks: the deck paths the Env was given; deals: (a, b, seed, learner, ...) per deal; winners: {deal: seat}
    with -1 for a draw or a stopped game."""
    p = path()
    if p is None or not deals:
        return
    try:
        m0, m1 = _models(opp)
        head = {"batch": uuid.uuid4().hex[:12], "t": int(time.time()), "src": Path(sys.argv[0]).name,
                "tag": _arg("--tag"), "m0": m0, "m1": m1}
        lines = []
        for i, d in enumerate(deals):
            if i not in winners:
                continue
            lines.append(json.dumps({**head, "deal": i, "d0": Path(str(decks[d[0]])).stem,
                                     "d1": Path(str(decks[d[1]])).stem, "seed": int(d[2]), "learner": int(d[3]),
                                     "winner": int(winners[i])}, separators=(",", ":")))
        if not lines:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write("\n".join(lines) + "\n")
            fcntl.flock(f, fcntl.LOCK_UN)
    except Exception as e:  # never cost a match its result
        print(f"deck_results: not logged ({e!r})", file=sys.stderr, flush=True)
