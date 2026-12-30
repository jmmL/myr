#!/usr/bin/env python3
"""Inspect experiment plans and build pinned engine artifacts."""
import argparse
import csv
import ctypes
import datetime
import math
import re
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "experiments/INDEX.tsv"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def command(*args, cwd=ROOT, env=None):
    return subprocess.check_output(args, cwd=cwd, text=True, env=env).strip()


def capabilities(path):
    lib = ctypes.CDLL(str(path.resolve()))
    lib.org_capabilities.restype = ctypes.c_void_p
    lib.org_free_string.argtypes = [ctypes.c_void_p]
    lib.org_free_string.restype = None
    pointer = lib.org_capabilities()
    if not pointer:
        raise ValueError("engine returned an empty capabilities response")
    try:
        return json.loads(ctypes.string_at(pointer))
    finally:
        lib.org_free_string(pointer)


def verify_build(path):
    manifest = json.loads((path / "manifest.json").read_text())
    if path.name != build_id(manifest["inputs"]):
        raise ValueError(f"engine build ID mismatch in {path}")
    names = set(manifest["sha256"])
    library = manifest["library"]
    if library not in {"liborganic.dylib", "liborganic.so"} or names != {library, "liborganic.h", "orgmatch"}:
        raise ValueError(f"engine manifest has unexpected files in {path}")
    for name, expected in manifest["sha256"].items():
        if digest(path / name) != expected:
            raise ValueError(f"engine file hash mismatch for {name}")
    return manifest


def build_id(inputs):
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def build(engine, output, tags):
    engine, output = engine.resolve(), output.resolve()
    env = os.environ.copy()
    env.update(GOFLAGS="", GOMAXPROCS="2", CGO_ENABLED="1")
    revision = command("git", "rev-parse", "HEAD", cwd=engine)
    if command("git", "status", "--porcelain", "--untracked-files=normal", "--", ".", cwd=engine):
        raise ValueError("commit the engine inputs in the isolated checkout before building")
    toolchain = json.loads(command("go", "env", "-json", "GOOS", "GOARCH", "GOVERSION", "CC",
                                   "CGO_CFLAGS", "CGO_CPPFLAGS", "CGO_CXXFLAGS", "CGO_LDFLAGS",
                                   cwd=engine, env=env))
    inputs = {"revision": revision, "go": toolchain, "tags": tags, "flags": ["-trimpath", "-buildvcs=false"]}
    target = output / build_id(inputs)
    if target.exists():
        verify_build(target)
        return target
    output.mkdir(parents=True, exist_ok=True)
    library = "liborganic.dylib" if toolchain["GOOS"] == "darwin" else "liborganic.so"
    if not {"darwin", "linux"}.issuperset([toolchain["GOOS"]]):
        raise ValueError("the shared engine build currently supports Darwin and Linux")
    with tempfile.TemporaryDirectory(prefix=".build-", dir=output) as staging:
        stage = Path(staging)
        flags = ["go", "build", "-p", "1", *inputs["flags"], "-tags", tags]
        subprocess.run([*flags, "-buildmode=c-shared", "-o", str(stage / library), "./organic/cmd/liborganic"],
                       check=True, cwd=engine, env=env)
        subprocess.run([*flags, "-o", str(stage / "orgmatch"), "./organic/cmd/orgmatch"],
                       check=True, cwd=engine, env=env)
        if (command("git", "rev-parse", "HEAD", cwd=engine) != revision
                or command("git", "status", "--porcelain", "--untracked-files=normal", "--", ".", cwd=engine)):
            raise ValueError("engine checkout changed during the build")
        manifest = {"inputs": inputs, "library": library, "capabilities": capabilities(stage / library),
                    "sha256": {name: digest(stage / name) for name in (library, "liborganic.h", "orgmatch")}}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        try:
            stage.rename(target)
        except OSError:
            if not target.exists():
                raise
    verify_build(target)
    return target


def registry():
    with INDEX.open() as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def plan(exp):
    matches = [row for row in registry() if exp in (row["exp_id"], row["exp_id"].split("_")[1])]
    if len(matches) != 1:
        raise ValueError(f"expected one registry entry for {exp}")
    row = matches[0]
    if not (ROOT / row["report_file"]).is_file():
        raise ValueError(f"missing report for {row['exp_id']}")
    queue = ROOT / "experiments/QUEUE.json"
    jobs = json.loads(queue.read_text())["jobs"] if queue.exists() else []
    return {"registration": row, "jobs": [job for job in jobs if job["exp_id"] == row["exp_id"]]}


def match_manifest(config, engine, assets):
    """Pin a full comparison before distributing its contiguous deal ranges."""
    build = verify_build(engine)
    cfg = json.loads(config.read_text())
    if cfg.get("playout_clairvoyant") or cfg.get("record"):
        raise ValueError("match manifests require redacted inference and no training records")
    deals = cfg["deals"]
    if not deals or len(deals) % 2:
        raise ValueError("expected complete seat-swapped pairs")
    for i in range(0, len(deals), 2):
        a, b = deals[i:i + 2]
        if a["Learner"] != 0 or b["Learner"] != 1 or any(a[k] != b[k] for k in ("A", "B", "Seed")):
            raise ValueError(f"deals {i} and {i + 1} are not seat-swapped")
    resources = set(cfg["decks"])
    for key in ("go_net", "playout_rollout", "playout_judge", "open_net", "bottom_net", "opp_mix"):
        resources.update(path for path in cfg.get(key, []) if path)
    if len(cfg.get("go_net", [])) != 2 or not all(cfg["go_net"]):
        raise ValueError("orgmatch requires two Go model exports")
    if cfg.get("opp_belief_pool"):
        resources.add(cfg["opp_belief_pool"])
    resources.update(str(path) for path in assets)
    inputs = {"config_sha256": digest(config), "engine": build["sha256"],
              "assets": {name: digest(Path(name)) for name in sorted(resources)}}
    return {"manifest": build_id(inputs), "pairs": len(deals) // 2,
            "config": str(config.resolve()), "inputs": inputs}


def register(args):
    if not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", args.slug):
        raise ValueError("use a lowercase, hyphenated experiment slug")
    for field in (args.title, args.hypothesis, args.predicted, args.metric, args.agent):
        if not field.strip() or any(c in field for c in "\r\n\t"):
            raise ValueError("registration fields must be nonempty single lines")
    if not all(math.isfinite(x) and x > 0 for x in (args.wall_hours, args.cpu_hours)):
        raise ValueError("wall and CPU caps must be positive finite numbers")
    sys.path.insert(0, str(ROOT / "experiments"))
    import audit

    with audit.registry_lock():
        header, rows = audit.read_tsv(INDEX)
        number = max((int(r[0].split("_")[1]) for r in rows), default=0) + 1
        day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        exp_id = f"{day}_{number:03d}_{args.slug}"
        report = Path("experiments") / f"{exp_id}.md"
        artifacts = f"organic/runs/{number:03d}-{args.slug}/"
        row = dict(exp_id=exp_id, date=day, agent=args.agent, lane=args.lane, status="planned",
                   hypothesis=args.hypothesis, budget_wall_h=str(args.wall_hours), budget_cpu_h=str(args.cpu_hours),
                   games="0", primary_metric=args.metric, artifact_path=artifacts,
                   report_file=str(report), predicted=args.predicted)
        with (ROOT / report).open("x") as stream:
            stream.write(f"""---
id: {exp_id}
date: {day}
agent: {json.dumps(args.agent)}
lane: {args.lane}
status: planned
branch_or_commit: pending
seed: {args.seed}
budget_wall_h: {args.wall_hours}
budget_cpu_h: {args.cpu_hours}
games: 0
records: 0
artifacts: {artifacts}
---

# {args.title}

## 1. Hypothesis and prediction

{args.hypothesis}

Expected result. {args.predicted}

## 2. Setup and reproducibility

Record the resolved commands, data, versions and hidden-information check.

## 3. Compute budget and resource plan

Record resource, bottleneck, utilisation, checkpoint interval and cost.

## 4. Evaluation

Primary measure. {args.metric}

Record coverage, uncertainty and the decision rule before scheduling.

## 5. Diagnostics

Pending.

## 6. Verdict and follow-up

Planned. Record the result here and in INDEX.tsv.

See [the full experiment template](TEMPLATE.md).
""")
        rows.append([row.get(key, "") for key in header])
        audit.write_tsv(INDEX, header, rows)
    return str(report)


def check_queue(path):
    jobs = json.loads(path.read_text())["jobs"]
    by_id = {job["id"]: job for job in jobs}
    if len(by_id) != len(jobs):
        raise ValueError("duplicate job IDs")
    registered = {row["exp_id"]: row for row in registry()}
    checked, visiting = set(), set()

    def visit(job_id):
        if job_id in visiting:
            raise ValueError(f"dependency cycle at {job_id}")
        if job_id in checked:
            return
        job = by_id.get(job_id)
        if job is None:
            raise ValueError(f"unknown job dependency {job_id}")
        visiting.add(job_id)
        for dep in job.get("depends_on", []):
            visit(dep)
        visiting.remove(job_id)
        checked.add(job_id)
        if job.get("status", "pending") != "pending":
            return
        reg = registered.get(job.get("exp_id"))
        if reg is None or not (ROOT / reg["report_file"]).is_file():
            raise ValueError(f"{job_id} has no registered report")
        for field in ("wall_cap_h", "cpu_cap_h"):
            cap = float(job.get(field, 0))
            if not math.isfinite(cap) or cap <= 0:
                raise ValueError(f"{job_id} needs a positive finite {field}")
        if not (job.get("command") or job.get("kaggle")):
            raise ValueError(f"{job_id} needs a command or Kaggle configuration")

    for job_id in by_id:
        visit(job_id)
    return len(checked)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="operation", required=True)
    sub.add_parser("doctor")
    sub.add_parser("status")
    p = sub.add_parser("new")
    p.add_argument("slug")
    p.add_argument("--title", required=True)
    p.add_argument("--hypothesis", required=True)
    p.add_argument("--predicted", required=True)
    p.add_argument("--metric", required=True)
    p.add_argument("--agent", default="Codex")
    p.add_argument("--lane", default="bench", choices=("bench", "eval-pilot", "search-az", "policy-pg"))
    p.add_argument("--wall-hours", required=True, type=float)
    p.add_argument("--cpu-hours", required=True, type=float)
    p.add_argument("--seed", default=0, type=int)
    p = sub.add_parser("check-queue")
    p.add_argument("file", type=Path)
    p = sub.add_parser("plan")
    p.add_argument("experiment")
    p = sub.add_parser("results")
    p.add_argument("files", nargs="+", type=Path)
    p = sub.add_parser("build")
    p.add_argument("--engine", type=Path, required=True)
    p.add_argument("--output", type=Path, default=ROOT / "organic/runs/engine-builds")
    p.add_argument("--tags", default="")
    p = sub.add_parser("match-manifest")
    p.add_argument("config", type=Path)
    p.add_argument("--build", required=True, type=Path)
    p.add_argument("--asset", action="append", type=Path, default=[])
    p = sub.add_parser("verify-build")
    p.add_argument("directory", type=Path)
    args = ap.parse_args()

    try:
        if args.operation == "doctor":
            queue_ready = (ROOT / "experiments/QUEUE.json").is_file()
            print(json.dumps({"repository": str(ROOT), "go": shutil.which("go"), "python": sys.executable,
                              "experiments": len(registry()), "queue_config_exists": queue_ready}, indent=2))
        elif args.operation == "status":
            subprocess.run([sys.executable, str(ROOT / "organic/exp_queue.py"), "--status"], check=True)
        elif args.operation == "new":
            print(register(args))
        elif args.operation == "check-queue":
            print(f"Validated {check_queue(args.file)} queue entries")
        elif args.operation == "plan":
            print(json.dumps(plan(args.experiment), indent=2))
        elif args.operation == "results":
            sys.path.insert(0, str(ROOT / "organic"))
            from pair_results import read_records, summarize
            print(json.dumps(summarize(read_records(args.files)), indent=2))
        elif args.operation == "build":
            print(build(args.engine, args.output, args.tags))
        elif args.operation == "match-manifest":
            print(json.dumps(match_manifest(args.config, args.build, args.asset), indent=2))
        else:
            print(json.dumps(verify_build(args.directory), indent=2))
    except (ValueError, KeyError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
