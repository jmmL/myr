#!/usr/bin/env python3
"""Queue stages for encoder conformance and a matched evaluator pilot."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
INPUTS = ROOT / "organic/runs/refactor-validation-inputs"
ENGINE = INPUTS / "engine"
ENGINE_REV = "f6d88e5c050ea030dd7a0cbda02f5d8f9f4d3939"
BUILD = INPUTS / "build"
PY_CORE = INPUTS / "python"
A6 = ROOT / "organic/runs/098-judge-credit/kaggle/J/final"
CARDS = ROOT / "gorge-organic/.cards"
POOL = ROOT / "draft-zero/data/gorge/pool.tsv"
TERMINAL = {"done", "failed", "skipped", "disabled"}
TESTS = [
    "TestEncoderOptionReferences", "TestEncoderHiddenOffers",
    "TestEncoderPrivateIdentitySwaps", "TestVisibleTargetReferencesUseObjectIdentity",
    "TestOpenHidden", "TestBottomHidden", "TestDeckWorldIgnoresRealOpponent",
    "TestValidationRealHiddenSwaps",
]


def dump(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    temp.replace(path)


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def guard(job_id):
    queue = json.loads((ROOT / "experiments/QUEUE.json").read_text())
    watch = queue_job(queue, job_id)["wait_for_terminal"]
    states = {job["id"]: job.get("status", "pending") for job in queue["jobs"]}
    unfinished = [name for name in watch if states.get(name) not in TERMINAL]
    if unfinished:
        raise SystemExit(f"Earlier queue entries still active or missing: {unfinished}")


def queue_job(queue, name):
    return next(job for job in queue["jobs"] if job["id"] == name)


def build_inputs():
    manifest = json.loads((BUILD / "manifest.json").read_text())
    if manifest["inputs"]["revision"] != ENGINE_REV or manifest["capabilities"]["observation"] != "visibility-v2":
        raise ValueError("unexpected engine revision or observation schema")
    for name in ("orgmatch", "liborganic.dylib"):
        if sha(BUILD / name) != manifest["sha256"][name]:
            raise ValueError(f"unexpected artifact hash for {name}")
    return manifest


def limited_run(cmd, *, cwd, env, stdout, stderr, wall_s, cpu_s):
    """One local process. The CPU limit is inherited by compilation children."""
    if min(wall_s, cpu_s) < 2:
        raise TimeoutError("remaining budget is too small")
    start = time.monotonic()

    def cpu_limit():
        limit = int(cpu_s)
        resource.setrlimit(resource.RLIMIT_CPU, (limit, limit))

    with stdout.open("wb") as out, stderr.open("wb") as err:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=out, stderr=err, preexec_fn=cpu_limit)
        try:
            while True:
                pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
                if pid:
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    break
                if time.monotonic() - start > wall_s:
                    raise TimeoutError(f"wall cap reached for {cmd[0]}")
                time.sleep(.05)
        finally:
            if proc.returncode is None:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError(f"{cmd[0]} exited {proc.returncode}; see {stderr} and {stdout}")
    return {"wall_s": time.monotonic() - start, "cpu_s": usage.ru_utime + usage.ru_stime,
            "peak_rss_mib": usage.ru_maxrss / 2**20}


def env_for_validation():
    return dict(os.environ, GOMAXPROCS="4", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                GORGE_CARDS=str(CARDS), VALIDATION_NET=str(A6.with_suffix(".orgw")),
                ORGANIC_LIB=str(BUILD / "liborganic.dylib"))


def encoder(out, compile_only=False):
    if not compile_only:
        guard("146-encoder-validation")
    build_inputs()
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ENGINE, text=True).strip()
    if rev != ENGINE_REV:
        raise ValueError("encoder worktree moved")
    overlay = out / "overlay"
    overlay.mkdir(exist_ok=True)
    replacements = {}
    for name in ("env_test.go", "deck_test.go", "opening_test.go"):
        source = ENGINE / "organic" / name
        dest = overlay / name
        dest.write_text(source.read_text().replace("../../draft-zero", str(ROOT / "draft-zero"))
                        .replace("../../organic/runs/074-a4/A/final.orgw", str(A6.with_suffix(".orgw"))))
        replacements[str(source)] = str(dest)
    replacements[str(ENGINE / "organic/zz_validation_real_test.go")] = str(HERE / "visibility_test.go.in")
    dump(overlay / "overlay.json", {"Replace": replacements})
    tests = "^$" if compile_only else "^(" + "|".join(TESTS) + ")$"
    selection = ["-list", "^TestValidationRealHiddenSwaps$"] if compile_only else ["-run", tests]
    stats = limited_run(["go", "test", "-p", "1", "-overlay", str(overlay / "overlay.json"),
                         *selection, "-timeout", "20m", "-count", "1", "-json", "./organic"],
                        cwd=ENGINE, env=dict(env_for_validation(), GOMAXPROCS="2"), stdout=out / "go-test.jsonl",
                        stderr=out / "go-test.stderr", wall_s=1440, cpu_s=3000)
    if compile_only:
        if 'TestValidationRealHiddenSwaps' not in (out / "go-test.jsonl").read_text():
            raise ValueError("Go did not discover the queued visibility test")
        return
    events = [json.loads(line) for line in (out / "go-test.jsonl").read_text().splitlines()]
    passed = {e.get("Test") for e in events if e["Action"] == "pass"}
    if missing := set(TESTS) - passed:
        raise ValueError(f"validation cases failed or skipped: {sorted(missing)}")
    dump(out / "summary.json", {"pass": 1, "tests": TESTS, "engine": ENGINE_REV, **stats})
    print("All required encoder cases passed", flush=True)


def reference(config_path, mode, ckpt):
    sys.path.insert(0, str(PY_CORE))
    from env import Env, END_NATURAL, END_DRAW, END_TRUNCATED

    cfg = json.loads(config_path.read_text())
    rows = cfg["playout_rows"] + 1
    games = min(int(cfg.pop("validation_slots")), len(cfg["deals"]))
    if mode == "python-full":
        import torch
        from model import load

        torch.set_num_threads(1)
        probe = Env(cfg["decks"], batch=1)
        model = load(Path(ckpt), probe.spec, probe.cards()).eval()
        model.set_cache()
        probe.close()
    env = Env(cfg["decks"], batch=games * rows, extra=cfg)
    env.bind_search()
    obs = env.search_reset()
    result = {}
    expected = cfg["deals"]
    while True:
        if obs["active"].any():
            raise ValueError("unexpected request for external inference")
        ends = (obs["end_game"] >= 0).nonzero()[0]
        if len(ends) == 0:
            break
        for i in ends:
            index = int(obs["end_deal"][i])
            end = int(obs["end_code"][i])
            winner = int(obs["end_winner"][i])
            if not 0 <= index < len(expected) or index in result or end not in {END_NATURAL, END_DRAW, END_TRUNCATED}:
                raise ValueError("invalid game ending")
            score = 2 * int(winner == expected[index]["Learner"]) if end == END_NATURAL else 1
            result[index] = dict(score_twice=score, end_code=end, turns=int(obs["end_turns"][i]))
            if (index ^ 1) in result:
                first = index & ~1
                print(json.dumps({"pair_id": first // 2, "games": [result[first], result[first + 1]]}), flush=True)
        obs = env.search_step()
    env.close()
    if len(result) != len(expected):
        raise ValueError("incomplete deals")


def pilot(out):
    guard("152-go-evaluator-pilot")
    build = build_inputs()
    rng = random.Random(21520)
    with POOL.open() as stream:
        train = [row["deck"] for row in csv.DictReader(stream, delimiter="\t") if row["split"] == "train"]
    # A bounded list keeps this early throughput pilot cheap and is identical in all three drivers.
    decks = [str(POOL.parent / "decks" / (name + ".json")) for name in rng.sample(train, 12)]
    cfg = dict(decks=decks, cards_dir=str(CARDS), search=True, deal_rng=True, tokens=96,
               options=128, max_decisions=4000, opp=0, mulligans=2, go_threads=1, seed=1, workers=4,
               go_net=[str(A6.with_suffix(".orgw"))] * 2, playout=144, opp_playout=144,
               playout_rows=128, playout_turns=2, playout_depth=40, playout_cap=16, playout_tau=.02,
               opp_playout_turns=2, opp_playout_depth=40, playout_stop_z=2, opp_playout_stop_z=2,
               playout_stop_eq=.005, opp_playout_stop_eq=.005, playout_stop_step=8,
               opp_belief=512, opp_belief_pool=str(POOL))
    model_hashes = {ext: sha(A6.with_suffix(ext)) for ext in (".pt", ".orgw")}
    config_inputs = {"lib": build["sha256"], "decks": {deck: sha(deck) for deck in decks},
                     "belief_index": sha(POOL), "model": model_hashes, "seed": 21520,
                     "python_revision": "d2f5fb3", "python_files": {name: sha(PY_CORE / name) for name in ("env.py", "model.py")},
                     "config": cfg}
    dump(out / "inputs.json", config_inputs)
    carried = []
    deadline = time.monotonic() + 3240
    cpu_left = 9600

    for block, pairs in enumerate((1, 2, 3)):
        deals = []
        for _ in range(pairs):
            a, b = rng.sample(range(len(decks)), 2)
            seed = rng.randrange(1, 2**62)
            deals.extend(dict(A=a, B=b, Learner=seat, Seed=seed) for seat in (0, 1))
        work = dict(cfg, deals=deals)
        digest = hashlib.sha256(json.dumps(dict(config_inputs, deals=deals), sort_keys=True).encode()).hexdigest()
        go_config, py_config = out / f"block-{block}.json", out / f"block-{block}-python.json"
        dump(go_config, work)
        dump(py_config, dict(work, validation_slots=4))
        variants = ["python-full", "python-lazy", "go"][block:] + ["python-full", "python-lazy", "go"][:block]
        expected = None
        for variant in variants:
            if carried and cpu_left < 120:
                raise TimeoutError("remaining CPU budget cannot cover another matched run")
            if variant == "go":
                cmd = [str(BUILD / "orgmatch"), "-config", str(go_config), "-manifest", digest, "-games-in-flight", "4"]
            else:
                cmd = [sys.executable, "-B", __file__, "reference", "--config", str(py_config),
                       "--mode", variant, "--ckpt", str(A6.with_suffix(".pt"))]
            stem = f"block-{block}-{variant}"
            output = out / f"{stem}.jsonl"
            stats = limited_run(cmd, cwd=ROOT, env=env_for_validation(), stdout=output, stderr=out / f"{stem}.stderr",
                                wall_s=min(900, deadline - time.monotonic()), cpu_s=min(1800, cpu_left))
            cpu_left -= stats["cpu_s"]
            records = sorted((json.loads(line) for line in output.read_text().splitlines()), key=lambda r: r["pair_id"])
            if [r["pair_id"] for r in records] != list(range(pairs)):
                raise ValueError(f"incomplete pairs in {stem}")
            games = [r["games"] for r in records]
            if expected is not None and games != expected:
                raise ValueError(f"paired endings diverged in {stem}")
            expected = games
            row = {"block": block, "pairs": pairs, "variant": variant, "games": games, **stats}
            carried.append(row)
            dump(out / "partial.json", carried)
            print(f"{stem}: {stats}", flush=True)
    summary = {}
    for variant in variants:
        rows = [r for r in carried if r["variant"] == variant]
        summary[variant] = {"median_peak_rss_mib": statistics.median(r["peak_rss_mib"] for r in rows),
                            "pairs_per_h": 3600 * sum(r["pairs"] for r in rows) / sum(r["wall_s"] for r in rows),
                            "cpu_s_per_pair": sum(r["cpu_s"] for r in rows) / sum(r["pairs"] for r in rows)}
    control, candidate = summary["python-full"], summary["go"]
    keep = (candidate["median_peak_rss_mib"] <= .75 * control["median_peak_rss_mib"]
            and candidate["pairs_per_h"] >= .95 * control["pairs_per_h"])
    dump(out / "summary.json", {"pass": 1, "met_pilot_target": keep, "pairs_per_variant": 6,
                                "performance": summary, "blocks": carried})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["encoder", "compile", "pilot", "reference"])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--mode", dest="reference_mode")
    ap.add_argument("--ckpt", type=Path)
    args = ap.parse_args()
    if args.mode == "reference":
        reference(args.config, args.reference_mode, args.ckpt)
        return
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.mode == "pilot":
        pilot(out)
    else:
        encoder(out, compile_only=args.mode == "compile")


if __name__ == "__main__":
    main()
