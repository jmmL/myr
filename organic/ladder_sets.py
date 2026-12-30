"""The raw anchor ladder on every set of organic/formats.json (AGENTS.md: queue the raw ladder on every crowning). A joint bot without search,
with its opening rules, plays the networks of our earlier bots, 2,000 seat-swapped pairs each, seed 21625:

  Foundations  a3, a4, a5, a6, a7 (also a8's network) and a9, on the decks and deals of every earlier ladder
  MH3          a7 (never saw an MH3 card), M2 (exp 234), J2 (239) and K2 (301), on MH3's held-out decks

One engine plays both networks of a game, so the older ones are first rewritten in the joint format (organic/pad_217.py,
convert_227.py). That only adds empty rows and inputs: on 24 Dec a3, a5, a6, a7 and a9 each played 300 Foundations games
exactly as in their own format, so these rows compare with the old ones. An engine takes only a network with a row for each of
its cards, and a network's file holds numbers worked out from the engine's card rules, so there is a folder of copies for each
card list and its rules (joint-anchors/cards-ROWS-HASH), made when it is first needed. A stored .orgw with the right number of
rows is taken as it is: the network as it was crowned. Copies made before 30 Dec 2026 lie in joint-anchors/ itself; a9.json and
a10.json still name the one there, which only engines of that time can play.

  ladder_sets.py anchors [--only a7,c1]     writes the networks a ladder will play (default: ONLY, as run_sets.sh has it, or every anchor); done ones
                                            are kept, and `run` makes those that are missing
  ladder_sets.py run --bot organic/bots/B.json [--sets fdn,mh3] [--only a7,c1] [--pairs 2000] [--out DIR]     default: every set
Resumable by anchor. Writes DIR/<set>-<anchor>.json, DIR/result.json and DIR/anchor_rows.tsv for experiments/ANCHOR_LADDER.tsv.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("DECK_RESULTS", "0")
import formats as F  # noqa: E402
import match_sets as M  # noqa: E402
import search_248 as s248  # noqa: E402
import slices  # noqa: E402
from anchor_280 import decks as fdn_decks, paired_deals  # noqa: E402
from card_rows import engine  # noqa: E402
from env import run_decks  # noqa: E402
from match_205 import sha  # noqa: E402

ROOT = M.ROOT
OUT = ROOT / "organic/runs/joint-anchors"
OLD = {   # Foundations format, to be rewritten
    "a3": "organic/runs/055-wide/final.pt", "a4": "organic/runs/074-a4/A/final.pt", "a5": "organic/runs/080-a5/L/final.pt",
    "a6": "organic/runs/098-judge-credit/kaggle/J/final.pt", "a7": "organic/runs/170-retrain-corrected/pick/final.pt",
    "a9": "organic/runs/305-crown-206/final/net.pt"}
JOINT = {   # already in the joint format: the file the engine reads, and the one it is made from, for an engine with more cards
    "M2": ("organic/runs/234-mh3-adaptation/M2/final.orgw", "organic/runs/234-mh3-adaptation/M2/final.pt"),
    "J2": ("organic/runs/239-mh3-joint/J2/final.orgw", "organic/runs/239-mh3-joint/J2/final.pt"),
    "K2": ("organic/runs/301-mh3-joint-more/K2/final.orgw", "organic/runs/301-mh3-joint-more/K2/final.pt")}
CROWNS = {   # later crowns, the same two files, both in git: played only when --only names them, so the cheap gate stays as it was
    "c1": ("organic/bots/345/avg5-27dec.orgw", "organic/bots/339/avg334.pt"),
    "c2": ("organic/bots/355/net.orgw", "organic/bots/355/avg5.pt")}
ANCHORS = {k: tuple(v["anchors"]) for k, v in F.FORMATS.items()}   # weakest first
SEED = 21625
FDN_RUN = ROOT / F.FORMATS["fdn"]["ladder_deals"]   # the deck list of every earlier Foundations ladder


def card_rows(net):
    """How many cards a network in the engine's format knows (its first row stands for no card)."""
    with open(net, "rb") as f:
        head = f.read(10)
        if head[:6] != b"ORGW1\n":
            raise SystemExit(f"{net} isn't a network in the engine's format")
        return json.loads(f.read(int.from_bytes(head[6:], "little")))["tensors"]["card"][1][0]


@functools.cache
def here():
    """(rows, folder) for the cards of the engine in use, and its rules for them."""
    _, names, tables = engine()
    h = hashlib.sha256(json.dumps(names).encode())
    for k in sorted(tables):
        h.update(k.encode() + np.ascontiguousarray(tables[k]).tobytes())
    return len(names) + 1, OUT / f"cards-{len(names) + 1}-{h.hexdigest()[:8]}"


def build(names, asked=False):
    """Writes the copies of these older networks that aren't there yet, for the engine in use. asked: named one by one, so none may be missing."""
    rows, out = here()
    out.mkdir(parents=True, exist_ok=True)
    joint = {**os.environ, "ORGANIC_SET": F.ORGANIC_SET, "ORGANIC_PLCTR": "1"}
    plain = {k: v for k, v in joint.items() if k not in ("ORGANIC_SET", "ORGANIC_PLCTR")}

    def py(env, *args):
        subprocess.run([sys.executable, *map(str, args)], check=True, env=env, cwd=ROOT, stdout=subprocess.DEVNULL)
    for name in names:
        dst = out / f"{name}.orgw"
        if dst.exists():
            continue
        ready, source = (JOINT | CROWNS).get(name) or (None, OLD[name])
        with tempfile.TemporaryDirectory(dir=out) as t:
            net, tmp = Path(t) / "net.pt", Path(t) / "net.orgw"
            if ready and (ROOT / ready).exists() and card_rows(ROOT / ready) == rows:
                shutil.copy(ROOT / ready, tmp)
            elif not (ROOT / source).exists():
                if asked:
                    raise SystemExit(f"{name}: {source} is not here (organic/bots/crowned/README.md says where each network is kept)")
                print(f"{name}: {source} is not here, left out", flush=True)
                continue
            else:
                if ready:
                    py(joint, "organic/card_rows.py", "widen", ROOT / source, net)
                else:
                    pad = Path(t) / "pad.pt"
                    py(plain, "organic/pad_217.py", ROOT / source, pad, "--from", "fdn", "--to", F.ORGANIC_SET)
                    py({**plain, "ORGANIC_SET": F.ORGANIC_SET}, "organic/convert_227.py", pad, net, "--card-x", "--plctr")
                py(joint, "organic/export_go.py", net, tmp)
            if card_rows(tmp) != rows:
                raise SystemExit(f"{name}: {card_rows(tmp)} card rows, the engine has {rows}")
            tmp.replace(dst)
        print(f"{name}: {dst.relative_to(ROOT)} ({sha(dst)})", flush=True)


def do_anchors(a):
    only = a.only or os.environ.get("ONLY", "")
    build(dict.fromkeys(n for s in F.SETS for n in rivals(s, only)), bool(only))


def held_out(side):
    # the old ladder's Foundations deals (FDN_RUN) were on the old pool, which lacks draftable cards
    return M.eval_decks(side, "open"), f"{F.FORMATS[side]['code']} held-out decks"


def play(ds, deals, ex, trace):
    """-> one record a pair (match_sets.play_pairs), many pairs in one engine."""
    rows = []
    for k in range(0, len(deals), 2 * M.RAW_CHUNK):
        rows += M.play_pairs(ds, deals[k:k + 2 * M.RAW_CHUNK], ex, trace)
    return rows


def rung(ds, deals, new, anchor, trace, more=None):
    """more: engine settings the bot plays with even without search (raw_settings in its file)."""
    ex = {**(more or {}), "search": True, "deal_rng": True, "playout_rows": 0, "go_net": [str(ROOT / new["net"]), str(anchor)]}
    rules = {k: [str(ROOT / new[k]), ""] for k in ("open_rule", "bottom_rule") if new[k]}
    t = time.time()
    rows = play(ds, deals, {**ex, **rules}, trace)
    r = M.summary(rows, 1.96)
    r.pop("time")
    r["scores"] = [None if x["score"] is None or x["stopped"] else x["score"] for x in rows]   # by pair, for gate.py
    if rules:   # the same deals without the rules: what they add against this anchor
        d = [x["score"] - y["score"] for x, y in zip(rows, play(ds, deals, ex, trace)) if None not in (x["score"], y["score"])]
        r["rule_gain"], r["rule_gain_ci95"] = float(np.mean(d)), float(1.96 * np.std(d, ddof=1) / len(d) ** 0.5)
    return {**r, "anchor_net": sha(anchor), "wall_min": round((time.time() - t) / 60, 2)}


def pooled(results):
    """A pair's score averaged over the anchors (all are dealt the same pairs); a pair one of them couldn't play is None."""
    return [None if None in x else sum(x) / len(x) for x in zip(*(r["scores"] for r in results))]


def ladder_slices(side, rows, pairs):
    """The bot's score against the anchors together, by the colours and the speed of the decks."""
    got = [r for (s, _), r in rows.items() if s == side]
    if not got or any("scores" not in r for r in got):
        return {"skipped": "no anchor played, or results from before the scores were kept"}
    try:
        ds, _ = held_out(side)
        deals = paired_deals(pairs, len(ds), SEED)
        return slices.cut(side, ds, [(x, ds[deals[2 * i][0]], ds[deals[2 * i][1]]) for i, x in enumerate(pooled(got)) if x is not None])
    except (OSError, KeyError, ValueError, IndexError) as e:
        return {"skipped": f"{type(e).__name__}: {e}"}


def order(rows, side):
    """Pairs of anchors in the wrong order beyond luck: the bot should score less against the later one."""
    r = [(n, rows[side, n]) for n in ANCHORS[side] if (side, n) in rows]
    return [f"{x} {a['score']:.3f} < {y} {b['score']:.3f}" for (x, a), (y, b) in zip(r, r[1:]) if a["high95"] < b["low95"]]


def rivals(side, only):
    """The older networks to play on a set: all of its anchors, or those named in `only` (a crown counts for every set)."""
    if not only:
        return list(ANCHORS[side])
    names = only.split(",")
    if unknown := sorted(set(names) - {*CROWNS, *(n for v in ANCHORS.values() for n in v)}):
        raise SystemExit(f"--only: no older network called {', '.join(unknown)}")
    return [n for n in (*ANCHORS[side], *CROWNS) if n in names]


def do_run(a):
    bot = json.loads(Path(a.bot).read_text())
    out = Path(a.out or ROOT / "organic/runs" / f"ladder-{bot['name']}")
    out.mkdir(parents=True, exist_ok=True)
    rows, tsv, more = {}, [], bot.get("raw_settings", {})
    sets = a.sets.split(",") if a.sets else list(F.SETS)
    for side in sets:
        new = M.bot(a.bot, side)
        M.check_lib({k: 1 for k in ("open_rule", "bottom_rule", "deal_rng", *more)})
        build(rivals(side, a.only), bool(a.only))
        ds, what = held_out(side)
        deals = paired_deals(a.pairs, len(ds), SEED)
        me = json.dumps([sha(ROOT / new["net"]), *(sha(ROOT / new[k]) if new[k] else "" for k in ("open_rule", "bottom_rule")), a.pairs, *([more] if more else []), sha(ROOT / M.open_list(side)),
                        *([sha(ROOT / M.F.FORMATS[side]["sealed"]["lists"])] if "lists" in M.F.FORMATS[side].get("sealed", {}) else [])])
        for name in rivals(side, a.only):
            net = here()[1] / f"{name}.orgw"
            if not net.exists():
                continue   # build() said why
            if sha(net) == sha(ROOT / new["net"]):
                continue   # the bot itself
            f = out / f"{side}-{name}.json"
            if not f.exists() or (had := json.loads(f.read_text()))["bot"] != me or "scores" not in had or had["anchor_net"] != sha(net):
                f.write_text(json.dumps({"bot": me, **rung(ds, deals, new, net, out / "trace.jsonl", more)}, indent=1))
            r = rows[side, name] = json.loads(f.read_text())
            gain = f"  rules {r['rule_gain']:+.4f} +- {r['rule_gain_ci95']:.4f}" if "rule_gain" in r else ""
            print(f"{side.upper()} {bot['name']} v {name}: {r['score']:.4f} +- {r['ci95']:.4f}{gain}  refused {r['refused']}  {r['wall_min']} min"
                  + "".join(f"  WARNING {w}" for w in r["no_verdict"]), flush=True)
            tsv.append(f"{bot['name']} raw{' on MH3' if side == 'mh3' else ''}\t{name} raw\traw, no search, {what}, seed {SEED} (joint engine, Go seats)\t"
                       f"{r['pairs']}\t{r['score']:.4f}\t{r['ci95']:.4f}\t{'/'.join(map(str, r['sweep_split_loss']))}\t{a.exp_id}")
    by_set = {side: ladder_slices(side, rows, a.pairs) for side in sets}
    slices.show(by_set, least=50)
    wrong = {s: order(rows, s) for s in sets}
    print("order of the anchors:", wrong if any(wrong.values()) else "as expected", flush=True)
    (out / "result.json").write_text(json.dumps({"rows": {f"{s}-{n}": {k: v for k, v in r.items() if k != "scores"} for (s, n), r in rows.items()},
                                                "slices": by_set, "wrong_order": wrong}, indent=1))
    (out / "anchor_rows.tsv").write_text("\n".join(tsv) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["anchors", "run"])
    ap.add_argument("--bot", default="")
    ap.add_argument("--sets", default="", help=f"default: {','.join(F.SETS)}")
    ap.add_argument("--only", default="", help="play only these older networks, e.g. a7,c1 (default: every anchor)")
    ap.add_argument("--pairs", type=int, default=2000)
    ap.add_argument("--out", default="")
    ap.add_argument("--exp-id", default="-", help="the registered experiment, for the ladder table")
    a = ap.parse_args()
    if a.mode == "run" and not a.bot:
        ap.error("run needs --bot")
    os.environ.setdefault("ORGANIC_SET", F.ORGANIC_SET)   # both sets' cards, also without run_sets.sh
    os.environ.setdefault("ORGANIC_PLCTR", "1")
    {"anchors": do_anchors, "run": do_run}[a.mode](a)


if __name__ == "__main__":
    main()
