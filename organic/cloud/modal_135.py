"""Exp 135 on Modal CPU (2026-12-14: best-value Modal instance): plain PPO (P) vs
targeted early-stop search self-play (TS), both from a6, side by side on identical containers.

Box: organic/cloud/pack.sh with CKPT=a6 (098 J final), NAME=a6, GORGE_REV=<135 engine commit>, train decks only.
In-training checks play a "check" slice (every 100th train deck relabelled eval, removed from training), so the
real held-out decks never leave the Mac; the raw screen and the search confirmation run later on Mac/Kaggle.

  modal run organic/cloud/modal_135.py --task upload --tarball organic/runs/135-targeted-search-train/box.tar.gz
  modal run organic/cloud/modal_135.py --task smoke              # 2 updates per arm, small, prints throughput
  modal run --detach organic/cloud/modal_135.py --task train --hours 3.0
  modal volume get mtg-rl-085-vol /135 organic/runs/135-targeted-search-train/modal/

Cost guard: each container's hard timeout is hours + 0.6 h, so the most one arm can cost is
(hours + 0.6) x (CORES x $0.0473 + MEM_GiB x $0.008) (Modal CPU rates, 2026-12-14; CORES are physical, 2 vCPUs each).
The run dir lives on the volume and is committed every 5 minutes, so a timeout loses at most 5 minutes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import modal

GO_VERSION = "go1.27.4"
VOL_NAME = "mtg-rl-085-vol"
VOL_PATH = Path("/vol")
BOX = "box-135.tar.gz"
CORES = float(os.environ.get("M135_CORES", "4"))   # physical cores per arm (8 vCPUs)
MEM = int(os.environ.get("M135_MEM", "8192"))       # MiB per arm
RATE = CORES * 0.0473 + MEM / 1024 * 0.008          # $/h per container

app = modal.App("mtg-rl-135")
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("build-essential", "libopenblas-dev", "curl", "ca-certificates", "tar")
    .run_commands(
        f"curl -fsSL https://go.dev/dl/{GO_VERSION}.linux-amd64.tar.gz -o /tmp/go.tgz "
        "&& tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz"
    )
    .env({"PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin"})
    .pip_install("torch", "numpy", extra_index_url="https://download.pytorch.org/whl/cpu")
)

# the two arms (135 report §2; --search-tau there is the trainer's --target-tau). Common recipe first.
COMMON = "--lr 1.0e-4 --vf 1.0 --plateau-window 3 --plateau 6 --seed 21350 --train-device cpu"
ARMS = {
    "P": "--playout 0",
    "TS": ("--playout 64 --stop-z 2 --stop-eq 0.005 --stop-step 8 --playout-max-p 0.90 --playout-frac 0.10 "
           "--playout-frac-hi 0.0 --tau 0.02 --target-tau 0.02 --search-w 1.0 --value-blend 0.5"),
}


def _run(cmd: str, cwd: str | Path | None = None, check: bool = True, env: dict | None = None) -> int:
    print(f">>> {cmd}", flush=True)
    e = os.environ.copy()
    e["PATH"] = f"/usr/local/go/bin:{e.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
    e.update(env or {})
    r = subprocess.run(["bash", "-c", cmd], cwd=str(cwd) if cwd else None, env=e)
    if check and r.returncode != 0:
        raise RuntimeError(f"Command failed (exit {r.returncode}): {cmd}")
    return r.returncode


def _check_pool(work: Path, every: int = 100) -> Path:
    """The pool with every `every`-th train deck relabelled "eval" (the in-training checks' decks, kept out of
    training); the real held-out split is not in the box."""
    pool_in = work / "draft-zero/data/gorge/pool.tsv"
    lines = pool_in.read_text().splitlines()
    out, k = [lines[0]], 0
    for ln in lines[1:]:
        f = ln.split("\t")
        if f[1] == "train":
            if k % every == 0:
                f[1] = "eval"
            k += 1
        out.append("\t".join(f))
    pool = pool_in.with_name("pool_check.tsv")
    pool.write_text("\n".join(out) + "\n")
    return pool


def _committer(stop: threading.Event, every: int = 300):
    while not stop.wait(every):
        try:
            vol.commit()
        except Exception as ex:  # keep training; the next commit retries
            print(f"volume commit failed: {ex}", flush=True)


@app.function(image=image, cpu=(CORES, CORES), memory=(MEM, MEM), timeout=int(3.0 * 3600), volumes={VOL_PATH: vol})
def train(arm: str, tag: str, hours: float, games: int, slots: int, extra: str = "") -> dict:
    t0 = time.time()
    vol.reload()
    work = Path("/tmp/mtg-rl")
    if work.exists():
        shutil.rmtree(work)
    _run(f"tar --warning=no-unknown-keyword -xzf '{VOL_PATH / BOX}' -C /tmp")
    print((work / "BUILD_INFO").read_text(), flush=True)
    g = work / "gorge-organic"
    lib = work / "organic/liborganic.so"
    _run(f"go build -tags openblas -buildmode=c-shared -o '{lib}' ./organic/cmd/liborganic", cwd=g)
    vcpu = int(2 * CORES)
    env = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "ORGANIC_LIB": str(lib),
           "GORGE_CARDS": str(g / ".cards"), "GOMAXPROCS": str(vcpu)}
    m = work / "organic/model"
    _run(f"ORGW='{m}/a6.orgw' go test -tags openblas ./organic -run 'TestGoNetParity' -count=1", cwd=g, env=env)
    pool = _check_pool(work)
    run = VOL_PATH / "135" / tag / arm
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    sys.path.insert(0, str(work / "organic/cloud"))
    from utillog import UtilLog
    util = UtilLog(run / "util.log", every=60)
    util.start()
    stop = threading.Event()
    th = threading.Thread(target=_committer, args=(stop,), daemon=True)
    th.start()
    cmd = (f"cd '{work}' && {sys.executable} organic/train_a4.py --run '{run}' --init '{m}/a6.pt' "
           f"--init-go '{m}/a6.orgw' --deck-pool '{pool}' {COMMON} {ARMS[arm]} --games {games} --slots {slots} "
           f"--go-threads {vcpu} --threads {vcpu} --eval-threads 2 "
           f"{'--playout-async --playout-workers 2' if arm == 'TS' else ''} --eval-every 10 --eval-pairs 200 "
           f"--hours {hours} --cpu-hours {hours * vcpu * 1.1:.1f} {extra} 2>&1 | tee '{run}/train.log'")
    rc = _run(cmd, env=env, check=False)
    stop.set()
    util.summary()
    vol.commit()
    h = (time.time() - t0) / 3600
    return {"arm": arm, "rc": rc, "container_h": round(h, 3), "cost_usd": round(h * RATE, 3),
            "files": sorted(p.name for p in run.iterdir())}


@app.local_entrypoint()
def main(task: str = "smoke", tarball: str = "organic/runs/135-targeted-search-train/box.tar.gz",
         hours: float = 3.0, games: int = 2000, slots: int = 256, tag: str = "main", arms: str = "P,TS"):
    if task == "upload":
        p = Path(tarball)
        print(f"Uploading {p} ({p.stat().st_size / 2**20:.1f} MiB) -> {VOL_NAME}:/{BOX}", flush=True)
        with vol.batch_upload(force=True) as b:
            b.put_file(str(p), f"/{BOX}")
        return
    if task == "smoke":
        args = [(a, "smoke", 0.4, 300, 128, "--updates 2") for a in arms.split(",")]
    elif task == "train":
        if hours + 0.4 > 3.0:
            raise SystemExit("hours too long for the container timeout (3.6 h)")
        args = [(a, tag, hours, games, slots, "") for a in arms.split(",")]
    else:
        raise SystemExit(f"unknown --task {task}")
    worst = len(args) * 3.0 * RATE
    print(f"{len(args)} containers x {CORES:g} cores / {MEM} MiB at ${RATE:.3f}/h; worst case ${worst:.2f}", flush=True)
    for r in train.starmap(args):
        print(json.dumps(r), flush=True)
