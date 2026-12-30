"""Private native-comparison overlay on the existing 274 CPU box."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time

from kaggle_human_box import KAGGLE, ROOT, user

SLUG = "mtg-rl-human-294-native"
BASE = "501a5bdecc"
SOURCE_FILES = [
    "organic/compare_human_294.py", "organic/run_294.sh", "organic/cloud/run_human_native_294.sh", "organic/cloud/run_human_deals_294.sh",
    "organic/patches/294-fork-context.patch", "organic/fork_268.py", "organic/pad_217.py", "organic/convert_227.py",
    "organic/export_go.py", "organic/env.py", "organic/card_rows.py", "organic/card_rows/fdnblbmh3.npz", "organic/model.py", "organic/cores.py", "organic/heavy_guard.py",
    "organic/human_data.py", "organic/human_pretrain.py", "organic/human_full.py", "organic/rollout.py", "organic/sealed.py", "organic/sealed/mh3.tsv", "organic/sealed/mh3-30dec.tsv", "organic/sealed/fdn-30dec.tsv",
]
MODEL_FILES = [
    "organic/runs/170-retrain-corrected/pick/final.pt", "organic/runs/170-retrain-corrected/pick/final.orgw",
    "organic/runs/283-human-play/pretrained/fdn.orgw",
    "organic/runs/283-human-play/pretrained/final.orgw", "organic/runs/200-mulligan/open_fit/open_rule.json",
    "organic/runs/200-mulligan/bottom_fit/bottom_rule.json", "organic/runs/280-searched-anchors/crown_decks.tsv",
]


def main():
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    sealed = {line.split("\t")[0] for line in (ROOT / MODEL_FILES[-1]).read_text().splitlines() if line and not line.startswith("#")}
    with tempfile.TemporaryDirectory(prefix="human294-native-") as temp:
        folder = Path(temp)
        source = folder / "gorge294.tgz"
        subprocess.run(["git", "-C", str(ROOT / "gorge-dz"), "archive", "--format=tar.gz", "-o", str(source), BASE], check=True)
        with tarfile.open(folder / "native294.tgz", "w:gz", compresslevel=1) as tar:
            tar.add(source, arcname="organic/runs/294-human-vs-a8/gorge294.tgz")
            for name in SOURCE_FILES:
                data = subprocess.check_output(["git", "show", f"{rev}:{name}"], cwd=ROOT)
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
            for name in MODEL_FILES:
                tar.add(ROOT / name, arcname=name)
            for pool_name in ("gorge", "gorge-mh3"):
                pool = Path("draft-zero/data") / pool_name
                tar.add(ROOT / pool / "pool.tsv", arcname=str(pool / "pool.tsv"))
                for line in (ROOT / pool / "pool.tsv").read_text().splitlines()[1:]:
                    name, split, *_ = line.split("\t")
                    if (split == "eval" and name not in sealed) or (pool_name == "gorge-mh3" and split == "train"):
                        path = pool / "decks" / f"{name}.json"
                        tar.add(ROOT / path, arcname=str(path))
            data = f"top={rev}\ngorge={BASE}\npatch=organic/patches/294-fork-context.patch\n".encode()
            entry = tarfile.TarInfo("organic/runs/294-human-vs-a8/native_revision.txt")
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
        source.unlink()
        ident = f"{user()}/{SLUG}"
        (folder / "dataset-metadata.json").write_text(json.dumps({"id": ident, "title": "Private human versus a8 native evaluation 294", "licenses": [{"name": "other"}]}))
        check = subprocess.run([KAGGLE, "datasets", "status", ident], capture_output=True, text=True)
        existing = check.returncode == 0
        command = [KAGGLE, "datasets", "version" if existing else "create", "-p", str(folder)]
        if existing:
            command.extend(["-m", f"exp 294 {rev[:10]}"])
        subprocess.run(command, check=True)
        for _ in range(60):
            check = subprocess.run([KAGGLE, "datasets", "status", ident], capture_output=True, text=True)
            if check.returncode == 0 and "ready" in (check.stdout + check.stderr).lower():
                time.sleep(90)  # an existing dataset reports ready before its new version is
                print("Private native overlay ready", flush=True)
                return
            time.sleep(15)
        raise TimeoutError("Private native overlay did not become ready")


if __name__ == "__main__":
    main()
