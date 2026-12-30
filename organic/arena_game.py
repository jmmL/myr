"""Plays the arena's bot with a random player over HTTP and records how long each of its replies takes.

  play  --server URL --set FDN|MH3 --bot NAME --seeds 1-4 --out FILE.jsonl [--limit 900]   one line per game
  read  OLD.jsonl NEW.jsonl    same seeds on two arenas: the waits, and their ratio where the games are still the same

The seed fixes the decks, the deal and the random player, so two arenas play the same game until the bot's move differs.
"""
import argparse
import hashlib
import json
import math
import random
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "play"))
from llm_seat import http  # noqa: E402


def one(a, seed):
    S, rng = a.server, random.Random(seed)
    ds = sorted(d["id"] for d in http("GET", S + "/api/decks") if ("MH3" in d["id"]) == (a.set == "MH3"))
    body = {"format": "constructed", "bot_policy": a.bot, "mulligans": 2, "human_deck": rng.choice(ds), "bot_deck": rng.choice(ds), "seed": 7000 + seed}
    g = http("POST", S + "/api/games", body)
    if g.get("seed") != body["seed"]:
        raise SystemExit(f"the server ignored the seed: {g.get('seed')}")
    t, k, tok = g["table"], g["match"], g["token"]
    base = f"{S}/api/sbv2/v1/tables/{t}/matches/{k}"
    t0 = sent = time.time()
    last, v, steps, refused, cut = None, {}, [], [], None
    while time.time() - t0 < a.limit:
        req = (http("GET", base + "/state", token=tok) or {}).get("request")
        if not req or req["request_id"] == last:
            try:
                v = http("GET", f"{S}/api/tables/{t}/matches/{k}/view", token=tok)
            except urllib.error.HTTPError:
                v = {}
            if v.get("over"):
                break
            time.sleep(0.02)
            continue
        wait = time.time() - sent
        c = req["decision"]["candidates"]
        if not c:   # a question with its own screen (how many counters): this player can't answer it; the waits so far still count
            cut = req["decision"].get("kind") or req["decision"].get("type") or "no list of answers"
            break
        lab = ((req["decision"].get("extensions") or {}).get("x_gorge_human_v1") or {}).get("labels") or {}
        names = [str(lab.get(str(x["candidate_id"]), "")) for x in c]
        steps.append([hashlib.sha1(json.dumps(names).encode()).hexdigest()[:10], round(wait, 3)])
        act = [i for i, n in enumerate(names) if "pass" not in n.lower()] or list(range(len(c)))
        last, sent = req["request_id"], time.time()
        try:
            http("POST", base + "/send", {"request_id": last, "candidate_id": c[rng.choice(act)]["candidate_id"]}, token=tok)
        except urllib.error.HTTPError as e:
            refused.append([e.code, e.read()[:150].decode(errors="replace")])
    return {"seed": seed, "set": a.set, "bot": a.bot, "table": t, "over": v.get("over"), "winner": v.get("winner"), "my_seat": g["seat"],
            "turn": v.get("turn"), "cut_short": cut, "refused": refused, "wall_s": round(time.time() - t0, 1), "steps": steps}


def waits(steps):
    return [w for _, w in steps if w > 0.15]   # shorter: the bot had no search to do


def play(a):
    lo, _, hi = a.seeds.partition("-")
    bad = 0
    with open(a.out, "a") as f:
        for s in range(int(lo), int(hi or lo) + 1):
            r = one(a, s)
            f.write(json.dumps(r) + "\n")
            f.flush()
            w = sorted(waits(r["steps"]))
            ok = bool(r["over"] or r["cut_short"]) and not r["refused"] and len(w) > 0
            bad += not ok
            print(json.dumps({**{k: v for k, v in r.items() if k != "steps"}, "decisions": len(r["steps"]), "bot_waits": len(w),
                              "median_s": w[len(w) // 2] if w else None, "max_s": w[-1] if w else None, "ok": ok}), flush=True)
    if bad:
        raise SystemExit(f"{bad} games did not finish, had a refused move, or showed no search")


def read(a):
    x, y = ({(r["set"], r["seed"]): r["steps"] for r in map(json.loads, Path(p).read_text().splitlines())} for p in a.files)
    for st in ("FDN", "MH3"):
        logs, sums, n = [], [0.0, 0.0], 0
        all_ = [[w for (s, _), v in z.items() if s == st for w in waits(v)] for z in (x, y)]
        for key in sorted(k for k in x if k in y and k[0] == st):
            n += 1
            for (h, w), (h2, w2) in zip(x[key], y[key]):
                if h != h2:
                    break
                if max(w, w2) > 0.15:
                    logs.append(math.log(w2 / w))
                    sums[0] += w
                    sums[1] += w2
        if not logs:
            continue
        m = sum(logs) / len(logs)
        se = (sum((q - m) ** 2 for q in logs) / max(len(logs) - 1, 1) / len(logs)) ** 0.5
        print(json.dumps({"set": st, "games": n, "same_waits": len(logs), "typical_ratio": round(math.exp(m), 3),
                          "range95": [round(math.exp(m + k * se), 3) for k in (-1.96, 1.96)], "sum_ratio": round(sums[1] / sums[0], 3),
                          "mean_wait_s": [round(sum(q) / len(q), 2) if q else None for q in all_],
                          "over_3s": [sum(w > 3 for w in q) for q in all_], "waits": [len(q) for q in all_]}), flush=True)


ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
sub = ap.add_subparsers(dest="mode", required=True)
p = sub.add_parser("play")
p.add_argument("--server", required=True)
p.add_argument("--set", choices=["FDN", "MH3"], required=True)
p.add_argument("--bot", required=True)
p.add_argument("--seeds", default="1")
p.add_argument("--out", required=True)
p.add_argument("--limit", type=float, default=900)
p = sub.add_parser("read")
p.add_argument("files", nargs=2)
if __name__ == "__main__":
    a = ap.parse_args()
    {"play": play, "read": read}[a.mode](a)
