#!/usr/bin/env python3
"""Exp 339's readings, fixed before its first game (experiments/2026-12-25_339_mac-long-run.md, section 4).

  bench DIR            speed, memory and the share of rows to learn from -> DIR/bench.json and DIR/share; exit 3 if neither share will do
  optimizer FILE       the save carries its optimizer state; exit 4 otherwise
  ready 334 DIR        334 is scored and had not stopped growing -> DIR/start.json (games behind the start); exit 4 otherwise
  leg DIR N SHARE      a finished leg: N updates, all numbers finite, both sets' kept share over the leg within 0.05 of SHARE, move entropy
                       within 35% of its first update's; exit 4 otherwise
  sharper DIR          the averages of the last five saves on each side (report 7d): how much a picked game taught, against one with every row
  check DIR LEG [PREV] LEG against the start, and against leg PREV, average of both sets; exit 3 = stop
"""
import json
import math
import sys
from pathlib import Path

FASTER = 2.0            # the mark: at least twice the games in the same time
WORTH = 1.5             # below this the run gains too little over ordinary training to risk a new way of learning
NOISE = {"0.33": 0.15, "0.25": 0.32}    # gradient noise that picking adds (the review's proxy, 25 Dec): a game teaches about 1 / (1 + noise) as much
LEG_GAMES = 400_000
LEG_HOURS = 3.4         # a job may run 4 h: more than that and the queue won't restart it after a cut
MAX_GB, MAX_GPU_GB = 11.5, 5.0      # the job is booked at 12 GB, the GPU pool has a hard limit of 5.5
GAMES_BEFORE_334 = 2.75e6           # 301's K2 with its parents
ELO_PER_DOUBLING = 21.0             # 206 and 301, no search
FLOOR = 0.493                       # neither set may fall below this against the start
LAST_FIVE_334, LAST_FIVE_339 = -0.52e6, 1.6e6      # where the averaged saves lie in the middle: 334's 7.0-8.0M of 8.02M, and 1.2-2.0M here
EVEN = 1 / 2.205                    # a picked game must teach this share of an ordinary one, or the 2.205 times faster run gains nothing (bench)
WOBBLE = 0.5                        # Elo by which one average of five saves scatters: a guess, a single save has about 1.3
KEEP_EARLY, KEEP, KEEP_PREV = 0.4, 0.55, 0.3   # share of steady growth that must show: until 2M games, later, and since the check before


def rows_of(d):
    return [json.loads(x) for x in (Path(d) / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]


def games_per_hour(rows):
    """Whole updates after the first two: the first waits for its games, and the Mac cools down a little between two runs."""
    return (rows[-1]["games"] - rows[1]["games"]) / (rows[-1]["wall_h"] - rows[1]["wall_h"])


def seconds(rows):
    """Each update's seconds: rising numbers mean the Mac is still getting hotter."""
    return [round((b["wall_h"] - a["wall_h"]) * 3600, 1) for a, b in zip(rows, rows[1:])]


def peak(runs, key):
    """The largest reading of any phase of any update; None if it was never read (the GPU pool on a processor)."""
    return max((p[key] for rows in runs for r in rows for p in r["mem"]["peaks"].values() if key in p), default=None)


def bench(d):
    runs, large = {}, set()
    for r in sorted(p for p in Path(d).iterdir() if (p / "share").exists()):
        k = (r / "share").read_text().strip()
        if (r / "too_large").exists():      # once is enough: a leg has 400 updates to run out of memory in
            large.add(k)
        runs.setdefault(k, []).append([] if (r / "too_large").exists() else rows_of(r))
    if set(runs) != {"all", *NOISE} or any(len(v) != 2 for v in runs.values()):
        sys.exit(f"[339] the bench is not complete: { {k: len(v) for k, v in runs.items()} }")
    arms, base = {}, None
    for k in ("all", *NOISE):
        if k in large:
            arms[k] = {"why_not": ["ran out of GPU memory"]}
            continue
        rate = [games_per_hour(x) for x in runs[k]]
        mean = sum(rate) / len(rate)
        base = base or mean
        a = arms[k] = {"games_per_hour": [round(x) for x in rate], "seconds": [seconds(x) for x in runs[k]], "times_all_rows": round(mean / base, 3), "leg_hours": round(LEG_GAMES / mean, 2),
                       "peak_gb": peak(runs[k], "fp"), "peak_gpu_gb": peak(runs[k], "mps")}
        if k != "all":
            a["value"] = round(mean / base / (1 + NOISE[k]), 3)
            a["why_not"] = [w for w, bad in (
                (f"under {WORTH}x", mean / base < WORTH), (f"a leg takes over {LEG_HOURS} h", LEG_GAMES / mean > LEG_HOURS),
                ("memory not measured", a["peak_gb"] is None), (f"over {MAX_GB} GB", (a["peak_gb"] or 0) > MAX_GB),
                (f"GPU pool over {MAX_GPU_GB} GB", (a["peak_gpu_gb"] or 0) > MAX_GPU_GB)) if bad]
    good = [k for k in NOISE if not arms[k]["why_not"]]
    share = max(good, key=lambda k: arms[k]["value"]) if good else None
    out = {"arms": arms, "share": share, "mark": FASTER, "mark_met": bool(share) and arms[share]["times_all_rows"] >= FASTER}
    (Path(d) / "bench.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out))
    (Path(d) / "share").unlink(missing_ok=True)
    if share is None:
        sys.exit(3)
    (Path(d) / "share").write_text(share + "\n")


def optimizer(f):
    import torch
    opt = (torch.load(f, map_location="cpu", weights_only=False).get("extra") or {}).get("opt") or {}
    if not opt.get("state"):
        print(f"[339] {f} carries no optimizer state", file=sys.stderr)
        sys.exit(4)


def ready(old, d):
    if (Path(d) / "start.json").exists():
        return
    games = json.loads((Path(old) / "run/progress.json").read_text())["games"]
    # run_334.sh names the score after the newest curve save, a little before the run's end
    save = max((Path(old) / "run/curve").glob("g0*.pt"), default=None)
    f = Path(old) / "score" / (save.stem if save else "none") / "result.json"
    reading = json.loads(f.read_text())["reading"] if f.exists() else "not scored yet"
    state = json.loads((Path(old) / "run/state.json").read_text())
    if state["phase"] == "stopped" and state.get("why") != "out of time":      # one of 334's stop rules; "out of time" is its paid units running out
        reading = f"stopped, {state.get('why')}"
    if reading.startswith("stopped") or reading in ("not scored yet", "no growth to be seen", "lost strength"):
        print(f"[339] 334 at {games:,} games: {reading}. No training from it", file=sys.stderr)
        sys.exit(4)
    (Path(d) / "start.json").write_text(json.dumps({"games": GAMES_BEFORE_334 + games, "games_of_334": games, "reading": reading}) + "\n")


def leg(d, n, share):
    rows, bad = rows_of(d), []
    if len(rows) != n or not (Path(d) / "final.pt").exists():
        bad.append(f"{len(rows)} of {n} updates")
    for r in rows:
        bad += [f"update {r['update']}: {k} not finite" for k in ("pi_loss", "v_loss", "entropy", "kl") if not math.isfinite(r[k])]
        if abs(r["entropy"] / rows[0]["entropy"] - 1) > 0.35:
            bad.append(f"update {r['update']}: entropy {r['entropy']}")
    for i, name in enumerate(("MH3", "Foundations")):     # over the leg: one update's 500 games a set scatter
        kept = sum(r["pick"]["by_pool"][i] for r in rows) / max(len(rows), 1)
        if abs(kept - share) > 0.05:
            bad.append(f"{name}: kept {kept:.3f} of its rows, not {share}")
    if bad:
        print("[339]", "; ".join(bad[:5]), file=sys.stderr)
        sys.exit(4)
    print(f"[339] {d}: {n} updates, {games_per_hour(rows):,.0f} games an hour")


def steady(k, before, since=0):
    """Points above 50 that leg k scores against leg `since` (0: the start) if growth goes on at the same Elo a doubling."""
    elo = ELO_PER_DOUBLING * math.log2((before + k * LEG_GAMES) / (before + since * LEG_GAMES))
    return 100 / (1 + 10 ** (-elo / 400)) - 50


def verdict(start, prev, k, k_prev, before):
    """start, prev: {set: {"score", "ci95"}} of leg k against the start and against the leg checked before (None at the first check)."""
    def points(r):
        return 50 * (r["mh3"]["score"] + r["fdn"]["score"]) - 50, 50 * math.hypot(r["mh3"]["ci95"], r["fdn"]["ci95"])
    (gain, half), keep = points(start), KEEP if prev else KEEP_EARLY
    out = {"leg": k, "points": round(gain, 3), "half_width": round(half, 3), "mh3": start["mh3"]["score"], "fdn": start["fdn"]["score"],
           "steady_growth": round(steady(k, before), 3), "mark": round(keep * steady(k, before), 3)}
    ok = gain >= keep * steady(k, before) and min(out["mh3"], out["fdn"]) >= FLOOR
    if prev:
        gain, half = points(prev)
        want = KEEP_PREV * steady(k, before, k_prev)
        out["since"] = {"leg": k_prev, "points": round(gain, 3), "half_width": round(half, 3), "steady_growth": round(want / KEEP_PREV, 3), "mark": round(want, 3)}
        ok = ok and gain >= want
    return {**out, "go_on": ok}


def check(d, k, k_prev=0):
    def one(tag, s):
        return json.loads((Path(d) / f"match/{tag}{k}_{s}_s33901.json").read_text())

    def got(tag):
        return {s: one(tag, s) for s in ("mh3", "fdn")}
    before = json.loads((Path(d) / "start.json").read_text())["games"]
    prev, new = got("prev") if k_prev else None, {}
    if (Path(d) / f"match/start{k}_mh3new_s33901.json").exists():      # legs on the new pool (report 7c): its held-out decks of both sets
        new = {t: {x: one(t, x + "new") for x in ("mh3", "fdn")} for t in (("start", "prev") if k_prev else ("start",))}
    if prev and new:        # half and half: training now meets the new pool. Against the start only the old decks count, as in every earlier match
        prev = {x: {"score": (prev[x]["score"] + new["prev"][x]["score"]) / 2, "ci95": math.hypot(prev[x]["ci95"], new["prev"][x]["ci95"]) / 2} for x in prev}
    out = verdict(got("start"), prev, k, k_prev, before)
    if new:
        out["new_pool"] = {t: {x: {"score": r["score"], "ci95": r["ci95"]} for x, r in v.items()} for t, v in new.items()}
    (Path(d) / f"match/check{k}.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out))
    if not out["go_on"]:
        sys.exit(3)


def teaches(elo, before):
    """Share of an ordinary game that a picked game taught, if the averages lie `elo` apart."""
    return ((before + LAST_FIVE_334) * 2 ** (elo / ELO_PER_DOUBLING) - before) / LAST_FIVE_339


def sharper(d):
    before = json.loads((Path(d) / "start.json").read_text())["games"]
    r = {s: json.loads((Path(d) / f"match/avg5_{s}_s33902.json").read_text()) for s in ("mh3", "fdn")}
    score = (r["mh3"]["score"] + r["fdn"]["score"]) / 2
    slope = 400 / math.log(10) / (score * (1 - score))                    # Elo for a change of 1 in the score
    elo = 400 * math.log10(score / (1 - score))
    half = math.hypot(slope * math.hypot(r["mh3"]["ci95"], r["fdn"]["ci95"]) / 2, 1.96 * WOBBLE * math.sqrt(2))
    low, mid, high = (teaches(e, before) for e in (elo - half, elo, elo + half))
    out = {"mh3": r["mh3"]["score"], "fdn": r["fdn"]["score"], "elo": round(elo, 2), "half_width": round(half, 2), "teaches": round(mid, 2),
           "range": [round(low, 2), round(high, 2)], "even": round(EVEN, 2),
           "reading": "faster than every row" if low > EVEN else "no faster than every row" if high < EVEN else
           "undecided, leaning to faster" if mid > EVEN else "undecided, leaning to no faster"}
    (Path(d) / "match/sharper.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out))


if __name__ == "__main__":
    name, *a = sys.argv[1:] or [""]
    if name == "bench" and len(a) == 1:
        bench(*a)
    elif name == "optimizer" and len(a) == 1:
        optimizer(*a)
    elif name == "ready" and len(a) == 2:
        ready(*a)
    elif name == "leg" and len(a) == 3:
        leg(a[0], int(a[1]), float(a[2]))
    elif name == "sharper" and len(a) == 1:
        sharper(*a)
    elif name == "check" and len(a) in (2, 3):
        check(a[0], *map(int, a[1:]))
    else:
        sys.exit(__doc__)
