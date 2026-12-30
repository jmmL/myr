#!/usr/bin/env python3
"""Exp 325's Kaggle T4 profile: where time goes on 308's machine, and --rounds 1 against 16. One GPU session, 60 minutes at most.

Runs from the root of 308's long-session box (mtg-rl-box-308 + exp 331's engine and --rounds, as box_308_long.sh makes it).
Changes nothing of 308's: its own output folder, and it trains from 308's start A only to time it.

  bench   self-play alone, bench_331.py with 1, 16, 16, 1 rounds a call; Go CPU profiles of one run of each; same rows in all
  train   run_308.sh train A with COMPILE=1, as long1 trains, with 1, 16, 16, 1 rounds a call (UPDATES updates each)

nvidia-smi dmon samples the card once a second the whole time. result.json is written after every part; a part that no
longer fits in MINUTES is skipped."""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

ROOT = Path.cwd()
OUT = ROOT / os.environ.get("BASE", "organic/runs/325-t4")
STARTS = ROOT / os.environ.get("STARTS", "organic/runs/308-mh3-next/starts")
POOLS = ["draft-zero/data/gorge-mh3/pool.tsv", "draft-zero/data/gorge/pool.tsv"]
UPDATES, DROP = int(os.environ.get("UPDATES", "6")), 2   # the first two: graphs are built, and the trainer's check games run
BENCH_ROUNDS = int(os.environ.get("BENCH_ROUNDS", "1600"))
PLAN = os.environ.get("PLAN", "bench:1 bench:16 bench:16 bench:1 train:1 train:16 train:16 train:1").split()
NEED = {"bench": 1.5, "train": 6.5}   # minutes, until this machine has shown its own
DEADLINE = os.environ.get("DEADLINE", "2026-12-25T20:00:00+00:00")   # nothing of this may run into 308's week
PY = sys.executable


def call(cmd, log, env, limit):
    """Run cmd in its own process group; everything it started is gone when this returns. Its output goes through a
    pipe: run_308.sh's `tee /dev/stderr` would cut a log file short if it were the file itself."""
    p = subprocess.Popen(["bash", "-c", 'set -o pipefail; "$@" 2>&1 | cat > "$0"', str(log), *cmd], env=env, start_new_session=True)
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


def engine_env():
    """What run_308.sh sets for the engine. The 512-bit network only where the processor has it (long1's own rule; the
    bench's equal rows stand in for its check)."""
    avx = "1" if "avx512f" in Path("/proc/cpuinfo").read_text() else "0"
    return dict(os.environ, ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1", ORGANIC_GONET="vec", ORGANIC_LEANROW="1",
                ORGANIC_AVX512=os.environ.get("AVX512", avx), CORES=os.environ.get("CORES", "4"))


def bench(name, rounds, profile, limit):
    out = OUT / f"{name}.json"
    cmd = [PY, "organic/bench_331.py", str(STARTS / "A.orgw"), str(out), *POOLS, "--step-rounds", str(rounds),
           "--warm", str(2 * rounds if rounds > 1 else 32), "--rounds", str(BENCH_ROUNDS)]
    if profile:
        (OUT / f"{name}-pprof").mkdir()
        cmd += ["--pprof", str(OUT / f"{name}-pprof")]
    call(cmd, OUT / f"{name}.log", engine_env(), limit)
    return json.loads(out.read_text())


def read_run(run: Path):
    """One training run's numbers from the trainer's log, the first DROP updates left out."""
    rows = [json.loads(x) for x in (run / "log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
    if len(rows) != UPDATES:
        raise RuntimeError(f"{len(rows)} updates, not {UPDATES}")
    kept, hours = rows[DROP:], lambda k: 3600 * (rows[-1][k] - rows[DROP - 1][k]) / (UPDATES - DROP)
    out = {k: mean(r[k] for r in kept) for k in ("train_s", "wait_s", "rows", "entropy", "v_loss", "kl", "clip", "wait_cores")}
    out.update(update_s=hours("wall_h"), cpu_s_an_update=hours("cpu_h"), build=rows[0].get("build", {}))
    return out


def train(name, rounds, limit):
    base = OUT / name
    (base / "starts").mkdir(parents=True)
    for f in ("A.pt", "A.orgw"):
        os.link(STARTS / f, base / "starts" / f)
    env = {k: v for k, v in os.environ.items() if k not in ("STEP_ROUNDS", "COMPILE", "PICK_ROWS", "NEED", "AVX512")}
    env.update(BASE=str(base.relative_to(ROOT)), IN="/nonexistent", TO=str(UPDATES), HOURS="0.3", EVERY="1000",
               COMPILE="1", NO_FALLBACK="1", **({"STEP_ROUNDS": str(rounds)} if rounds > 1 else {}))
    t0 = time.time()
    try:
        call(["bash", "organic/run_308.sh", "train", "A"], OUT / f"{name}.log", env, limit)
    finally:   # only the logs are worth sending back
        for d in ("starts", "init", "A/go", "A/ckpt"):
            shutil.rmtree(base / d, ignore_errors=True)
        for f in (base / "A").glob("final.*"):
            f.unlink()
    res = read_run(base / "A")
    res["rounds_on"] = rounds == 1 or "--rounds" in json.loads((base / "A/resume.json").read_text())["extra"]
    res["window"] = [round(t0), round(time.time())]   # for dmon.log, whose lines carry the time of day (UTC)
    return res


def main():
    minutes = float(os.environ.get("MINUTES", "45"))
    end = time.time() + 60 * minutes
    stop = datetime.fromisoformat(DEADLINE).timestamp()
    if time.time() + 60 * minutes > stop:
        sys.exit(f"[t4] would run past {DEADLINE}: not started ({datetime.now(timezone.utc).isoformat()})")
    OUT.mkdir(parents=True)
    smi = None
    if shutil.which("nvidia-smi"):
        smi = subprocess.Popen(["nvidia-smi", "dmon", "-s", "um", "-d", "1", "-o", "T"],
                               stdout=open(OUT / "dmon.log", "w"), stderr=subprocess.STDOUT, env=dict(os.environ, TZ="UTC"))
    parts, need, scale = [], dict(NEED), float(os.environ.get("NEED_SCALE", "1"))

    def save(done=False):
        hashes = {p.get("hash") for p in parts if p["kind"] == "bench" and "hash" in p}
        (OUT / "result.tmp").write_text(json.dumps({"done": done, "same_rows_in_every_bench": len(hashes) == 1, "parts": parts}, indent=1))
        (OUT / "result.tmp").replace(OUT / "result.json")

    try:
        for i, what in enumerate(PLAN):
            kind, rounds = what.split(":")
            rounds = int(rounds)
            part = {"name": f"{i}_{kind}{rounds}", "kind": kind, "step_rounds": rounds}
            left = end - time.time()
            if left < 60 * scale * need[kind]:
                part["skipped"] = "no time left"
            else:
                t = time.time()
                try:
                    if kind == "bench":
                        part.update(bench(part["name"], rounds, not any(p["kind"] == "bench" and p["step_rounds"] == rounds for p in parts), min(left, 300)))
                    else:
                        part.update(train(part["name"], rounds, min(left, 900)))
                except Exception as ex:   # noqa: BLE001 - what did run is still worth having
                    part["error"] = f"{type(ex).__name__}: {str(ex)[-1500:]}"
                part["minutes"] = round((time.time() - t) / 60, 2)
                need[kind] = 1.05 * part["minutes"]
            parts.append(part)
            print("[t4]", json.dumps(part), flush=True)
            save()
    finally:
        if smi:
            smi.terminate()
    save(True)


if __name__ == "__main__":
    main()
