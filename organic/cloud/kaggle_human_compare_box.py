"""Package the frozen checkpoints and committed replay probe into a private Kaggle dataset."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time

from kaggle_human_box import FILES, KAGGLE, ROOT, user

SLUG = "mtg-rl-human-294"
FILES = [*FILES, "organic/compare_human_294.py"]
ARTIFACTS = [
    "organic/runs/283-human-play/pilot2-shards/cards_meta.pt",
    "organic/runs/283-human-play/pretrained/final.pt",
    "organic/runs/170-retrain-corrected/pick/final.pt",
    "organic/runs/234-mh3-adaptation/M2/final.pt",
]


def main():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with tempfile.TemporaryDirectory(prefix="human294-box-") as temp:
        folder = Path(temp)
        with tarfile.open(folder / "human294.tgz", "w:gz") as tar:
            for name in FILES:
                data = subprocess.check_output(["git", "show", f"{revision}:{name}"], cwd=ROOT)
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
            for name in ARTIFACTS:
                tar.add(ROOT / name, arcname=name)
            data = (revision + "\n").encode()
            entry = tarfile.TarInfo("HUMAN_COMPARE_REVISION")
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
        ident = f"{user()}/{SLUG}"
        (folder / "dataset-metadata.json").write_text(json.dumps({"id": ident, "title": "Private frozen model comparison 294", "licenses": [{"name": "other"}]}))
        check = subprocess.run([KAGGLE, "datasets", "status", ident], capture_output=True, text=True)
        existing = check.returncode == 0
        cmd = [KAGGLE, "datasets", "version" if existing else "create", "-p", str(folder)]
        if existing:
            cmd.extend(["-m", f"exp 294 {revision[:10]}"])
        subprocess.run(cmd, check=True)  # private is the CLI default; never pass --public
        for _ in range(60):
            check = subprocess.run([KAGGLE, "datasets", "status", ident], capture_output=True, text=True)
            if check.returncode == 0 and "ready" in (check.stdout + check.stderr).lower():
                print("Private comparison overlay ready", flush=True)
                return
            time.sleep(15)
        raise TimeoutError("Private comparison overlay did not become ready")


if __name__ == "__main__":
    main()
