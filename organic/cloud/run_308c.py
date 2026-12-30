#!/usr/bin/env python3
"""Exp 308's test of the compiled learning step (--compile, exp 300) on one Kaggle GPU session, from the box root
(bash organic/run_308.sh compile-test; report section 4a, where the marks were fixed before the run).

  check   check_compile_300.py on this GPU: gradients with and without --compile, on rows of 308's own MH3 and Foundations games
  A C C A A = run_308.sh train A as next week (301's final network, all of 308's flags), C = the same with COMPILE=1; UPDATES updates a run
  embed   the same check with --compile and the lookup-table fix together. For later L4 runs: no part of 308's verdict
  A C     two more runs, if the time allows

The first two updates of a run are left out: graphs are compiled in the first, and the trainer's own check games are played beside
the second. A failed check or a failed run of C ends 308's part, and 308 keeps the ordinary step. verdict.json is written after every part."""
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean, variance

ROOT = Path.cwd()
OUT = ROOT / os.environ.get("BASE", "organic/runs/308-compile")
START = OUT / "starts/A.pt"
POOLS = "draft-zero/data/gorge-mh3/pool.tsv draft-zero/data/gorge/pool.tsv"
PLAN = os.environ.get("PLAN308C", "check A C C A embed A C").split()
UPDATES, DROP = int(os.environ.get("UPDATES", "6")), 2
WHOLE, SAME, SAME_STEP, OUTSIDE = 1.10, 0.05, 0.15, 0.05
NEED = {"check": 4.0, "embed": 5.0, "A": 6.0, "C": 6.5}   # minutes, until this machine has shown its own
T95 = {2: 4.303, 4: 2.776}   # Student's t, two-sided 95%, by degrees of freedom
KEYS = ("train_s", "wait_s", "rows", "entropy", "v_loss", "kl", "clip")


def read_run(run: Path):
    """One run's numbers from the trainer's log."""
    rows = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    if len(rows) != UPDATES:
        raise RuntimeError(f"{len(rows)} updates, not {UPDATES}")
    kept, b = rows[DROP:], rows[0].get("build", {})
    out = {k: mean(r[k] for r in kept) for k in KEYS}
    out.update(updates=len(kept), update_s=3600 * (rows[-1]["wall_h"] - rows[DROP - 1]["wall_h"]) / len(kept),
               first_train_s=rows[0]["train_s"], avx512=b.get("avx512"), lib_sha=b.get("lib_sha"))
    c = [r["compile"] for r in rows if r.get("compile")]
    if c:
        total = sum(x["compiled"] + x["eager"] for x in c[1:])
        out.update(outside=sum(x["eager"] for x in c[1:]) / max(total, 1), compiled=sum(x["compiled"] for x in c),
                   graphs=[x["graphs"] for x in c], lengths=c[-1]["lengths"], columns=c[-1]["columns"])
    return {k: round(v, 5) if isinstance(v, float) else v for k, v in out.items()}


def verdict(parts):
    """308's marks. parts: what ran, in order."""
    check = next((p for p in parts if p["name"] == "check"), {})
    by = {a: [p for p in parts if p.get("arm") == a and "update_s" in p] for a in "AC"}
    out = {"gradient_check": check.get("ok", False), "runs": {a: [p["update_s"] for p in v] for a, v in by.items()}}
    failed = [p["name"] for p in parts if "error" in p and p["name"] != "embed"]
    n = min(len(by["A"]), len(by["C"]), 3)   # a last run without its partner is reported, not judged
    if failed or not check.get("ok") or n < 2:
        return {**out, "pass": False, "why": f"failed: {failed}" if failed else "the gradient check did not pass" if not check.get("ok") else "fewer than two runs of each"}
    by = {a: v[:n] for a, v in by.items()}
    m = {a: {k: mean(p[k] for p in v) for k in ("update_s", *KEYS)} for a, v in by.items()}
    logs = {a: [math.log(p["update_s"]) for p in v] for a, v in by.items()}
    gain = mean(logs["A"]) - mean(logs["C"])
    half = T95[2 * n - 2] * math.sqrt((variance(logs["A"]) + variance(logs["C"])) / n)
    off = {k: m["C"][k] / m["A"][k] - 1 for k in KEYS if k not in ("train_s", "wait_s")}
    marks = {"gradients as without --compile": True,
             f"whole update at least {WHOLE}x": gain >= math.log(WHOLE), "its 95% range is above 1": gain > half,
             "rows, entropy and value loss within 5%": all(abs(off[k]) <= SAME for k in ("rows", "entropy", "v_loss")),
             "step size (KL) and clipped share within 15%": all(abs(off[k]) <= SAME_STEP for k in ("kl", "clip")),
             "at most 5% of chunks outside the shapes, each run": all(p.get("compiled", 0) > 0 and p["outside"] <= OUTSIDE for p in by["C"])}
    return {**out, "judged_runs_each": n, "means": {a: {k: round(v, 5) for k, v in x.items()} for a, x in m.items()},
            "update_x": round(math.exp(gain), 3), "update_x_95": [round(math.exp(gain - half), 3), round(math.exp(gain + half), 3)],
            "learning_x": round(m["A"]["train_s"] / m["C"]["train_s"], 3), "C_against_A": {k: round(v, 4) for k, v in off.items()},
            "first_update_learning_s": {a: [p["first_train_s"] for p in v] for a, v in by.items()},
            "marks": marks, "pass": all(marks.values())}


def call(cmd, log, env, limit):
    """Run cmd in its own process group; everything it started is gone when this returns, so no part runs beside the next."""
    with open(log, "w") as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        try:
            code = p.wait(timeout=max(limit, 1))
        except subprocess.TimeoutExpired:
            code = "time limit"
        finally:
            try:
                os.killpg(p.pid, 9)
            except ProcessLookupError:
                pass
            p.wait()
    if code:
        raise RuntimeError(f"exit {code}: {Path(log).read_text()[-1500:]}")


def main():
    end = time.time() + 60 * float(os.environ.get("MINUTES", "45"))
    if (OUT / "verdict.json").exists():
        sys.exit(f"{OUT}/verdict.json exists: this test has run here")
    need, parts, skipped, avx = dict(NEED), [], [], None
    scale = float(os.environ.get("NEED_SCALE", "1"))

    def save(done=False):
        out = {"done": done, "skipped": skipped, "verdict_308": verdict(parts), "for_L4_compile_with_lookup_fix": next(
            ({k: v for k, v in p.items() if k != "minutes"} for p in parts if p["name"] == "embed"), None), "parts": parts}
        (OUT / "verdict.tmp").write_text(json.dumps(out, indent=1))
        (OUT / "verdict.tmp").replace(OUT / "verdict.json")
        return out

    for i, what in enumerate(PLAN):
        arm = what if what in "AC" else None
        name = f"{i}_{what}" if arm else what
        over = any("error" in p and p["name"] != "embed" for p in parts)   # 308's answer is known: only the separate check is left
        left = end - time.time()
        if (over and what != "embed") or left < 60 * scale * need[what]:
            skipped.append(name)
            continue
        t, part = time.time(), {"name": name, "arm": arm}
        try:
            if arm is None:
                res = OUT / f"{what}.json"
                env = dict(os.environ, CHECK_POOLS=POOLS, ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1")
                env.setdefault("CHECK_GAMES", "300")
                env.update({"CHECK_CASES": "all rows"} if what == "check" else {"CHECK_EMBED": "1", "CHECK_REUSE": "1"})
                try:
                    call([sys.executable, "organic/cloud/check_compile_300.py", str(START), str(res)], OUT / f"{what}.log", env, min(left, 600))
                finally:
                    if res.exists():
                        part.update(json.loads(res.read_text()))
                        part["ok"] = False   # until the script itself has said so
                part["ok"] = True
            else:
                base = OUT / name
                (base / "starts").mkdir(parents=True)
                for f in ("A.pt", "A.orgw"):
                    os.link(OUT / "starts" / f, base / "starts" / f)
                env = {k: v for k, v in os.environ.items() if k not in ("COMPILE", "PICK_ROWS", "NEED", "AVX512")}
                env.update(BASE=str(base.relative_to(ROOT)), IN="/nonexistent", TO=str(UPDATES), HOURS="0.3", EVERY="1000", NO_FALLBACK="1")
                env.update({"COMPILE": "1"} if arm == "C" else {}, **({"AVX512": avx} if avx else {}))
                try:
                    call(["bash", "organic/run_308.sh", "train", "A"], OUT / f"{name}.log", env, min(left, 900))
                finally:   # only the logs are worth sending back
                    for d in ("starts", "init", "A/go", "A/ckpt"):
                        shutil.rmtree(base / d, ignore_errors=True)
                    for f in (base / "A").glob("final.*"):
                        f.unlink()
                part.update(read_run(base / "A"))
                avx = avx or part["avx512"]
        except Exception as ex:   # noqa: BLE001 - what did run is still worth having
            part["error"] = f"{type(ex).__name__}: {str(ex)[-1500:]}"
        part["minutes"] = round((time.time() - t) / 60, 2)
        need[what] = max(1.05 * part["minutes"], need[what] if arm is None else 0)
        parts.append(part)
        print("[308c]", json.dumps(part), flush=True)
        save()
    out = save(True)
    shutil.rmtree(OUT / "starts", ignore_errors=True)
    print("[308c]", json.dumps({k: v for k, v in out.items() if k != "parts"}), flush=True)


if __name__ == "__main__":
    main()
