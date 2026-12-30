#!/usr/bin/env python3
"""Exp 253: speed check after every engine library build (and on demand after trainer changes).

The learner slowed ~1.5x when train_a4's --len-chunks went 8 -> 32 on 17 Dec and nobody saw it for three days (exp
250). This check runs for 2-4 minutes after each build and fails if anything got >= 5% slower:

  selfplay  raw self-play games/s (bench_train.py collect: train_a4's own collector, a7 on the FDN training decks,
            CORES Go threads, a fixed number of games and seed). A/B against the baseline library, interleaved.
  search    a8 ms per searched move (look_202.py search, both seats a8 as bench_252, the same training-deck pair).
            A/B against the baseline library, interleaved.
  learner   learner rows/s (bench_train.py time, steady rows/s) with the production trainer's speed settings
            (LEARNER_FLAGS), read from the newest real train_a4 run on this machine, on a fixed job: a7's net, the FDN
            training decks, a cached batch, and the library under check. Only the settings come from another run, so
            nothing here can break when that run's library or net is cleaned up (the 22-23 Dec failures). Not a
            library property: compared with the last stored result on this machine, and re-measured once before it is
            flagged. A settings change (32 vs 8 chunks) is named.

Baselines (organic/runs/253-speed-check/baselines/): a copy of the last library that passed, per library file name
(liborganic-252.dylib), falling back to the most recent baseline of any name, so a new library is compared with the
last build. A library whose engine metrics pass (or --accept, for an intended slowdown) becomes the new baseline,
whatever the learner did. The first check of all just stores a baseline.

Every requested metric must give a number. One that did not run (an error, a busy GPU, too few paired runs) makes the
check fail: verdict `not-measured`, exit 3, a `speed-not-measured` event. If another metric was slower at the same
time the verdict is `regression` and the metric that did not run is named beside it. --warn-only does not hide it.

A/B arms are interleaved (base, new, new, base, ...): Mac load or heat moves both arms alike, so the ratio is what
counts. A metric is flagged when its median slowdown over REPS paired runs is >= --threshold; a flagged metric gets
2 more paired runs and stays flagged only if the median of all of them is still >= the threshold.

  python organic/speed_check.py check --lib organic/liborganic-252.dylib [--job ID] [--accept] [--warn-only]
  python organic/speed_check.py learner            # learner only (after a trainer change)
  python organic/speed_check.py check --lib L --force-ab   # A/A noise of the canary itself
  python organic/speed_check.py status             # baselines and the last results

Output: <run>/result.json per check (organic/runs/253-speed-check/<UTC>_<lib stem>/), one line per check in
organic/runs/253-speed-check/history.jsonl, and a `speed-regression` event in experiments/queue_events.jsonl when
something is flagged. Exit 1 on a flagged regression (unless --warn-only), 3 if a metric was not measured, 2 on bad
arguments or a missing library, 0 otherwise. Run by the queue only
(timing-sensitive: alone on the Mac); the job is added after each library build by organic/expq/speedhook.py.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = os.environ.get("PY") or sys.executable
BASE = ROOT / "organic/runs/253-speed-check"
A7 = "organic/runs/170-retrain-corrected/pick/final.pt"
A7_GO = "organic/runs/170-retrain-corrected/pick/final.orgw"
OR = "organic/runs/200-mulligan/open_fit/open_rule.json"
BR = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
# both seats a8 (as bench_252): a7 + 200's opening rules + cap-64 play-out search with 202's look, tau 0.03, k 1
A8 = {"open_rule": [OR, OR], "bottom_rule": [BR, BR], "playout_look_tau": [0.03, 0.03], "playout_look_k": 1}
SEARCH_SEED = 21430
SEARCH_PAIR = 100          # the training-deck pair bench_142/252 start their blocks at
SELFPLAY_SEED_GAMES = 5    # bench_train.collect seeds its Env with 5: same games for both libraries
ENGINE_PHASES = ("selfplay", "search")
PHASES = ENGINE_PHASES + ("learner",)
MEASURED = ("same", "faster", "slower", "baseline-set")   # any other phase verdict means there is no number
# speed-relevant train_a4 settings (config.json "args") that bench_train.py time takes under the same name
LEARNER_FLAGS = {"len_chunks": "--len-chunks", "minibatch": "--minibatch",
                 "chunk_backward": "--chunk-backward", "packed": "--packed", "split_cost": "--split-cost",
                 "prep_ahead": "--prep-ahead", "sync_depth": "--sync-depth", "data_device": "--data-device",
                 "fused_adam": "--fused-adam", "nb_copies": "--nb-copies", "sdpa": "--sdpa"}
LEARNER_DEFAULTS = {"len_chunks": 8, "minibatch": 2048}   # train_a4's own; every other setting is off by default
MIN_UPDATES = 20           # a train_a4 run with fewer --updates is a smoke or a bench arm, not production


def utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


def last_json(text: str, key: str) -> dict | None:
    for ln in reversed(text.splitlines()):
        ln = ln.strip()
        if ln.startswith("{") and key in ln:
            try:
                return json.loads(ln)
            except json.JSONDecodeError:
                continue
    return None


def last_line(text: str) -> str:
    """The end of a failed run's output (normally the exception), short enough for an event."""
    return next((ln.strip()[-200:] for ln in reversed(text.splitlines()) if ln.strip()), "no output")


def run(cmd: list[str], env: dict, log: Path, timeout: float) -> tuple[int, str]:
    log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           timeout=timeout)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired as ex:
        rc, out = 124, (ex.stdout or "") if isinstance(ex.stdout, str) else ""
    log.write_text(f"$ {' '.join(cmd)}\n# rc={rc} wall={time.time() - t0:.1f}s\n{out}")
    return rc, out


def lib_env(lib: Path, cores: int, extra: dict | None = None) -> dict:
    env = dict(os.environ, ORGANIC_LIB=str(lib), CORES=str(cores), DECK_RESULTS="0")
    for k in ("GOMAXPROCS", "CORES_REEXEC", "ORGANIC_PPROF", "ORGANIC_SET"):
        env.pop(k, None)   # the check measures the plain library; cores.py sets GOMAXPROCS from CORES
    env.update(extra or {})
    return env


# ---- the three measurements ----------------------------------------------------------------------------------------

def m_selfplay(lib: Path, cores: int, games: int, out: Path) -> dict:
    npz = out.with_suffix(".npz")
    rc, text = run([PY, "organic/bench_train.py", "collect", str(npz), "--go", A7_GO, "--games", str(games),
                    "--slots", "128", "--go-threads", str(cores)], lib_env(lib, cores), out.with_suffix(".log"), 900)
    npz.unlink(missing_ok=True)
    r = last_json(text, "games_per_s")
    if rc or not r:
        return {"error": f"rc={rc}", "tail": text[-300:]}
    return {"games_per_s": r["games_per_s"], "wall_s": r["wall_s"], "games": r["games"], "rows": r["rows"]}


def m_search(lib: Path, cores: int, pairs: int, out: Path) -> dict:
    jl = out.with_suffix(".jsonl")
    jl.unlink(missing_ok=True)
    rc, text = run([PY, "organic/look_202.py", "search", "--split", "train", "--tau", "0", "--cap", "64",
                    "--crown-cap", "64", "--pairs", "1000", "--seed", str(SEARCH_SEED), "--from", str(SEARCH_PAIR),
                    "--to", str(SEARCH_PAIR + pairs), "--chunk", str(pairs), "--go-threads", str(cores),
                    "--hours", "0.5", "--out", str(jl), "--extra", json.dumps(A8)],
                   lib_env(lib, cores), out.with_suffix(".log"), 1200)
    recs = [json.loads(x) for x in jl.read_text().splitlines() if x.strip()] if jl.exists() else []
    if rc or not recs:
        return {"error": f"rc={rc}", "tail": text[-300:]}
    r = recs[0]
    return {"ms_per_move": r["po_ms_per_decision"], "cpu_s": r["cpu_s"], "wall_s": r["wall_s"],
            "scores": r.get("pair_scores")}


def production_run(cfg) -> bool:
    """Is this config.json a real train_a4 run on this machine? Not another tool's (272's gate also records
    len_chunks), not a Kaggle/Colab run whose folder was fetched (its library is a Linux .so), not a smoke or bench."""
    a = cfg.get("args") if isinstance(cfg, dict) else None
    if not isinstance(a, dict) or not {"len_chunks", "minibatch", "updates"} <= a.keys():
        return False
    if (a["updates"] or 0) < MIN_UPDATES:
        return False
    return str((cfg.get("build") or {}).get("lib", "")).endswith(".dylib")


def newest_trainer_config() -> tuple[Path | None, dict]:
    best, cfg, best_m = None, {}, 0.0
    for depth in ("*", "*/*", "*/*/*"):
        for p in map(Path, glob.glob(str(ROOT / "organic/runs" / depth / "config.json"))):
            if BASE in p.parents:
                continue
            try:
                m, c = p.stat().st_mtime, json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if m > best_m and production_run(c):
                best, cfg, best_m = p, c, m
    return best, cfg


def norm_settings(args: dict) -> dict:
    """The speed settings with "off" written one way, so None, 0, False and "none" never look like a change."""
    out = {}
    for k in LEARNER_FLAGS:
        v = args.get(k)
        out[k] = LEARNER_DEFAULTS.get(k) if v in (None, False, 0, "", "none") else v
    return out


def learner_profile(settings: dict, source: str) -> dict:
    """The production trainer's speed settings on the fixed job."""
    settings = norm_settings(settings)
    flags = []
    for k, f in LEARNER_FLAGS.items():
        v = settings[k]
        if v is not None:
            flags += [f] if v is True else [f, str(v)]
    return {"settings_from": source, "init": A7, "flags": flags, "settings": settings}


def m_learner(prof: dict, lib: Path, cores: int, out: Path, batch_games: int) -> dict:
    key = hashlib.sha256(json.dumps([prof["init"], batch_games]).encode()).hexdigest()[:12]
    batch = BASE / "batches" / f"{key}.npz"
    if not batch.exists():
        batch.parent.mkdir(parents=True, exist_ok=True)
        tmp = batch.with_suffix(".tmp.npz")
        rc, text = run([PY, "organic/bench_train.py", "collect", str(tmp), "--go", A7_GO, "--games", str(batch_games),
                        "--slots", "128", "--go-threads", str(cores)], lib_env(lib, cores),
                       out.parent / "learner_batch.log", 1200)
        if rc or not tmp.exists():
            return {"error": f"collecting the learner's batch failed, rc={rc}: {last_line(text)}", "tail": text[-300:]}
        tmp.rename(batch)
    rc, text = run([PY, "organic/bench_train.py", "time", str(batch), "--device", "auto", "--ckpt", prof["init"],
                    "--epochs", "1", "--breakdown", "0", *prof["flags"]], lib_env(lib, cores), out.with_suffix(".log"),
                   1200)
    r = last_json(text, "rows_per_s")
    if rc or not r:
        return {"error": f"the learner's timing run failed, rc={rc}, batch {batch.name}: {last_line(text)}", "tail": text[-300:]}
    return {"rows_per_s": r.get("steady_rows_per_s") or r["rows_per_s"], "whole_rows_per_s": r["rows_per_s"],
            "device": r["device"], "rows": r["rows"],
            "torch": r.get("torch"), "wall_s": r["wall_s"], "batch": batch.stem}


# ---- comparing -----------------------------------------------------------------------------------------------------

def slowdown(metric: str, base: float, new: float) -> float:
    """Fraction slower (positive = the new library is slower)."""
    if metric == "ms_per_move":
        return new / base - 1.0
    return 1.0 - new / base


def ab(name: str, fn, metric: str, base_lib: Path, new_lib: Path, reps: int, threshold: float, out: Path) -> dict:
    res = {"metric": metric, "runs": [], "threshold": threshold}

    def pair(i: int) -> None:
        order = ["base", "new"] if i % 2 == 0 else ["new", "base"]
        r = {"rep": i, "order": order}
        for arm in order:
            r[arm] = fn(base_lib if arm == "base" else new_lib, out / f"{name}_{i:02d}_{arm}")
        if metric in r["base"] and metric in r["new"]:
            r["slowdown"] = round(slowdown(metric, r["base"][metric], r["new"][metric]), 4)
        res["runs"].append(r)
        print(json.dumps({"phase": name, "rep": i, "order": order, "base": r["base"].get(metric, r["base"]),
                          "new": r["new"].get(metric, r["new"]), "slowdown": r.get("slowdown")}), flush=True)

    for i in range(reps):
        pair(i)
        if i == 0 and "slowdown" not in res["runs"][0]:
            break   # an arm failed outright (e.g. an old library without a8's keys): no point repeating
    sd = [r["slowdown"] for r in res["runs"] if "slowdown" in r]
    if sd and statistics.median(sd) >= threshold:
        res["confirm"] = True
        for i in range(reps, reps + 2):
            pair(i)
        sd = [r["slowdown"] for r in res["runs"] if "slowdown" in r]
    if len(sd) < reps:   # a verdict from fewer pairs than asked for would hide the runs that failed
        bad = sorted({arm for r in res["runs"] for arm in ("base", "new") if metric not in r[arm]})
        res.update(verdict="error", note=f"{len(sd)} of {reps} paired runs completed ({' and '.join(bad)} library "
                   "failed)" + (f", median slowdown of those {statistics.median(sd):.1%}" if sd else "") +
                   "; see the arm logs")
        return res
    base_vals = [r["base"][metric] for r in res["runs"] if metric in r.get("base", {})]
    med = statistics.median(sd)
    res.update(median_slowdown=round(med, 4), min=round(min(sd), 4), max=round(max(sd), 4),
               base_median=statistics.median(base_vals),
               new_median=statistics.median([r["new"][metric] for r in res["runs"] if metric in r.get("new", {})]),
               base_cv=round(statistics.pstdev(base_vals) / statistics.mean(base_vals), 4) if len(base_vals) > 1 else None,
               verdict="slower" if med >= threshold else "faster" if med <= -threshold else "same")
    return res


def learner_check(prof: dict, lib: Path, cores: int, threshold: float, out: Path, batch_games: int) -> dict:
    prev = read_json(BASE / "learner_baseline.json")
    res = {"profile": prof, "runs": [m_learner(prof, lib, cores, out / "learner_0", batch_games)]}
    r0 = res["runs"][0]
    if "rows_per_s" not in r0:
        res.update(verdict="error", note=r0.get("error"))
        return res
    # bench_train: with --sync-depth the per-minibatch times no longer follow a sync, so compare whole passes
    whole = bool(prof["settings"].get("sync_depth") or
                 ((prev.get("profile") or {}).get("settings") or {}).get("sync_depth"))
    key = "whole_rows_per_s" if whole else "rows_per_s"
    if not prev or prev.get("batch") != r0.get("batch") or not prev.get(key):
        res.update(verdict="baseline-set", rows_per_s=r0["rows_per_s"],
                   note="measured but not compared: " + ("the stored result is for a different batch" if prev
                                                         else "no stored result yet"))
        return res
    sd = slowdown("rows_per_s", prev[key], r0[key])
    if sd >= threshold:   # confirm before flagging
        res["confirm"] = True
        r1 = m_learner(prof, lib, cores, out / "learner_1", batch_games)
        res["runs"].append(r1)
        if "rows_per_s" in r1:
            sd = min(sd, slowdown("rows_per_s", prev[key], r1[key]))
    vals = [r["rows_per_s"] for r in res["runs"] if "rows_per_s" in r]
    changed = {k: [prev["profile"]["settings"].get(k), v] for k, v in prof["settings"].items()
               if prev["profile"]["settings"].get(k) != v}
    if prev.get("torch") and r0.get("torch") and prev["torch"] != r0["torch"]:
        changed["torch"] = [prev["torch"], r0["torch"]]
    if prev.get("device") != r0.get("device"):   # e.g. no Metal after a torch change: compared, so it is flagged
        changed["device"] = [prev.get("device"), r0.get("device")]
    res.update(rows_per_s=max(vals), baseline_rows_per_s=prev["rows_per_s"], baseline_utc=prev.get("utc"),
               slowdown=round(sd, 4), changed=changed,
               verdict="slower" if sd >= threshold else "faster" if sd <= -threshold else "same")
    return res


def fresh_dir(name: str) -> Path:
    for k in range(100):
        d = BASE / (name if k == 0 else f"{name}.{k}")
        try:
            d.mkdir(parents=True)
            return d
        except FileExistsError:
            continue
    raise RuntimeError(f"no free run folder for {name}")


def read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def baseline_for(lib: Path) -> tuple[Path | None, dict]:
    """The stored baseline for this library's file name, else the most recent baseline of any name."""
    own = BASE / "baselines" / lib.name / "baseline.json"
    if own.exists():
        return own.parent / lib.name, read_json(own)
    cands = [Path(p) for p in glob.glob(str(BASE / "baselines" / "*" / "baseline.json"))]
    if not cands:
        return None, {}
    best = max(cands, key=lambda p: read_json(p).get("utc", ""))
    meta = read_json(best)
    return best.parent / meta["lib_name"], meta


def store_baseline(lib: Path, meta: dict) -> None:
    d = BASE / "baselines" / lib.name
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (lib.name + ".tmp")
    shutil.copy2(lib, tmp)
    tmp.rename(d / lib.name)
    (d / "baseline.json").write_text(json.dumps(meta, indent=1))


def other_running_jobs(own: str) -> list[dict]:
    q = read_json(ROOT / "experiments/QUEUE.json")
    return [{"id": j.get("id"), "resource": j.get("resource"), "cores": j.get("cores")}
            for j in q.get("jobs", []) if j.get("status") == "running" and j.get("id") != own]


def emit_event(kind: str, job: str, **extra) -> None:
    ev = {"utc": utc(), "event": kind, "job": job, "exp_id": "2026-12-20_253_post-build-speed-check", **extra}
    with (ROOT / "experiments/queue_events.jsonl").open("a") as fh:
        fh.write(json.dumps(ev, sort_keys=True) + "\n")


# ---- modes ---------------------------------------------------------------------------------------------------------

def cmd_check(a) -> int:
    lib = (ROOT / a.lib) if not Path(a.lib).is_absolute() else Path(a.lib)
    if not lib.exists():
        print(f"[253] no library at {lib}", file=sys.stderr)
        return 2
    cores = a.cores
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = fresh_dir(f"{stamp}_{lib.stem}")
    new_copy = out / lib.name   # measure a frozen copy: a rebuild during the check can't change the file under it
    shutil.copy2(lib, new_copy)
    base_lib, base_meta = baseline_for(lib)
    res = {"utc": utc(), "job": a.job, "lib": str(lib.relative_to(ROOT)) if ROOT in lib.parents else str(lib),
           "lib_sha": sha(new_copy), "cores": cores, "threshold": a.threshold, "reps": a.reps,
           "other_running": other_running_jobs(a.job)}
    res["baseline"] = {"lib": base_meta.get("lib"), "lib_sha": base_meta.get("lib_sha"), "utc": base_meta.get("utc"),
                       "same_name": bool(base_lib and base_lib.name == lib.name)} if base_lib else None
    print(f"[253] {res['lib']} sha {res['lib_sha']} vs baseline {res['baseline']}", flush=True)
    if a.force_ab:
        base_lib = new_copy
        res["baseline"] = "the same library (A/A)"
    phases = {}
    if base_lib is None:
        res["engine"] = "baseline-set"
        res["note"] = "first check: stored as the baseline, nothing compared"
    elif base_meta.get("lib_sha") == res["lib_sha"] and not a.force_ab:
        res["engine"] = "unchanged"
        res["note"] = "same bytes as the baseline: engine phases skipped"
    else:
        res["engine"] = "compared"
        if "selfplay" in a.phases:
            phases["selfplay"] = guarded(ab, "selfplay", lambda L, o: m_selfplay(L, cores, a.selfplay_games, o),
                                         "games_per_s", base_lib, new_copy, a.reps, a.threshold, out)
        if "search" in a.phases:
            phases["search"] = guarded(ab, "search", lambda L, o: m_search(L, cores, a.search_pairs, o),
                                       "ms_per_move", base_lib, new_copy, a.reps, a.threshold, out)
    if "learner" in a.phases:
        phases["learner"] = guarded(run_learner, a, new_copy, out)
    res["phases"] = phases
    return finish(a, res, out, lib, new_copy)


def guarded(fn, *args) -> dict:
    """A phase that raises is a phase that was not measured; the other phases' numbers are still kept."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return {"verdict": "error", "note": f"{type(exc).__name__}: {exc}"}


def run_learner(a, lib: Path | None, out: Path) -> dict:
    busy = [j for j in other_running_jobs(a.job) if j["resource"] in ("mac-gpu", "mac-gpu-side")]
    if busy:
        return {"verdict": "skipped", "note": f"the Mac GPU is in use by {[j['id'] for j in busy]}"}
    if lib is None:
        return {"verdict": "error", "note": "no engine library to run with: pass --lib"}
    cfg_path, cfg = newest_trainer_config()
    warn = None
    if cfg:
        settings, source = cfg["args"], str(cfg_path.relative_to(ROOT))
    else:
        settings, source = (read_json(BASE / "learner_baseline.json").get("profile") or {}).get("settings"), "last check"
        if not settings:
            settings, source = {}, "train_a4 defaults"
        warn = f"no production train_a4 run found: a change of trainer settings can't be seen (used {source})"
    if a.learner_settings:
        settings, source, warn = {**settings, **json.loads(a.learner_settings)}, "--learner-settings", None
    res = learner_check(learner_profile(settings, source), lib, a.cores, a.threshold, out, a.batch_games)
    if warn:
        res["warning"] = warn
    return res


def finish(a, res: dict, out: Path, lib: Path | None, new_copy: Path | None) -> int:
    phases = res.get("phases", {})
    engine = res.get("engine")
    slower = [k for k in PHASES if phases.get(k, {}).get("verdict") == "slower"]
    # what was asked for and has no number, with the reason. Engine phases may be left out only when there is nothing to
    # compare: the first check of all, or the same bytes as the baseline
    due = [k for k in PHASES if k in a.phases and (k == "learner" or engine == "compared")]
    missing = {k: phases.get(k, {}).get("note") or "did not run" for k in due
               if phases.get(k, {}).get("verdict") not in MEASURED}
    res["verdict"] = "regression" if slower else "not-measured" if missing else \
        engine if engine in ("baseline-set", "unchanged") else \
        "baseline-set" if engine is None and phases["learner"]["verdict"] == "baseline-set" else "pass"
    res["slower"], res["not_measured"] = slower, missing
    res["warnings"] = [f"{k}: {phases[k][w]}" for k in phases for w in ("warning", "note")
                       if phases[k].get(w) and k not in missing]
    if a.phases != set(PHASES) and lib is not None:
        res["warnings"].append(f"only {sorted(a.phases)} asked for")
    # the library becomes the baseline on its own metrics: both measured and neither slower (or --accept)
    engine_ok = engine == "baseline-set" or (engine == "compared" and all(
        phases.get(k, {}).get("verdict") in ("same", "faster") for k in ENGINE_PHASES))
    if lib is not None and new_copy is not None and engine != "unchanged" and not a.force_ab \
            and (engine_ok or a.accept):
        store_baseline(new_copy, {"lib": res["lib"], "lib_name": lib.name, "lib_sha": res["lib_sha"], "utc": res["utc"],
                                  "accepted": not engine_ok, "job": a.job})
        res["baseline_updated"] = True
    lp = phases.get("learner", {})
    if "rows_per_s" in lp and (lp.get("verdict") in ("same", "faster", "baseline-set") or a.accept):
        r0 = lp["runs"][0]
        (BASE / "learner_baseline.json").write_text(json.dumps(
            {"utc": res["utc"], "rows_per_s": lp["rows_per_s"], "profile": lp["profile"], "torch": r0.get("torch"),
             "whole_rows_per_s": max(r.get("whole_rows_per_s", 0) for r in lp["runs"]), "batch": r0.get("batch"), "device": r0.get("device")}, indent=1))
        lp["baseline_updated"] = True
    if new_copy is not None and new_copy.exists():
        new_copy.unlink()   # the stored baseline is its own copy
    (out / "result.json").write_text(json.dumps(res, indent=1))
    summary = {"utc": res["utc"], "job": a.job, "lib": res.get("lib"), "lib_sha": res.get("lib_sha"),
               "verdict": res["verdict"], "not_measured": sorted(missing), "dir": str(out.relative_to(ROOT)),
               **{f"{k}_slowdown": v.get("median_slowdown", v.get("slowdown")) for k, v in phases.items()},
               **{f"{k}_new": v.get("new_median", v.get("rows_per_s")) for k, v in phases.items()}}
    with (BASE / "history.jsonl").open("a") as fh:
        fh.write(json.dumps(summary) + "\n")
    print(json.dumps(summary), flush=True)
    for w in res["warnings"]:
        print(f"[253] warning: {w}", file=sys.stderr)
    for k, why in missing.items():
        print(f"[253] NOT MEASURED: {k}: {why}", file=sys.stderr)
    result = str((out / "result.json").relative_to(ROOT))
    if getattr(a, "expect_regression", False):
        ok = res["verdict"] == "regression" and not missing
        print(f"[253] planted slowdown {'flagged' if ok else 'NOT flagged'}: {res['verdict']}", flush=True)
        return 0 if ok else 1
    trial = bool(getattr(a, "base_dir", ""))   # a replay or trial: no events about it
    if slower:
        why = {k: phases[k].get("median_slowdown", phases[k].get("slowdown")) for k in slower}
        if "learner" in slower and phases["learner"].get("changed"):
            why["learner_changed"] = phases["learner"]["changed"]
        if not trial:
            emit_event("speed-regression", a.job or "speed-check", lib=res.get("lib"), slower=why,
                       not_measured=missing, result=result)
        print(f"[253] REGRESSION: {why} (>= {a.threshold:.0%} slower). Result {result}", file=sys.stderr)
    elif missing and not trial:
        emit_event("speed-not-measured", a.job or "speed-check", lib=res.get("lib"), not_measured=missing,
                   result=result)
    if slower and not a.warn_only:
        return 1
    return 3 if missing else 0


def learner_lib(a) -> Path | None:
    """The library a learner-only check runs with: --lib, else the last baseline, else the newest built one."""
    if a.lib:
        return ROOT / a.lib
    stored = baseline_for(Path("none"))[0]
    if stored and stored.exists():
        return stored
    libs = [p for p in (ROOT / "organic").glob("liborganic-*.dylib") if p.is_file()]
    return max(libs, key=lambda p: p.stat().st_mtime, default=None)


def cmd_learner(a) -> int:
    lib = learner_lib(a)
    if lib is not None and not lib.exists():
        print(f"[253] no library at {lib}", file=sys.stderr)
        return 2
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = fresh_dir(f"{stamp}_learner")
    res = {"utc": utc(), "job": a.job, "lib": None, "cores": a.cores, "threshold": a.threshold,
           "learner_lib": str(lib) if lib else None, "other_running": other_running_jobs(a.job),
           "phases": {"learner": guarded(run_learner, a, lib, out)}}
    return finish(a, res, out, None, None)


def cmd_status(_a) -> int:
    for p in sorted(glob.glob(str(BASE / "baselines" / "*" / "baseline.json"))):
        print("baseline", json.dumps(read_json(Path(p))))
    lb = read_json(BASE / "learner_baseline.json")
    if lb:
        print("learner ", json.dumps({k: lb[k] for k in ("utc", "rows_per_s")}), lb["profile"].get("settings"))
    h = BASE / "history.jsonl"
    lines = h.read_text().splitlines() if h.exists() else []
    for ln in lines[-10:]:
        print("history ", ln)
    hist = [json.loads(ln) for ln in lines]
    for k in PHASES:   # a metric nobody has measured for days shows here
        print("last measured", k, max((r["utc"] for r in hist if r.get(f"{k}_new") is not None), default="never"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["check", "learner", "status"])
    ap.add_argument("--lib", default="", help="check: the library just built; learner: the library to run "
                    "with (default: the last baseline)")
    ap.add_argument("--job", default=os.environ.get("QUEUE_JOB_ID", ""))
    ap.add_argument("--cores", type=int, default=int(float(os.environ.get("CORES", "8"))))
    ap.add_argument("--phases", default="selfplay,search,learner")
    ap.add_argument("--reps", type=int, default=3, help="paired (base, new) runs per engine phase")
    ap.add_argument("--threshold", type=float, default=0.05, help="flag a median slowdown at or above this")
    ap.add_argument("--selfplay-games", type=int, default=int(os.environ.get("SPEED_SELFPLAY_GAMES", "256")))
    ap.add_argument("--search-pairs", type=int, default=int(os.environ.get("SPEED_SEARCH_PAIRS", "1")))
    ap.add_argument("--batch-games", type=int, default=200, help="games in the cached learner batch")
    ap.add_argument("--force-ab", action="store_true", help="A/A: this library in both arms, whatever the baseline "
                    "is (the check's own noise); never stored as the engine baseline")
    ap.add_argument("--learner-settings", default="", help='JSON overriding the trainer settings read from its '
                    'config.json, e.g. \'{"len_chunks": 8}\' (the 17 Dec replay)')
    ap.add_argument("--base-dir", default="", help="keep baselines/history here instead (a replay or trial that must "
                    "not touch the real baselines)")
    ap.add_argument("--expect-regression", action="store_true", help="a planted slowdown: exit 0 only if it is "
                    "flagged; no speed-regression event")
    ap.add_argument("--accept", action="store_true", help="store this library/learner as the baseline even if slower")
    ap.add_argument("--warn-only", action="store_true", help="exit 0 on a regression (the event is still written); a "
                    "metric that was not measured still exits 3")
    a = ap.parse_args()
    a.phases = set(a.phases.split(","))
    if not a.phases <= set(PHASES):
        ap.error(f"--phases: unknown {sorted(a.phases - set(PHASES))}; choose from {','.join(PHASES)}")
    if a.reps < 1:
        ap.error("--reps must be at least 1")
    if a.base_dir:
        global BASE
        BASE = ROOT / a.base_dir
    BASE.mkdir(parents=True, exist_ok=True)
    if a.mode == "check":
        if not a.lib:
            ap.error("check needs --lib")
        return cmd_check(a)
    if a.mode == "learner":
        a.phases = {"learner"}
        return cmd_learner(a)
    return cmd_status(a)


if __name__ == "__main__":
    sys.exit(main())
