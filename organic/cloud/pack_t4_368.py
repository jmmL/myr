#!/usr/bin/env python3
"""Packs exp 368's T4 session (kaggle_t4_368.py): OUT/dataset (private dataset) and OUT/kernel (private GPU script). Uploads nothing.

  python organic/cloud/pack_t4_368.py OUT --user U --lib liborganic.so --libs DIR --cards GORGE/.cards --start START.pt --lists DIR
                                      --old-pool pool.tsv --in369 DIR [--name N] [--minutes 52]
      --libs: libopenblas.so.0, libgfortran.so.5 and libquadmath.so.0 if needed. --start: START.orgw lies beside it. --lists: mh3.tsv.gz, fdn.tsv.gz.
      --in369: exp 369's recorded moves. Only committed code is packed.
Then, only once this run is approved:
  kaggle datasets create -p OUT/dataset          # wait until `kaggle datasets status U/N` says ready
  kaggle kernels push -p OUT/kernel --accelerator NvidiaTeslaT4"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "organic"))
RUN = '''"""Exp 368 stage C on a Kaggle T4 (packed by pack_t4_368.py)."""
import hashlib, os, subprocess, sys, tarfile
from pathlib import Path
SHA, MINUTES = {sha!r}, {minutes!r}
found = [Path(d) / "bundle.dat" for d, _, f in os.walk("/kaggle/input", followlinks=True) if "bundle.dat" in f]
assert len(found) == 1, found
with open(found[0], "rb") as f:
    assert hashlib.file_digest(f, "sha256").hexdigest() == SHA, "not the bundle this kernel was packed with"
top = Path("/tmp/x368")
with tarfile.open(found[0]) as tf:
    tf.extractall(top, filter="data")
env = dict(os.environ, MINUTES=MINUTES, OUT="/kaggle/working/368", ORGANIC_LIB=str(top / "libs/liborganic.so"), GORGE_CARDS=str(top / "cards"),
           LD_LIBRARY_PATH=":".join([str(top / "libs"), *filter(None, [os.environ.get("LD_LIBRARY_PATH")])]), OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
           OMP_WAIT_POLICY="passive", CORES="4", ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1", ORGANIC_GONET="vec", ORGANIC_LEANROW="1",
           ORGANIC_AVX512="1" if " avx512f" in Path("/proc/cpuinfo").read_text() else "0", DECK_RESULTS="off", PYTHONUNBUFFERED="1")
env.pop("MPLBACKEND", None)
try:
    sys.exit(subprocess.run([sys.executable, "organic/cloud/kaggle_t4_368.py"], cwd=top / "mtg-rl", env=env, timeout=60 * float(MINUTES) + 240).returncode)
except subprocess.TimeoutExpired:
    print("stopped at the time limit")   # exit 0: what was measured is the kernel's output
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    for k in ("lib", "libs", "cards", "start", "lists", "old-pool", "in369"):
        ap.add_argument(f"--{k}", type=Path, required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--name", default="mtg-rl-368-t4", help="a name never used before")
    ap.add_argument("--minutes", default="52")
    a = ap.parse_args()
    if subprocess.run(["git", "-C", ROOT, "diff", "--quiet", "HEAD", "--", "organic"]).returncode:
        raise SystemExit("uncommitted changes in organic/")
    from draw_decks import decks
    data, kern, top = a.out / "dataset", a.out / "kernel", a.out / "top"
    for d in (data, kern, top / "libs", top / "cards", top / "mtg-rl/nets"):
        d.mkdir(parents=True)
    code = subprocess.run(["git", "-C", ROOT, "archive", "HEAD", "--", ":(glob)organic/*.py", "organic/card_rows", ":(glob)organic/cloud/*.py"],
                          capture_output=True, check=True).stdout
    subprocess.run(["tar", "-xf", "-", "-C", top / "mtg-rl"], input=code, check=True)
    shutil.copy(a.lib, top / "libs/liborganic.so")
    for f in a.libs.glob("*.so*"):
        if f.name != "liborganic.so":
            shutil.copy(f, top / "libs")
    for f in a.cards.iterdir():   # what the engine reads; not the card scripts
        if f.name in ("cards.lock", "tokenscripts", "kernel-tables") or f.name.startswith("ir-"):
            (shutil.copytree if f.is_dir() else shutil.copy)(f, top / "cards" / f.name)
    for x in (a.start, a.start.with_suffix(".orgw")):
        shutil.copy(x, top / f"mtg-rl/nets/start{x.suffix}")
    decks(a.lists / "mh3.tsv.gz", "train", 5000, 368, top / "mtg-rl/decks/mh3", a.old_pool)
    decks(a.lists / "fdn.tsv.gz", "train", 5000, 368, top / "mtg-rl/decks/fdn")
    shutil.copytree(a.in369, top / "mtg-rl/in369")
    with tarfile.open(data / "bundle.dat", "w:gz", compresslevel=1) as tf:
        for d in sorted(top.iterdir()):
            tf.add(d, d.name)
    with open(data / "bundle.dat", "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    slug = f"{a.name}-k"
    (data / "dataset-metadata.json").write_text(json.dumps({"title": a.name, "id": f"{a.user}/{a.name}", "licenses": [{"name": "other"}]}))
    (kern / "run.py").write_text(RUN.format(sha=sha, minutes=a.minutes))
    (kern / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{a.user}/{slug}", "title": slug, "code_file": "run.py", "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": True, "enable_internet": True, "machine_shape": "NvidiaTeslaT4", "dataset_sources": [f"{a.user}/{a.name}"],
        "competition_sources": [], "kernel_sources": []}, indent=1))
    rev = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    print(f"[368] {(data / 'bundle.dat').stat().st_size / 1e6:.0f} MB, code {rev[:10]}, sha256 {sha[:16]}")


if __name__ == "__main__":
    main()
