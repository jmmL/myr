"""Modal jobs on the a5 box (exp 098 libraries, exp 086a5 second opinions). Separate from modal_app.py so the 085 a4
box (/vol/box.tar.gz) stays untouched; this file uses /vol/box-a5.tar.gz (organic/cloud/pack.sh with NAME=a5
EXTRA="a4=..."). Train decks only: the real held-out eval split never leaves the Mac. Games here are dealt from a
"check" slice (every 100th train deck, as the Kaggle 098 progress checks), and the play-outs' hidden-card belief is
the other 99% of the train decks, so no world can deal the opponent's actual list.

  modal run organic/cloud/modal_a5.py --task upload
  modal run organic/cloud/modal_a5.py --task build-libs           # Ubuntu 24.04 .so for the Kaggle 098 kernel
  modal run organic/cloud/modal_a5.py --task shadow --pairs 1 --workers 1 --tag smoke
  modal run organic/cloud/modal_a5.py --task shadow --pairs 30 --workers 6 --tag S
  modal volume get mtg-rl-085-vol /086a5 organic/runs/086-second-opinion/a5/

Cost guard: every container has a hard timeout; CPU containers are billed per physical core
(cpu=4.0 is 8 vCPUs).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import modal

GO_VERSION = "go1.27.4"
VOL_NAME = "mtg-rl-085-vol"
VOL_PATH = Path("/vol")
BOX = "box-a5.tar.gz"
CORES = float(os.environ.get("A5_CORES", "4"))           # physical cores per shadow container
TIMEOUT = int(os.environ.get("A5_TIMEOUT", "3600"))      # hard cap per shadow container (seconds)
MEM = int(os.environ.get("A5_MEM", "8192"))               # MiB per shadow container (billed on the request)

app = modal.App("mtg-rl-a5")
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

ubuntu24_image = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.11")
    .apt_install("build-essential", "libopenblas-dev", "curl", "ca-certificates", "tar")
    .run_commands(
        f"curl -fsSL https://go.dev/dl/{GO_VERSION}.linux-amd64.tar.gz -o /tmp/go.tgz "
        "&& tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz"
    )
    .env({"PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin"})
)


def _run(cmd: str, cwd: str | Path | None = None, check: bool = True, env: dict | None = None) -> int:
    print(f">>> {cmd}", flush=True)
    e = os.environ.copy()
    e["PATH"] = f"/usr/local/go/bin:{e.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
    e.update(env or {})
    r = subprocess.run(["bash", "-c", cmd], cwd=str(cwd) if cwd else None, env=e)
    if check and r.returncode != 0:
        raise RuntimeError(f"Command failed (exit {r.returncode}): {cmd}")
    return r.returncode


def _unpack() -> Path:
    vol.reload()
    tb = VOL_PATH / BOX
    if not tb.exists():
        raise FileNotFoundError(f"{BOX} missing from the volume: modal run organic/cloud/modal_a5.py --task upload")
    work = Path("/tmp/mtg-rl")
    if work.exists():
        shutil.rmtree(work)
    _run(f"tar --warning=no-unknown-keyword -xzf '{tb}' -C /tmp")
    print((work / "BUILD_INFO").read_text(), flush=True)
    return work


@app.function(image=ubuntu24_image, cpu=4.0, memory=8192, timeout=900, volumes={VOL_PATH: vol})
def build_libs() -> dict:
    """Ubuntu 24.04 (Kaggle) liborganic.so + liborganic-torch.so from the a5 box's engine commit."""
    work = _unpack()
    dst = VOL_PATH / "ubuntu24_libs_a5"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    g = work / "gorge-organic"
    _run(f"go build -tags openblas -buildmode=c-shared -o '{dst}/liborganic.so' ./organic/cmd/liborganic", cwd=g)
    _run(f"go build -buildmode=c-shared -o '{dst}/liborganic-torch.so' ./organic/cmd/liborganic", cwd=g)
    _run(f"ldd '{dst}/liborganic.so' | awk '/openblas|gfortran|quadmath/ && $3 ~ /^\\// {{print $3}}' "
         f"| xargs -r -I{{}} cp -L {{}} '{dst}/'")
    (dst / "BUILD_INFO").write_text((work / "BUILD_INFO").read_text())
    vol.commit()
    return {"files": sorted(p.name for p in dst.iterdir())}


def _check_pool(work: Path, every: int = 100) -> tuple[Path, list[str]]:
    """The pool with every `every`-th train deck relabelled "check"; returns it and the check decks' paths."""
    pool_in = work / "draft-zero/data/gorge/pool.tsv"
    lines = pool_in.read_text().splitlines()
    out, check, k = [lines[0]], [], 0
    for ln in lines[1:]:
        f = ln.split("\t")
        if f[1] == "train":
            if k % every == 0:
                f[1] = "check"
                check.append(str(pool_in.parent / "decks" / f"{f[0]}.json"))
            k += 1
        out.append("\t".join(f))
    pool = pool_in.with_name("pool_check.tsv")
    pool.write_text("\n".join(out) + "\n")
    return pool, check


@app.function(image=image, cpu=CORES, memory=MEM, timeout=TIMEOUT, volumes={VOL_PATH: vol})
def shadow(start: int, end: int, pairs: int, seed: int, tag: str, opinions: str, hours: float,
           go_threads: int = 0, playout: int = 144) -> dict:
    """Exp 086 on a5: a5 + the crowned play-out search vs a5 raw on pairs [start, end) of one deal list; at each
    searched move every opinion re-searches the same position (Config.Shadow). Writes /vol/086a5/<tag>/."""
    work = _unpack()
    g = work / "gorge-organic"
    lib = work / "organic/liborganic.so"
    _run(f"go build -tags openblas -buildmode=c-shared -o '{lib}' ./organic/cmd/liborganic", cwd=g)
    env = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "ORGANIC_LIB": str(lib),
           "GORGE_CARDS": str(g / ".cards"), "GOMAXPROCS": str(int(2 * CORES))}
    m = work / "organic/model"
    # parity: the Go export of a5 answers like PyTorch on its saved positions (x86 OpenBLAS)
    _run(f"ORGW='{m}/a5.orgw' go test -tags openblas ./organic -run 'TestGoNetParity' -count=1", cwd=g, env=env)
    pool, check = _check_pool(work)
    run = work / "run-check"
    run.mkdir(exist_ok=True)
    (run / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": check}))
    ops = opinions.replace("@A4", str(m / "a4.orgw")).replace("@A5", str(m / "a5.orgw"))
    dst = VOL_PATH / "086a5" / tag
    dst.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(work / "organic/cloud"))
    try:
        from utillog import UtilLog  # resource-use gate (gVisor: check the CPU numbers look real)
        util = UtilLog(dst / f"util_{start:03d}.log", every=60)
        util.start()
    except ImportError:  # boxes packed before utillog.py existed
        util = None
    # one pair per chunk, committed to the volume after each, so a timeout keeps every finished pair (two 086
    # smokes lost everything at the 30-min cap); threads: 2 games per pair share the container's 2 x CORES vCPUs
    if go_threads <= 0:
        go_threads = max(1, int(2 * CORES) // 2)
    for k in range(start, end):
        cmd = (f"cd '{work}' && {sys.executable} organic/playout_eval.py --run '{run}' --ckpt '{m}/a5.pt' "
               f"--go '{m}/a5.orgw' --playout {playout} --rows 128 --tau 0.02 --cap 16 --depth 40 --turns 2 "
               f"--vs raw --go-threads {go_threads} --threads 1 --pairs {pairs} --start-pair {k} --end-pair {k + 1} "
               f"--chunk 1 --seed {seed} --hours {hours} --belief 28366 --belief-pool '{pool}' --out '{dst}' "
               f"--tag {tag}_{k:03d} --shadow '{ops}'")
        _run(cmd, env=env, check=False)
        vol.commit()
    if util is not None:
        util.summary()
    vol.commit()
    return {"start": start, "end": end, "files": sorted(p.name for p in dst.iterdir())}


# 086 on a5 (main: a5 at 144 play-outs, 2 turns, depth 40). Salts give each opinion its own worlds.
OPINIONS = json.dumps([
    {"salt": 1},                                          # N:   same settings, other worlds (noise floor at 144)
    {"playout": 65, "salt": 2},                           # S:   65 play-outs, 2 turns (noise floor at 65)
    {"playout": 65, "turns": 4, "depth": 80, "salt": 3},  # T4e: 4 turns at equal time (65; 079's timing)
    {"turns": 4, "depth": 80, "salt": 4},                 # T4:  4 turns at 144 (horizon alone, ~2x the time)
    {"judge": "@A4", "salt": 5},                          # J4:  a5 plays, a4 judges
    {"player": "@A4", "judge": "@A5", "salt": 6},         # P4:  a4 plays (and ranks), a5 judges
    {"player": "@A4", "salt": 7},                         # B4:  a4 plays and judges (the old crowned search)
])


# the same opinions scaled for a 16-play-out speed check (65 -> 8)
OPINIONS_SMALL = OPINIONS.replace('"playout": 65', '"playout": 8')


@app.local_entrypoint()
def main(task: str = "shadow", tarball: str = "organic/runs/098-judge-credit/box-a5.tar.gz", pairs: int = 30,
         workers: int = 6, seed: int = 2086, tag: str = "S", hours: float = 0.9, go_threads: int = 0,
         playout: int = 144, small: bool = False):
    if task == "upload":
        p = Path(tarball)
        print(f"Uploading {p} ({p.stat().st_size / 2**20:.1f} MiB) -> {VOL_NAME}:/{BOX}", flush=True)
        with vol.batch_upload(force=True) as b:
            b.put_file(str(p), f"/{BOX}")
        return
    if task == "build-libs":
        print(json.dumps(build_libs.remote(), indent=2))
        return
    if task == "shadow":
        step = -(-pairs // workers)
        ops = OPINIONS_SMALL if small else OPINIONS
        args = [(s, min(s + step, pairs), pairs, seed, tag, ops, hours, go_threads, playout)
                for s in range(0, pairs, step)]
        print(f"{len(args)} containers x {CORES:g} cores, timeout {TIMEOUT} s: {[a[:2] for a in args]}", flush=True)
        for r in shadow.starmap(args):
            print(json.dumps(r), flush=True)
        return
    raise SystemExit(f"unknown --task {task}")
