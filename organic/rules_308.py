"""Exp 308's rules (experiments/2026-12-23_308_mh3-next-run.md, sections 2c and 3). No numpy or torch: runs anywhere.

  start SETUP STARTS          the start that SETUP (setup_308.json) names -> STARTS/A.pt and A.json; exit 1 if it is another file
  furthest IN ARM             "updates-done file" of ARM's furthest save under IN, or nothing
  points BASE ARM U..         copy ARM's saves nearest to U updates from the sessions that came back (BASE/kaggle) -> BASE/nets/ARM<U>.pt
                              U = "last:N": the furthest one, which must be past N updates
  guard RUN                   beside the trainer: stops it on a rule -> RUN/STOPPED. Kills it after STALL_S seconds without an update,
                              so that run_308.sh goes on from the last save as after a crash
  half DIR BASE               after the first session -> DIR/plan.json {"pass", "need": updates the next session must find, "rounds_ok"},
                              exit 1: nobody trains on. GO_ON=1: go on to the second session after seeing the scores
  final DIR                   the pass marks -> DIR/result.json
crown_chances and half_mark belong to the first plan's pick between two starts (section 2a); only its analysis still uses them.
"""
import hashlib
import json
import math
import os
import random
import shutil
import signal
import sys
import time
from pathlib import Path

LIB = "33a1e7ab0a96f16a"          # 303's Linux library, as in 301's second session
ENTROPY = (0.166, 0.344)          # 301's band, 35% either side of J2's 0.255 (exp 312). 308's own comes with its start: START_JSON

# The rule for a joint crown (24 Dec 2026), as organic/match_sets.py plays it: pairs a set and z of its two looks
CROWN_LOOKS, PAIR_SD = ((1000, 2.797), (2000, 1.977)), 0.25
CARRY = (0.87, 0.18)               # share of a gain without search that is left with search: 0.98 +- 0.25 in earlier matches, 0.76 +- 0.26 in exp 305
NEXT_U = 2500                      # updates of the next joint run, about 5M games


def rows(log: Path):
    out = []
    for x in log.read_text().splitlines() if log.exists() else []:
        if x.startswith('{"update"') and x.endswith("}"):
            out.append(json.loads(x))
    return out


def saves(root: Path, arm: str):
    """(updates since the arm's start, file) of every save of ARM under root."""
    out = []
    for r in root.rglob(f"{arm}/resume.json"):
        before, d = json.loads(r.read_text())["before"], r.parent
        # a crashed try's later saves can lie beside the resume.json and log of the try after it (Kaggle's copies only add files): not counted
        out += [(before + int(p.stem[1:]) + 1, str(p)) for p in d.glob("ckpt/u*.pt") if int(p.stem[1:]) < len(rows(d / "log.jsonl"))]
        if (d / "final.pt").exists() and rows(d / "log.jsonl"):
            out.append((before + len(rows(d / "log.jsonl")), str(d / "final.pt")))
    return sorted(out)


def points(base: Path, arm: str, wanted):
    got = saves(base / "kaggle", arm)
    assert got, f"no save of {arm} under {base / 'kaggle'}"
    (base / "nets").mkdir(parents=True, exist_ok=True)
    for u in wanted:
        if u.startswith("last:"):
            (n, f), name = got[-1], "last"
            assert n > int(u[5:]), f"{arm} is still at {n} updates: the long session's output is missing"
        else:
            (n, f), name = min(got, key=lambda c: abs(c[0] - int(u))), u
            assert abs(n - int(u)) <= 5, f"{arm}: the save nearest to {u} updates is at {n}"
        shutil.copyfile(f, base / "nets" / f"{arm}{name}.pt")
        (base / "nets" / f"{arm}{name}.json").write_text(json.dumps({"updates": n, "file": f}))
        print(f"[308] {arm}{name}: {n} updates, {f}")
    logs = [r for r in (rows(p) for p in (base / "kaggle").rglob(f"{arm}/log.jsonl")) if len(r) > 1]
    if logs:
        sec = 3600 * sum(r[-1]["wall_h"] - r[0]["wall_h"] for r in logs) / sum(len(r) - 1 for r in logs)
        (base / "nets" / f"{arm}_speed.json").write_text(json.dumps({"seconds_an_update": round(sec, 1)}))


def average(base: Path, arm: str, out: Path):
    """The average of the last five saves, about 250,000 games (125 updates) apart."""
    import avg_saves
    picked = avg_saves.last_spaced(saves(base / "kaggle", arm), every=125)
    print("[308] average of the saves at", ", ".join(str(n) for n, _ in picked), "updates")
    out.parent.mkdir(parents=True, exist_ok=True)
    avg_saves.average(out, [f for _, f in picked])


def updates_of(base: Path, net: str):
    return json.loads((base / "nets" / f"{net}.json").read_text())["updates"]


def start(setup: Path, starts: Path, root=Path(__file__).resolve().parents[1]):
    """Copies the start and writes down the move entropy that the guard allows: 35% either side of the start's own (exp 312)."""
    s = json.loads(setup.read_text())
    data, e = (root / s["start"]).read_bytes(), s["start_entropy"]
    sha = hashlib.sha256(data).hexdigest()
    if sha != s["start_sha256"]:
        raise SystemExit(f"{s['start']} is not the start that {setup.name} names: {sha}")
    starts.mkdir(parents=True, exist_ok=True)
    (starts / "A.pt").write_bytes(data)
    out = {"file": s["start"], "sha256": sha, "what": s["start_what"], "entropy": e, "entropy_band": [round(0.65 * e, 4), round(1.35 * e, 4)]}
    (starts / "A.json").write_text(json.dumps(out, indent=1))
    return out


def why_stop(rs, band=ENTROPY, lib=LIB):
    """Why this session must end, or None. rs: its updates so far."""
    for r in rs:
        bad = [k for k in ("v_loss", "entropy", "kl", "pi_loss") if not math.isfinite(r[k])]
        if bad:
            return f"update {r['update']}: not finite {bad}"
        b = r.get("build", {})
        if b.get("leanrow") != "1" or b.get("gonet") != "vec" or (lib and b.get("lib_sha") != lib):
            return f"update {r['update']}: wrong engine or switches {b.get('lib_sha')} {b.get('gonet')} {b.get('leanrow')}"
        lo, hi = band
        if not lo <= r["entropy"] <= hi:
            return f"update {r['update']}: move entropy {r['entropy']:.3f} is outside {lo} to {hi}"
    return None


def guard(run: Path):
    parent, start = os.getppid(), os.environ.get("START_JSON")
    band = json.loads(Path(start).read_text())["entropy_band"] if start else ENTROPY
    stall, seen, since = float(os.environ.get("STALL_S", 1800)), 0, time.monotonic()   # an update takes about half a minute
    while os.getppid() == parent:
        log = rows(run / "log.jsonl")
        why = why_stop(log, band, os.environ.get("WANT_LIB", LIB))
        if why:
            (run / "STOPPED").write_text(why + "\n")
            (run / "STOP").touch()
            return
        if len(log) != seen:
            seen, since = len(log), time.monotonic()
        elif time.monotonic() - since > stall:
            print(f"[308] no update for {stall:.0f} s after {seen} updates: killing the trainer", flush=True)
            for p in Path("/proc").glob("[0-9]*"):   # only the one beside this guard. By hand: Kaggle's image may have no pkill
                try:
                    ppid = int((p / "stat").read_text().rpartition(")")[2].split()[1])
                    if ppid == parent and b"organic/train_a4.py" in (p / "cmdline").read_bytes():
                        os.kill(int(p.name), signal.SIGKILL)
                except OSError:   # it ended meanwhile
                    pass
            return
        time.sleep(float(os.environ.get("GUARD_S", 20)))


def logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def at_end(d1, d2, t1, t2, end):
    """The gap at `end` updates from the gaps at t1 < t2: it goes on shrinking by the same share each time the games double.
    A gap that did not shrink, or changed sides, stays as last measured. The same for a lead as for a deficit."""
    p = math.log(d1 / d2) / math.log(t2 / t1) if d1 * d2 > 0 and abs(d2) < abs(d1) else 0.0
    return d2 * (end / t2) ** -p


def crown_match(rng, fdn, mh3):
    """One crown match with search (match_sets.py, rule "average") for true edges in Elo: 1,000 pairs a set, then 2,000."""
    true, tot = [1 / (1 + 10 ** (-x / 400)) for x in (fdn, mh3)], [0.0, 0.0]
    for n, z in CROWN_LOOKS:
        tot = [t + rng.gauss(p, PAIR_SD / 1000 ** 0.5) for t, p in zip(tot, true)]
        f, m = (t * 1000 / n for t in tot)
        se = PAIR_SD / n ** 0.5
        if (f + m) / 2 - z * se / 2 ** 0.5 > 0.5 and min(f, m) - z * se > 0.485:
            return True
    return False


def crown_chances(s, t1, t2, end, bot, draws=20000, seed=308):
    """Each start's chance of the joint crown, from this run or the next joint one. s: {(set, 1|2): (score of B against A, standard
    error)}. A's own levels against the champions are forecasts (report, section 2a); B's are A's plus the projected gaps."""
    rng, won, mh3 = random.Random(seed), {k: 0 for k in ("A_308", "A", "B_308", "B")}, []
    g_, elo = rng.gauss, 400 / math.log(10)
    for _ in range(draws):
        g = {k: elo * logit(g_(*v)) for k, v in s.items()}
        gap = {x: at_end(g[x, 1], g[x, 2], t1, t2, end) for x in ("mh3", "fdn")}
        mh3.append(gap["mh3"] / elo)
        slope_f, slope_m, off_f, off_m = g_(19, 6), g_(20, 5), g_(0, 6), g_(0, 12)
        k, lead = max(g_(*CARRY), 0.2), g_(bot["gap"], bot["se"])
        f = -25 + g_(0, 2) + slope_f * math.log2(1 + end / 2290)              # 301's network has had about 2.29M Foundations games
        m = slope_m * math.log2(1 + end / 1370)                 # and 1.37M MH3 games; an update adds 1,000 of each
        more_f = slope_f * math.log2((2290 + end + NEXT_U) / (2290 + end))
        more_m = slope_m * math.log2((1370 + end + NEXT_U) / (1370 + end))
        later = at_end(g["mh3", 1], g["mh3", 2], t1, t2, end + NEXT_U)
        for arm, now, then in (("A", (f, m), (f + more_f, m + more_m)),
                               ("B", (f + gap["fdn"] + off_f, m + gap["mh3"] + off_m),      # B has more games behind it: it gains less from the next run
                                (f + gap["fdn"] + off_f + 0.65 * more_f, m + later + off_m + more_m))):
            now, then = ((k * x, k * y + lead) for x, y in (now, then))
            first = crown_match(rng, *now)
            won[arm + "_308"] += first
            won[arm] += first or crown_match(rng, *then)
    return {k: v / draws for k, v in won.items()}, 1 / (1 + math.exp(-sorted(mh3)[draws // 2]))


def half_mark(bot):
    """B's half-way mark on MH3 against A's start: 0.44 if that is the bot to beat, lower by as much as the bot is weaker."""
    return 1 / (1 + 10 ** ((42 + bot["gap"]) / 400))


def result(d: Path, tag: str):
    c = [json.loads(p.read_text()) for p in d.glob(f"{tag}_s308*.json")]
    assert len(c) == 1, f"{len(c)} results for {tag} in {d}"
    return c[0]


def both(d: Path):
    """The two matches against the start: score and 95% half-width of each set and of their average."""
    r = {x: result(d, x) for x in ("mh3", "fdn")}
    out = {x: (v["score"], v["ci95"]) for x, v in r.items()}
    out["average"] = ((out["mh3"][0] + out["fdn"][0]) / 2, math.hypot(out["mh3"][1], out["fdn"][1]) / 2)
    return out


SET_MARK = {"mh3": 0.49, "fdn": 0.49}
HALF_MIN = 0.502   # a flat first session scores less 75 to 81% of the time, one that grows as forecast 4 to 8% (308_REVIEW.md, 20,000 pairs a set)


def half(d: Path, base: Path):
    """Goes on unless the average shows no growth (its score under HALF_MIN) or a set is clearly worse (its upper end under 0.49)."""
    r = both(d)
    hi, average = {k: round(r[k][0] + r[k][1], 5) for k in SET_MARK}, round(r["average"][0], 5)
    said = "\n".join(p.read_text(errors="replace") for p in sorted((base / "kaggle").rglob("command.log")))
    crashed = "going on with the ordinary one" in said   # the trainer died without 16 rounds too: the cause is elsewhere
    good, by_hand = average >= HALF_MIN and all(hi[k] >= m for k, m in SET_MARK.items()), bool(os.environ.get("GO_ON"))
    return {"what": "half", "average": average, "average_min": HALF_MIN, "upper_ends": hi, "marks": SET_MARK, "scores_good": good,
            "by_hand": by_hand, "pass": (good or by_hand) and not crashed, "crashed_twice": crashed, "rounds_ok": "one round a call" not in said, "need": updates_of(base, "half")}


def final(d: Path):
    r, champ = both(d), {x: result(d, x) for x in ("info_mh3_vs_k2", "info_fdn_vs_a9")}
    low = {k: round(s - c, 5) for k, (s, c) in r.items()}
    elo = {k: 400 / math.log(10) * logit(v["score"]) for k, v in champ.items()}
    rng, crown = random.Random(308), 0
    for _ in range(20000):
        k = max(rng.gauss(*CARRY), 0.2)
        crown += crown_match(rng, k * elo["info_fdn_vs_a9"], k * elo["info_mh3_vs_k2"]) / 20000
    avg = {x: result(d, f"info_avg_{x}")["score"] for x in ("mh3", "fdn") if any(d.glob(f"info_avg_{x}*"))}
    more = {}
    if len(avg) == 2:   # the pass marks stay the last save's
        more = {"average_of_five": {k: round(v, 5) for k, v in avg.items()}, "hand_on": "average" if sum(avg.values()) >= r["mh3"][0] + r["fdn"][0] else "last save"}
    return {**more, "pass": low["average"] > 0.50 and low["mh3"] > 0.49 and low["fdn"] > 0.49, "low_ends": low,
            "crown_chance": round(crown, 3),   # information: is the crown match worth its hours?
            "scores": {**{k: [round(x, 5) for x in v] for k, v in r.items()}, **{k: [v["score"], v["ci95"]] for k, v in champ.items()}}}


def main(a):
    what, d = a[0], Path(a[1])
    if what == "start":
        print("[308]", json.dumps(start(d, Path(a[2]))), flush=True)
        return 0
    if what == "furthest":
        s = saves(d, a[2])
        print(*(s[-1] if s else ()))
        return 0
    if what == "points":
        points(d, a[2], a[3:])
        return 0
    if what == "average":
        average(d, a[2], Path(a[3]))
        return 0
    if what == "guard":
        guard(d)
        return 0
    d.mkdir(parents=True, exist_ok=True)
    out = half(d, Path(a[2])) if what == "half" else final(d)
    (d / ("result.json" if what == "final" else "plan.json")).write_text(json.dumps(out, indent=1))
    print("[308]", json.dumps(out), flush=True)
    return 1 if what == "half" and not out["pass"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
