#!/usr/bin/env python3
"""Capture queue recipes and content-addressed copies without editing live experiments."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "experiments/REFRACTOR_PIN_INPUTS.json"
QUEUE = ROOT / "experiments/QUEUE.json"
STORE = ROOT / "organic/runs/refactor-pins"
SAFE_ENV = {"ORGANIC_LIB", "GORGE_REV", "GOMAXPROCS", "GODEBUG", "DS_SLUG", "LIBS_SLUG", "PAIRS", "CHUNK", "MAX"}
SAFE_CLOUD_ENV = {
    "ENABLE_INTERNET", "EVAL_MODEL0", "EVAL_MODEL1", "EVAL_TOTAL_PAIRS", "EVAL_CHUNK",
    "EVAL_WORKERS", "EVAL_TAG", "EVAL_EXTRA", "EVAL_STOP_Z", "EVAL_STOP_EQ", "EVAL_STOP_STEP",
    "EVAL_P_START", "EVAL_P_END", "EVAL_TURNS", "EVAL_DEPTH", "EVAL_INCLUDE_EVAL",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git_revision(path):
    result = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], text=True, capture_output=True)
    return result.stdout.strip() if result.returncode == 0 else None


def stamp(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def copy_object(source, objects):
    """Pin actual bytes and check that a concurrent writer did not change the input."""
    before = stamp(source)
    sha = digest(source)
    target = objects / sha
    if not target.exists():
        with tempfile.TemporaryDirectory(prefix=".pin-", dir=objects) as temp:
            candidate = Path(temp) / "blob"
            if sys.platform == "darwin":
                clone = subprocess.run(["/bin/cp", "-c", "-p", str(source), str(candidate)],
                                       capture_output=True).returncode == 0
            else:
                clone = False
            if not clone:
                shutil.copy2(source, candidate)
            if digest(candidate) != sha or stamp(source) != before:
                raise ValueError(f"file changed during capture: {source}")
            candidate.chmod(0o444 | (source.stat().st_mode & 0o111))
            os.replace(candidate, target)
    if stamp(source) != before:
        raise ValueError(f"file changed during capture: {source}")
    return {"sha256": sha, "bytes": before[2], "executable": bool(source.stat().st_mode & 0o111)}


def manifest_digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capture(paths, objects, captured):
    records = {}
    for name in paths:
        root = ROOT / name
        children = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else [root]
        for file in children:
            relative = str(file.relative_to(ROOT))
            if not file.is_file():
                records[relative] = {"status": "missing"}
                continue
            if relative not in captured:
                captured[relative] = copy_object(file, objects)
                if file.suffix in {".dylib", ".so"} or file.name == "orgmatch":
                    result = subprocess.run(["go", "version", "-m", str(file)],
                                            text=True, capture_output=True)
                    if result.returncode == 0:
                        captured[relative]["go_build"] = result.stdout.splitlines()[0].split(": ", 1)[-1]
                        captured[relative]["go_vcs"] = [
                            line.strip().removeprefix("build\t") for line in result.stdout.splitlines()
                            if line.strip().startswith(("build\tvcs.", "build\tGOARCH=", "build\tGOOS="))
                        ]
            records[relative] = captured[relative]
    return records


def recipe(job):
    result = {k: job[k] for k in ("id", "exp_id", "stage", "description", "command", "cwd", "resource",
                                  "exclusive", "wall_cap_h", "cpu_cap_h", "depends_on", "wait_for_terminal",
                                  "gate", "scope_paths", "log_path", "use_run_logged") if k in job}
    result["env"] = {k: v for k, v in job.get("env", {}).items() if k in SAFE_ENV}
    result["omitted_env_keys"] = sorted(set(job.get("env", {})) - SAFE_ENV)
    if "kaggle" in job:
        remote = job["kaggle"]
        result["kaggle"] = {k: remote[k] for k in ("mode", "slug_prefix", "shards", "total_pairs", "hours",
                                                   "seed", "out_dir") if k in remote}
        result["kaggle"]["extra_env"] = {k: v for k, v in remote.get("extra_env", {}).items()
                                         if k in SAFE_CLOUD_ENV}
        result["kaggle"]["omitted_env_keys"] = sorted(set(remote.get("extra_env", {})) - SAFE_CLOUD_ENV)
    return result


def deck_inventory(objects):
    index = ROOT / "draft-zero/data/gorge/pool.tsv"
    index_sha = digest(index)
    rows = []
    missing = []
    with index.open() as stream:
        for entry in csv.DictReader(stream, delimiter="\t"):
            name = entry["deck"]
            deck = index.parent / "decks" / (name + ".json")
            if deck.is_file():
                rows.append({"deck": name, "split": entry["split"], "sha256": digest(deck)})
            else:
                missing.append(name)
    if index_sha != digest(index):
        raise ValueError("deck pool index changed during capture")
    listing = {"index_sha256": index_sha, "decks": rows, "missing": missing}
    data = json.dumps(listing, sort_keys=True, separators=(",", ":")).encode()
    key = hashlib.sha256(data).hexdigest()
    if not (objects / key).exists():
        with tempfile.TemporaryDirectory(prefix=".decks-", dir=objects) as temp:
            path = Path(temp) / "inventory.json"
            path.write_bytes(data)
            path.chmod(0o444)
            os.replace(path, objects / key)
    return {"sha256": key, "deck_count": len(rows), "missing": missing,
            "copies_deck_files": False, "index_sha256": index_sha}


def snapshot(output, with_decks, only=None):
    objects = STORE / "sha256"
    objects.mkdir(parents=True, exist_ok=True)
    rules = json.loads(RULES.read_text())
    queue = json.loads(QUEUE.read_text())
    if only and only - rules["experiments"].keys():
        raise ValueError(f"unknown experiment numbers: {sorted(only - rules['experiments'].keys())}")
    captured = {}
    shared = capture(rules["shared"], objects, captured)
    experiments = {}
    for number, spec in rules["experiments"].items():
        if only and number not in only:
            continue
        jobs = [j for j in queue["jobs"] if j["id"].startswith(number + "-")]
        experiments[number] = {"jobs": [recipe(j) for j in jobs],
                               "status_at_capture": {j["id"]: j["status"] for j in jobs},
                               "files": capture(spec["files"], objects, captured),
                               "generated_inputs": spec["generated"]}
    result = {"format": 1, "root_revision": git_revision(ROOT), "engine_checkout": git_revision(ROOT / "gorge-organic"),
              "draftzero_revision": git_revision(ROOT / "draft-zero"), "shared": shared, "experiments": experiments}
    if with_decks:
        result["deck_inventory"] = deck_inventory(objects)
    result["manifest_sha256"] = manifest_digest(result)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    verify(output)
    return result


def verify(path):
    manifest = json.loads(path.read_text())
    expected = manifest.pop("manifest_sha256")
    if expected != manifest_digest(manifest):
        raise ValueError("manifest digest mismatch")
    scopes = [manifest["shared"], *(exp["files"] for exp in manifest["experiments"].values())]
    objects = {v["sha256"] for scope in scopes for v in scope.values() if "sha256" in v}
    if "deck_inventory" in manifest:
        objects.add(manifest["deck_inventory"]["sha256"])
    for key in sorted(objects):
        if digest(STORE / "sha256" / key) != key:
            raise ValueError(f"bad payload digest: {key}")
    print(f"Verified {len(objects)} pinned objects for {len(manifest['experiments'])} experiments")


def archive_decks(snapshot_path):
    manifest = json.loads(snapshot_path.read_text())
    key = manifest["deck_inventory"]["sha256"]
    objects = STORE / "sha256"
    inventory_file = objects / key
    if digest(inventory_file) != key:
        raise ValueError("deck inventory changed")
    inventory = json.loads(inventory_file.read_text())
    if inventory["missing"]:
        raise ValueError("cannot archive an incomplete deck inventory")
    with tempfile.TemporaryDirectory(prefix=".deck-archive-", dir=objects) as temp:
        payload = Path(temp) / "decks.tar.gz"
        with payload.open("wb") as compressed:
            with gzip.GzipFile(fileobj=compressed, filename="", compresslevel=3, mtime=0) as zipped:
                with tarfile.open(fileobj=zipped, mode="w|") as archive:
                    def add(relative, expected):
                        data = (ROOT / relative).read_bytes()
                        if hashlib.sha256(data).hexdigest() != expected:
                            raise ValueError(f"changed deck input {relative}")
                        info = tarfile.TarInfo(relative)
                        info.size = len(data)
                        info.mode = 0o444
                        archive.addfile(info, io.BytesIO(data))

                    add("draft-zero/data/gorge/pool.tsv", inventory["index_sha256"])
                    for entry in inventory["decks"]:
                        name = entry["deck"]
                        if Path(name).name != name:
                            raise ValueError("noncanonical deck file name")
                        add(f"draft-zero/data/gorge/decks/{name}.json", entry["sha256"])
        sha = digest(payload)
        payload.chmod(0o444)
        target = objects / sha
        os.replace(payload, target)
        record = {"archive_sha256": sha, "archive_bytes": target.stat().st_size,
                  "inventory_sha256": key, "decks": len(inventory["decks"])}
        print(json.dumps(record, indent=2))
        return record


def materialize(snapshot_path, number, destination):
    manifest = json.loads(snapshot_path.read_text())
    expected = manifest.pop("manifest_sha256")
    if manifest_digest(manifest) != expected:
        raise ValueError("manifest digest mismatch")
    recipe_entry = manifest["experiments"][number]
    files = manifest["shared"] | recipe_entry["files"]
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".materialize-", dir=destination.parent) as temp:
        stage = Path(temp)
        for relative, record in files.items():
            suffix = Path(relative)
            if suffix.is_absolute() or ".." in suffix.parts:
                raise ValueError(f"invalid captured path: {relative}")
            if record.get("status") == "missing":
                raise ValueError(f"snapshot does not contain {relative}")
            source = STORE / "sha256" / record["sha256"]
            target = stage / suffix
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if digest(target) != record["sha256"]:
                raise ValueError(f"pinned copy failed verification for {relative}")
            target.chmod(0o755 if record["executable"] else 0o644)
        replay = {"manifest_sha256": expected, "experiment": number, "jobs": recipe_entry["jobs"],
                  "remaining_generated_inputs": recipe_entry["generated_inputs"],
                  "deck_inventory": manifest.get("deck_inventory")}
        (stage / "PINNED_RECIPE.json").write_text(json.dumps(replay, indent=2) + "\n")
        stage.rename(destination)
    print(f"Verified and staged {len(files)} captured files for experiment {number} in {destination}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    action = ap.add_mutually_exclusive_group(required=True)
    action.add_argument("--snapshot", type=Path)
    action.add_argument("--verify", type=Path)
    action.add_argument("--archive-decks", type=Path)
    action.add_argument("--materialize", type=Path)
    ap.add_argument("--experiment")
    ap.add_argument("--destination", type=Path)
    ap.add_argument("--deck-inventory", action="store_true")
    ap.add_argument("--only", nargs="+", help="capture just these configured experiment numbers")
    args = ap.parse_args()
    if args.snapshot:
        snapshot(args.snapshot, args.deck_inventory, set(args.only or ()))
    elif args.verify:
        verify(args.verify)
    elif args.archive_decks:
        archive_decks(args.archive_decks)
    else:
        if not args.experiment or not args.destination:
            ap.error("--materialize needs --experiment and --destination")
        materialize(args.materialize, args.experiment, args.destination)


if __name__ == "__main__":
    main()
