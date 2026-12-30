"""Exp 297: the deciding match, the bundle (model 0) against the bot it is built on (experiments/2026-12-22_297_bundle-candidate.md).
Both seats' settings come from match_297.config; the games and their file format are match_205.py's.

  decks   Mac: 500 Foundations decks none of our models or matches has seen, from 17Lands' game file: players with a win
          rate just under the pool's 60% cut-off, no draft or card list that is in the pool, only cards the pool plays,
          drawn with seed 29700 -> OUT/decks.jsonl. Chosen once: refuses to overwrite
  check   every fresh deck is dealt and played once in the engine without search; prints no score
  freeze  --time FOLDER: the timing (run_297.sh time) must have at least 90% of its pairs and take at most 1.10x the
          base's time per move. Writes OUT/plan.json: base, settings, deck list and their checksums. Refuses to change a
          plan once a match pair has been played
  files   the files the plan needs, one a line (for the Kaggle package)
  play    pairs [--from, --to) of the fixed list, as plan.json says, or --tag smoke: two pairs on open held-out decks
  read    the looks (2,000, 4,000 and 6,000 pairs) -> OUT/result.json; exits 1 when the match is over, so the queue
          skips the pairs still planned
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_205 as m  # noqa: E402
from fork_268 import POOL_TSV, ROOT  # noqa: E402
from match_247 import check_lib, play  # noqa: E402
from match_289 import need_vec  # noqa: E402
from match_297 import config, load_base  # noqa: E402
from match_305 import seat_times  # noqa: E402

OUT = Path("organic/runs/297-bundle-candidate")
GAMES = Path("draft-zero/data/17lands/game_data_public.FDN.PremierDraft.csv.gz")
BUCKETS = (0.58, 0.56)   # win-rate buckets just under the pool's 0.60; the second only if the first has too few decks
N_DECKS, SEED_DECKS, SEED = 500, 29700, 29701
MAX_SLOWER = 1.10
# pairs -> (z that ends it either way: O'Brien-Fleming, two-sided 5% over three looks; end if the score is below this)
LOOKS = {2000: (3.471, 0.500), 4000: (2.454, 0.502), 6000: (2.004, None)}
TAGS = {"match": max(LOOKS), "smoke": 2}


def sha(b):
    return hashlib.sha256(b).hexdigest()[:16]


def list_of(cards):
    return tuple(sorted((c["name"], c["count"]) for c in cards))


def do_decks(a):
    f = a.out / "decks.jsonl"
    if f.exists():
        raise SystemExit(f"{f} exists: the decks are chosen once")
    drafts, lists, names = set(), set(), set()
    for p in (POOL_TSV.parent / "decks").glob("*.json"):
        d = json.loads(p.read_text())
        drafts.add(d["notes"].split(" deck ")[1].split(":")[0])
        lists.add(list_of(d["cards"]))
        names.update(c["name"] for c in d["cards"])
    csv.field_size_limit(sys.maxsize)
    found, why = {b: {} for b in BUCKETS}, Counter()
    with gzip.open(a.games, "rt", newline="") as fh:
        rd = csv.reader(fh)
        head = next(rd)
        col = {n: i for i, n in enumerate(head)}
        deck_cols = [(i, n[5:]) for i, n in enumerate(head) if n.startswith("deck_")]
        for r in rd:
            try:
                b = round(float(r[col["user_game_win_rate_bucket"]]), 2)
            except ValueError:
                continue
            if b not in found or r[col["draft_id"]] in found[b]:   # one deck a draft: the first in the file
                continue
            cards = [{"name": n, "count": int(float(r[i]))} for i, n in deck_cols if r[i] not in ("", "0", "0.0")]
            size = sum(c["count"] for c in cards)
            bad = ("draft in the pool" if r[col["draft_id"]] in drafts else "same list in the pool" if list_of(cards) in lists
                   else "size" if not 40 <= size <= 60 else "card outside the pool" if any(c["name"] not in names for c in cards)
                   else None)
            why[bad or "usable"] += 1
            if bad is None:
                found[b][r[col["draft_id"]]] = (r[col["main_colors"]], cards)
    pick, rng = [], np.random.default_rng(SEED_DECKS)
    for b in BUCKETS:
        ids = sorted(found[b])
        k = min(N_DECKS - len(pick), len(ids))
        pick += [(b, ids[i]) for i in sorted(rng.choice(len(ids), k, replace=False))]
    print(json.dumps({"usable": {b: len(found[b]) for b in BUCKETS}, "rows": dict(why), "picked": len(pick)}), flush=True)
    if len(pick) < N_DECKS:
        raise SystemExit(f"only {len(pick)} fresh decks: use the plan's fallback, the sealed decks")
    rows = []
    for i, (b, d) in enumerate(pick):
        colors, cards = found[b][d]
        rows.append(json.dumps({"name": f"FDN_fresh_{i:03d}_{colors or 'C'}", "format": "limited",
                                "notes": f"17lands FDN PremierDraft, player win-rate bucket {b} (CC BY 4.0), exp 297", "cards": cards}))
    a.out.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(rows) + "\n")
    print(json.dumps({"decks": len(rows), "sha256": sha(f.read_bytes())}), flush=True)


def fresh(out):
    """The deck files, written out from decks.jsonl, in its order."""
    d, paths = out / "decks", []
    d.mkdir(exist_ok=True)
    for ln in (out / "decks.jsonl").read_text().splitlines():
        p = d / f"{json.loads(ln)['name']}.json"
        if not p.exists() or p.read_text() != ln:
            tmp = p.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(ln)
            tmp.rename(p)
        paths.append(p)
    return paths


def do_check(a):
    ds = fresh(a.out)
    b = load_base(a.base)
    ex = m.config("raw", b["net"], b["net"])
    deals = [(i, (i + 1) % len(ds), 1000 + i, s) for i in range(0, len(ds), 2) for s in (0, 1)]
    sc, _ = play(ds, deals, ex, 64)
    print(json.dumps({"decks": len(ds), "games_ended": 2 * len(sc)}), flush=True)


def settings(base, extra):
    """The match's Config without what may differ by machine: the network is held by its checksum."""
    ex = config(base, True, extra)
    net = ex.pop("go_net")
    return ex, net[0]


def settings_sha(ex):
    skip = ("playout_batch", "look_cache_mb", "playout_cache_mb")   # speed only, as in match_205.key
    return sha(json.dumps({k: v for k, v in ex.items() if k not in skip}, sort_keys=True).replace(str(POOL_TSV), "pool").encode())


def do_freeze(a):
    t = json.loads((a.time / "time.json").read_text())
    if t["pairs"] < 0.9 * t["planned"]:
        raise SystemExit(f"only {t['pairs']} of {t['planned']} timed pairs")
    if t["base_folder"] != a.base:
        raise SystemExit(f"timed against {t['base'] or 'a8'}, not {a.base or 'a8'}")
    if t["mean_ratio"] > MAX_SLOWER:
        raise SystemExit(f"{t['mean_ratio']}x the base's time per move, over {MAX_SLOWER}: time it with ASKS=7000 or WORLDS=48")
    ex, net = settings(a.base, t["extra"])
    b = load_base(a.base)
    plan = {"base": a.base, "net": os.path.relpath(b["net"], ROOT), "net_sha": m.sha(net), "worlds": b["worlds"],
            "extra": t["extra"], "settings_sha": settings_sha(ex), "decks_sha": sha((a.out / "decks.jsonl").read_bytes()),
            "looks": LOOKS, "seed": SEED, "timing": {k: t[k] for k in ("pairs", "mean_ratio", "mean_ratio95", "slowest_1pct_ratio")},
            "settings": ex}
    f = a.out / "plan.json"
    new = json.dumps(plan, indent=1)
    if f.exists() and f.read_text() != new and played(a.out):
        raise SystemExit("the match has begun: its plan can't change")
    f.write_text(new)
    print(json.dumps({k: v for k, v in plan.items() if k != "settings"}), flush=True)


def played(out):
    return sorted(out.rglob("match/p_*.jsonl"))


def load_plan(out):
    """plan.json, checked against the code, the network and the decks that are here."""
    p = json.loads((out / "plan.json").read_text())
    ex, net = settings(p["base"], p["extra"])
    for what, got in (("net_sha", m.sha(net)), ("settings_sha", settings_sha(ex)),
                      ("decks_sha", sha((out / "decks.jsonl").read_bytes()))):
        if got != p[what]:
            raise SystemExit(f"{what} is {got}, the plan has {p[what]}")
    return p, ex, net


def do_files(a):
    p, ex, _ = load_plan(a.out)
    base = [f for f in (Path(p["base"]) / "base.json", Path(p["base"]) / "plan.json") if p["base"] and f.exists()]
    for f in [p["net"], ex["open_rule"][0], ex["bottom_rule"][0], *base, a.out / "plan.json", a.out / "decks.jsonl"]:
        if f:   # a base may open without a rule
            print(f)


def do_play(a):
    if sys.platform.startswith("linux"):
        need_vec()
    p, ex, net = load_plan(a.out)
    check_lib([k for k in ex if k != "search"])
    m.config = lambda kind, n0, n1, rows=128: dict(ex, go_net=[str(n0), str(n1)])
    decks = "open"
    if a.tag == "match":
        ds, decks = fresh(a.out), "fresh-" + p["decks_sha"]
        m.held_out = lambda which: ds
    print(json.dumps({"tag": a.tag, "pairs": [a.from_, a.to], **{k: p[k] for k in ("net_sha", "settings_sha", "decks_sha")}}), flush=True)
    m.do_play(argparse.Namespace(kind="search", net0=net, net1=net, tag=a.tag, out=a.out / "s", decks=decks,
                                 pairs=TAGS[a.tag], seed=SEED, from_=a.from_, to=a.to or TAGS[a.tag], workers=a.workers,
                                 hours=a.hours))


def judge(by, look):
    """by: pair -> score. Every look up to `look` is read in order, each on its own first pairs."""
    res = {"looks": [], "verdict": "play on"}
    for n, (z, fut) in LOOKS.items():
        if n > look:
            break
        x = [by[k] for k in range(n) if k in by]
        if len(x) < 0.97 * n:
            raise SystemExit(f"only {len(x)} of the first {n} pairs are here")
        q = m.score(x, z)   # the range is the one the rule uses
        t = (q["score"] - 0.5) / q["se"]
        v = "keep" if t > z else "discard" if t < -z else "stop: no gain" if fut and q["score"] < fut else None
        if v is None and n == max(LOOKS):
            v = "inconclusive"
        res["looks"].append({**q, "planned": n, "z": round(t, 2), "z_needed": z, "verdict": v or "play on"})
        if v:
            res["verdict"] = v
            break
    return res


def do_read(a):
    by, keys, rows = {}, set(), []
    for f in played(a.out):   # the Mac's and every Kaggle session's
        for r in m.rows_of(f):
            keys.add(r["key"])
            if r["pair"] in by:
                if by[r["pair"]] != r["score"]:
                    print(f"pair {r['pair']}: two machines, two scores ({by[r['pair']]}, {r['score']}); first kept", flush=True)
                continue
            by[r["pair"]] = r["score"]
            rows.append(r)
    if len(keys) != 1:
        raise SystemExit(f"{len(keys)} different matches under {a.out}")
    res = {"key": keys.pop(), "pairs_here": len(by), "time": seat_times(rows), **judge(by, a.look)}
    (a.out / "result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res), flush=True)
    if res["verdict"] != "play on" and a.look < max(LOOKS):
        raise SystemExit(f"match over at this look: {res['verdict']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["decks", "check", "freeze", "files", "play", "read"])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--base", default="", help="as match_297.py's")
    ap.add_argument("--time", type=Path, help="freeze: the timing's folder")
    ap.add_argument("--games", type=Path, default=GAMES)
    ap.add_argument("--tag", choices=list(TAGS), default="match")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--hours", type=float, default=9.0)
    ap.add_argument("--look", type=int, choices=list(LOOKS), default=max(LOOKS))
    a = ap.parse_args()
    {"decks": do_decks, "check": do_check, "freeze": do_freeze, "files": do_files, "play": do_play, "read": do_read}[a.mode](a)


if __name__ == "__main__":
    main()
