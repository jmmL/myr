"""Summarise how a policy plays, from dzgorge-trace output (DZ_TRACE) and its games JSONL.

    python tools/trace_report.py TRACE.jsonl GAMES.jsonl [--side A] [--cards GORGE/.cards/cardsfolder] [--examples N]

Reads the decisions of one side (A by default) and reports: results, instant-speed casting (when, whose turn),
attacks, targeting own permanents, near-tied search decisions, value calibration and the network prior's
agreement with the search.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict

OWN_EARLY = {"untap", "upkeep", "draw"}


def card_types(cardsfolder: str) -> dict[str, str]:
    out = {}
    for root, _, files in os.walk(cardsfolder):
        for f in files:
            if not f.endswith(".txt"):
                continue
            name = types = None
            flash = False
            with open(os.path.join(root, f), errors="replace") as fh:
                for line in fh:
                    if line.startswith("Name:") and name is None:
                        name = line[5:].strip()
                    elif line.startswith("Types:") and types is None:
                        types = line[6:].strip()
                    elif line.startswith("K:Flash"):
                        flash = True
            if name and types:
                out[name] = types + (" Flash" if flash else "")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("trace")
    ap.add_argument("games")
    ap.add_argument("--side", default="A")
    ap.add_argument("--cards", default=os.path.expanduser("~/Projects/mtg-rl/gorge-dz/.cards/cardsfolder"))
    ap.add_argument("--examples", type=int, default=6)
    a = ap.parse_args()

    games = {g["game"]: g for g in map(json.loads, open(a.games))}
    trace = [t for t in map(json.loads, open(a.trace)) if t["side"] == a.side]
    types = card_types(a.cards)

    # results
    done = [g for g in games.values() if g["result"] in ("A", "B", "draw")]
    wins = sum(1 for g in done if g["result"] == a.side)
    print(f"== {a.side}: {wins}/{len(done)} wins ({wins / max(1, len(done)):.1%}), "
          f"mean turns {sum(g['turns'] for g in done) / max(1, len(done)):.1f}, "
          f"stalls/errors {len(games) - len(done)}")
    mull = sum(g["mull"][g["side"].index(a.side)] for g in done)
    print(f"   mulligans {mull} in {len(done)} games")

    # instant-speed casts
    when = Counter()
    early_examples = []
    for t in trace:
        for lab in t.get("chosen") or []:
            m = re.match(r"Cast (.+?)(?: \(|$)", lab)
            if not m:
                continue
            name = m.group(1)
            ty = types.get(name, "")
            if "Instant" not in ty and "Flash" not in ty:
                continue
            mine = t["active"] == t["seat"]
            if not mine:
                bucket = "opp turn: " + ("combat" if "attack" in t["step"] or "block" in t["step"] or "damage" in t["step"]
                                         else t["step"])
            elif t["step"] in OWN_EARLY:
                bucket = "own turn: upkeep/draw"
                if len(early_examples) < a.examples:
                    early_examples.append((t["game"], t["turn"], t["step"], name, t["life"]))
            else:
                bucket = "own turn: " + t["step"]
            when[bucket] += 1
    tot = sum(when.values())
    print(f"\n== instant-speed casts: {tot}")
    for k, v in when.most_common():
        print(f"   {v:5d} {v / max(1, tot):6.1%}  {k}")
    if early_examples:
        print("   e.g. own upkeep/draw:", "; ".join(f"g{g} t{tu} {st} {n} life {l}" for g, tu, st, n, l in early_examples))

    # attacks
    att = [t for t in trace if t["kind"] == "attackers" and t["n_opts"] > 0]
    none = sum(1 for t in att if not t.get("chosen"))
    alpha = sum(1 for t in att if t.get("chosen") and len(t["chosen"]) == t["n_opts"])
    print(f"\n== attack decisions: {len(att)}; no attack {none / max(1, len(att)):.1%}, "
          f"all available {alpha / max(1, len(att)):.1%}, mean attackers "
          f"{sum(len(t.get('chosen') or []) for t in att) / max(1, len(att)):.2f}")
    blk = [t for t in trace if t["kind"] == "blockers" and t["n_opts"] > 0]
    print(f"   block decisions: {len(blk)}; no block {sum(1 for t in blk if not t.get('chosen')) / max(1, len(blk)):.1%}")

    # targeting own things right after casting a spell
    own_tgt = []
    last_cast = {}
    for t in trace:
        for lab in t.get("chosen") or []:
            if lab.startswith("Cast "):
                last_cast[t["game"]] = lab[5:]
        if t["kind"] == "target":
            for lab in t.get("chosen") or []:
                if lab.endswith(f"(p{t['seat']})"):
                    own_tgt.append((t["game"], t["turn"], last_cast.get(t["game"], "?"), lab))
    print(f"\n== targets chosen among own cards: {len(own_tgt)} of "
          f"{sum(1 for t in trace if t['kind'] == 'target')} target decisions")
    for g, tu, src, lab in own_tgt[:a.examples]:
        print(f"   g{g} t{tu}: after '{src}' -> {lab}")

    # the search: near ties, prior agreement, value calibration
    S = [t for t in trace if t.get("top") and len(t["top"]) > 1]
    if S:
        gaps = [t["top"][0]["q"] - t["top"][1]["q"] for t in S]
        near = sum(1 for g in gaps if abs(g) < 0.02)
        shaped = [t for t in S if len({round(c["prior"], 4) for c in t["top"]}) > 1]
        prior_top = sum(1 for t in shaped if max(t["top"], key=lambda c: c["prior"]) is t["top"][0])
        print(f"\n== searched decisions with 2+ candidates: {len(S)}")
        print(f"   top two within 0.02 Q: {near / len(S):.1%}")
        if shaped:
            print(f"   prior's favourite = search's choice: {prior_top / len(shaped):.1%} of {len(shaped)} "
                  f"with a non-uniform prior")
        else:
            print("   prior uniform everywhere (no network)")
        by_kind = defaultdict(list)
        for t, g in zip(S, gaps):
            by_kind[t["kind"]].append(abs(g) < 0.02)
        print("   near ties by kind:", ", ".join(f"{k} {sum(v) / len(v):.0%} of {len(v)}"
                                                for k, v in sorted(by_kind.items(), key=lambda kv: -len(kv[1]))[:6]))
    # calibration: root value vs result, by game phase
    buckets = defaultdict(lambda: [0, 0.0, 0.0])
    for t in trace:
        if t.get("root_value") is None or t["game"] not in games:
            continue
        g = games[t["game"]]
        if g["result"] not in ("A", "B"):
            continue
        won = 1.0 if g["winner"] == t["seat"] else 0.0
        b = "turns 1-6" if t["turn"] <= 6 else "turns 7-12" if t["turn"] <= 12 else "turns 13+"
        buckets[b][0] += 1
        buckets[b][1] += (t["root_value"] - won) ** 2
        buckets[b][2] += t["root_value"]
    if buckets:
        print("\n== value: Brier score of the root value against the result (0.25 = coin flip)")
        for b in ("turns 1-6", "turns 7-12", "turns 13+"):
            n, se, s = buckets.get(b, [0, 0, 0])
            if n:
                print(f"   {b:10s} n={n:5d}  Brier {se / n:.3f}  mean value {s / n:.2f}")


if __name__ == "__main__":
    main()
