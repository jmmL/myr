"""Modal runner for mtg-rl (exp 085 search-data generation & exp 076 GPU training).

Uses Modal Starter's $30/mo free credits (per-second billing, 1 TiB free Volume, zero idle burn).
Held-out eval decks never leave the Mac (box.tar.gz contains train decks only).

Setup (one time):
  ~/.local/bin/modal setup
  ~/.local/bin/modal run organic/cloud/modal_app.py --task upload

Benchmarks (< $1 total of your $30/mo free credits):
  modal run organic/cloud/modal_app.py --task bench-l4        # L4 + 16 vCPUs: Test 1 (speedtest) + Test 2 (GPU train)
  modal run organic/cloud/modal_app.py --task bench-cpu64     # 32 phys cores (64 vCPUs): Test 1 Go/OpenBLAS only
  modal run organic/cloud/modal_app.py --task bench-both      # Run both benchmarks in parallel

Stage 2 (after reviewing benchmark speedups):
  modal run organic/cloud/modal_app.py --task searchgen-l4 --workers 4 --hours 2.0 --mode torch
  modal run organic/cloud/modal_app.py --task searchgen-cpu64 --workers 4 --hours 2.0
  modal run organic/cloud/modal_app.py --task ppo-l4 --hours 4.0 --lr 1.5e-4 --games 2000

Download results back to the Mac:
  modal volume get mtg-rl-085-vol /bench_l4 organic/runs/085-searchgen/modal/
  modal volume get mtg-rl-085-vol /shards   organic/runs/085-searchgen/modal/
"""
from __future__ import annotations

import glob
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
# Set MODAL_GPU=T4 or MODAL_GPU=none (CPU-only, works on the $1 cardless trial) before `modal run`
GPU_TYPE = os.environ.get("MODAL_GPU", "L4")
USE_GPU = GPU_TYPE.lower() not in ("", "none", "cpu")

app = modal.App("mtg-rl-085")
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("build-essential", "libopenblas-dev", "curl", "ca-certificates", "tar")
    .run_commands(
        f"curl -fsSL https://go.dev/dl/{GO_VERSION}.linux-amd64.tar.gz -o /tmp/go.tgz "
        "&& tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz"
    )
    .env({"PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin"})
    .pip_install("torch", "numpy")
)


def _run(cmd: str, cwd: str | Path | None = None, check: bool = True) -> int:
    print(f">>> {cmd}", flush=True)
    env = os.environ.copy()
    env["PATH"] = f"/usr/local/go/bin:{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
    r = subprocess.run(["bash", "-c", cmd], cwd=str(cwd) if cwd else None, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f"Command failed (exit {r.returncode}): {cmd}")
    return r.returncode


def _prepare_workspace() -> Path:
    """Unpack /vol/box.tar.gz to /tmp/mtg-rl, build OpenBLAS + torch Go .so libs, run parity test."""
    vol.reload()
    tb = VOL_PATH / "box.tar.gz"
    if not tb.exists():
        raise FileNotFoundError(
            "box.tar.gz missing from Modal Volume. Run: modal run organic/cloud/modal_app.py --task upload"
        )
    work = Path("/tmp/mtg-rl")
    if work.exists():
        shutil.rmtree(work)
    _run(f"tar --warning=no-unknown-keyword -xzf '{tb}' -C /tmp")
    print("=== BUILD_INFO ===", flush=True)
    print((work / "BUILD_INFO").read_text(), flush=True)
    print(f"vCPUs: {os.cpu_count()}", flush=True)
    _run("nvidia-smi --query-gpu=name,memory.total --format=csv || true", check=False)

    _run(
        f"go build -tags openblas -buildmode=c-shared -o '{work}/organic/liborganic.so' ./organic/cmd/liborganic",
        cwd=work / "gorge-organic",
    )
    _run(
        f"go build -buildmode=c-shared -o '{work}/organic/liborganic-torch.so' ./organic/cmd/liborganic",
        cwd=work / "gorge-organic",
    )
    env_sh = work / "env.sh"
    env_sh.write_text(
        f"export PATH=/usr/local/go/bin:$PATH\n"
        f"export OPENBLAS_NUM_THREADS=1\n"
        f"export OMP_NUM_THREADS=1\n"
        f"export ORGANIC_LIB={work}/organic/liborganic.so\n"
        f"export ORGANIC_LIB_TORCH={work}/organic/liborganic-torch.so\n"
        f"export GORGE_CARDS={work}/gorge-organic/.cards\n"
        f"export PY={sys.executable}\n"
        f"export A4_PT={work}/organic/model/a4.pt\n"
        f"export A4_GO={work}/organic/model/a4.orgw\n"
    )
    _run(f"chmod +x '{work}'/organic/cloud/*.sh")
    _run(
        f"ORGW='{work}/organic/model/a4.orgw' go test -tags openblas ./organic "
        "-run 'TestGoNetParity|TestRecordAct' -bench GoNet -benchtime 2000x -v",
        cwd=work / "gorge-organic",
    )
    return work


if USE_GPU:
    @app.function(image=image, gpu=GPU_TYPE, cpu=8.0, memory=32768, timeout=3600, volumes={VOL_PATH: vol})
    def bench_l4(speedtest_min: int = 10, cuda_only: bool = False) -> dict:
        """Test 1 (speedtest: cuda, and optionally go) + Test 2 (bench_gpu_train.sh) on GPU + 16 vCPUs."""
        work = _prepare_workspace()
        summary = {"host": f"modal-{GPU_TYPE.lower()}-16vcpu", "vcpus": os.cpu_count(), "test1": {}, "test2": []}

        if cuda_only:
            out_dir = work / f"organic/runs/085-searchgen/speed-modal-{GPU_TYPE.lower()}-torch"
            hours = speedtest_min / 60.0
            _run(
                f"cd '{work}' && . ./env.sh && "
                f"ORGANIC_LIB=$ORGANIC_LIB_TORCH $PY organic/searchgen.py --out '{out_dir}' "
                f"--device cuda --ckpt $A4_PT --envs 4 --games 64 --rows 64 --threads 2 "
                f"--playout 144 --playout-frac 0.25 --cap 16 --turns 2 --depth 40 --tau 0.02 --target-tau 0.05 "
                f"--shard-games 200 --hours {hours} --report-s 60 --seed 85"
            )
        else:
            _run(f"cd '{work}' && . ./env.sh && bash organic/cloud/speedtest.sh {speedtest_min}")
        _run(f"cd '{work}' && . ./env.sh && bash organic/cloud/bench_gpu_train.sh 1000")

        src = work / "organic/runs/085-searchgen"
        dst = VOL_PATH / f"bench_{GPU_TYPE.lower()}"
        dst.mkdir(parents=True, exist_ok=True)
        for d in sorted(src.glob("speed-*")):
            lp = d / "log.jsonl"
            if lp.exists():
                lines = [ln for ln in lp.read_text().splitlines() if ln.strip()]
                if lines:
                    summary["test1"][d.name] = json.loads(lines[-1])
            shutil.copytree(d, dst / d.name, dirs_exist_ok=True)
        for p in sorted(src.glob("train-bench-*.jsonl")):
            shutil.copy2(p, dst / p.name)
            for ln in p.read_text().splitlines():
                if ln.strip():
                    summary["test2"].append(json.loads(ln))
        (dst / "summary.json").write_text(json.dumps(summary, indent=2))
        vol.commit()
        print(f"=== MODAL {GPU_TYPE} SUMMARY ===", flush=True)
        print(json.dumps(summary, indent=2), flush=True)
        return summary


ubuntu24_image = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.11")
    .apt_install("build-essential", "libopenblas-dev", "curl", "ca-certificates", "tar")
    .run_commands(
        f"curl -fsSL https://go.dev/dl/{GO_VERSION}.linux-amd64.tar.gz -o /tmp/go.tgz "
        "&& tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz"
    )
    .env({"PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin"})
)


@app.function(image=ubuntu24_image, cpu=4.0, memory=8192, timeout=600, volumes={VOL_PATH: vol})
def build_ubuntu24_libs() -> dict:
    """Build Ubuntu 24.04 (Kaggle Noble) liborganic.so + liborganic-torch.so for offline Kaggle runs."""
    vol.reload()
    work = Path("/tmp/mtg-rl")
    if work.exists():
        shutil.rmtree(work)
    _run(f"tar --warning=no-unknown-keyword -xzf '{VOL_PATH / 'box.tar.gz'}' -C /tmp")
    dst = VOL_PATH / "ubuntu24_libs"
    dst.mkdir(parents=True, exist_ok=True)
    _run(
        f"go build -tags openblas -buildmode=c-shared -o '{dst}/liborganic.so' ./organic/cmd/liborganic",
        cwd=work / "gorge-organic",
    )
    _run(
        f"go build -buildmode=c-shared -o '{dst}/liborganic-torch.so' ./organic/cmd/liborganic",
        cwd=work / "gorge-organic",
    )
    # Bundle OpenBLAS + gfortran shared libs so Kaggle works 100% offline even without apt-get
    _run(
        f"ldd '{dst}/liborganic.so' | awk '/openblas|gfortran|quadmath/ && $3 ~ /^\\// {{print $3}}' "
        f"| xargs -r -I{{}} cp -L {{}} '{dst}/'"
    )
    _run(f"ls -lh '{dst}' && ldd '{dst}/liborganic.so'")
    vol.commit()
    return {"files": sorted(p.name for p in dst.iterdir())}


@app.function(image=image, cpu=32.0, memory=32768, timeout=1800, volumes={VOL_PATH: vol})
def bench_cpu64(speedtest_min: int = 10) -> dict:
    """Test 1 (Go/OpenBLAS only) on 32 physical cores (48-64 vCPUs), no GPU."""
    work = _prepare_workspace()
    summary = {"host": "modal-cpu64", "vcpus": os.cpu_count(), "test1": {}}
    out_dir = work / "organic/runs/085-searchgen/speed-modal-go"
    hours = speedtest_min / 60.0
    _run(
        f"cd '{work}' && . ./env.sh && "
        f"$PY organic/searchgen.py --out '{out_dir}' --go $A4_GO --ckpt $A4_PT "
        f"--envs 16 --games 2 --rows 16 --go-threads 1 "
        f"--playout 144 --playout-frac 0.25 --cap 16 --turns 2 --depth 40 --tau 0.02 --target-tau 0.05 "
        f"--shard-games 200 --hours {hours} --report-s 60 --seed 85"
    )

    src = work / "organic/runs/085-searchgen"
    dst = VOL_PATH / "bench_cpu64"
    dst.mkdir(parents=True, exist_ok=True)
    for d in sorted(src.glob("speed-*")):
        lp = d / "log.jsonl"
        if lp.exists():
            lines = [ln for ln in lp.read_text().splitlines() if ln.strip()]
            if lines:
                summary["test1"][d.name] = json.loads(lines[-1])
        shutil.copytree(d, dst / d.name, dirs_exist_ok=True)
    (dst / "summary.json").write_text(json.dumps(summary, indent=2))
    vol.commit()
    print("=== MODAL CPU64 SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)
    return summary


def _run_searchgen(mode: str, hours: float, seed: int, tag: str) -> dict:
    work = _prepare_workspace()
    local_out = Path(f"/tmp/searchgen_{tag}_{seed}")
    local_out.mkdir(parents=True, exist_ok=True)
    common = (
        f"--out '{local_out}' --playout 144 --playout-frac 0.25 --cap 16 --turns 2 --depth 40 "
        f"--tau 0.02 --target-tau 0.05 --shard-games 200 --hours {hours} --report-s 120 --seed {seed}"
    )
    if mode == "torch":
        cmd = (
            f"cd '{work}' && . ./env.sh && "
            f"ORGANIC_LIB=$ORGANIC_LIB_TORCH $PY organic/searchgen.py --device cuda --ckpt $A4_PT "
            f"--envs 4 --games 32 --rows 64 --threads 2 {common}"
        )
    else:
        cmd = (
            f"cd '{work}' && . ./env.sh && "
            f"$PY organic/searchgen.py --go $A4_GO --ckpt $A4_PT "
            f"--envs 16 --games 2 --rows 16 --go-threads 1 {common}"
        )
    _run(cmd)
    chk_out = subprocess.check_output(
        ["bash", "-lc", f"cd '{work}' && . ./env.sh && $PY organic/searchgen.py --check --out '{local_out}'"]
    ).decode().strip()
    dst = VOL_PATH / "shards" / tag / f"seed_{seed}"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(local_out, dst, dirs_exist_ok=True)
    vol.commit()
    return {"tag": tag, "seed": seed, "mode": mode, "check": json.loads(chk_out)}


if USE_GPU:
    @app.function(image=image, gpu=GPU_TYPE, cpu=8.0, memory=32768, timeout=10800, volumes={VOL_PATH: vol})
    def searchgen_l4(mode: str = "torch", hours: float = 2.5, seed: int = 8501, tag: str = "l4") -> dict:
        return _run_searchgen(mode, hours, seed, tag)


@app.function(image=image, cpu=32.0, memory=32768, timeout=43200, volumes={VOL_PATH: vol})
def searchgen_cpu64(hours: float = 2.0, seed: int = 8601, tag: str = "cpu64") -> dict:
    return _run_searchgen("go", hours, seed, tag)


if USE_GPU:
    @app.function(image=image, gpu=GPU_TYPE, cpu=4.0, memory=16384, timeout=43200, volumes={VOL_PATH: vol})
    def ppo_l4(
        hours: float = 4.0,
        lr: str = "1.5e-4",
        games: int = 2000,
        ent_floor: float = 0.0,
        explore_mull: float = 0.0,
        seed: int = 8701,
        run_name: str = "ppo_l4",
    ) -> dict:
        """Stage 2 GPU plain-PPO continuation on Modal GPU (held-out eval decks stay on Mac)."""
        work = _prepare_workspace()
        pool_in = work / "draft-zero/data/gorge/pool.tsv"
        pool_ppo = pool_in.with_name("pool_modal_ppo.tsv")
        lines = pool_in.read_text().splitlines()
        dummy = [ln.replace("\ttrain\t", "\teval\t", 1) for ln in lines[1:3]]
        pool_ppo.write_text("\n".join(lines + dummy) + "\n")

        local_run = Path(f"/tmp/{run_name}")
        local_run.mkdir(parents=True, exist_ok=True)
        cmd = (
            f"cd '{work}' && . ./env.sh && "
            f"$PY organic/train_a4.py --run '{local_run}' --init $A4_PT --init-go $A4_GO "
            f"--deck-pool '{pool_ppo}' --train-device cuda --games {games} --slots 256 "
            f"--go-threads 4 --threads 2 --lr {lr} --len-chunks 8 "
            f"--ent-floor {ent_floor} --explore-mull {explore_mull} "
            f"--eval-every 50 --eval-pairs 1 --plateau 999999 --seed {seed} "
            f"--hours {hours} --cpu-hours 48"
        )
        _run(cmd)
        dst = VOL_PATH / "ppo" / run_name
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copytree(local_run, dst, dirs_exist_ok=True)
        vol.commit()
        status = json.loads((local_run / "status.json").read_text()) if (local_run / "status.json").exists() else {}
        return {"run_name": run_name, "status": status}


@app.local_entrypoint()
def main(
    task: str = "bench-l4",
    tarball: str = "organic/runs/085-searchgen/box.tar.gz",
    speedtest_min: int = 10,
    cuda_only: bool = False,
    mode: str = "torch",
    workers: int = 1,
    hours: float = 2.0,
    seed: int = 8501,
    lr: str = "1.5e-4",
    games: int = 2000,
    ent_floor: float = 0.0,
    explore_mull: float = 0.0,
    run_name: str = "ppo_l4",
):
    if task == "upload":
        p = Path(tarball)
        if not p.exists():
            raise SystemExit(f"Missing {p} — run organic/cloud/pack.sh first")
        print(f"Uploading {p} ({p.stat().st_size / 2**20:.1f} MiB) -> Modal Volume '{VOL_NAME}' ...", flush=True)
        with vol.batch_upload(force=True) as batch:
            batch.put_file(str(p), "/box.tar.gz")
        print("Upload complete.")
        return

    if task == "build-ubuntu24":
        print(json.dumps(build_ubuntu24_libs.remote(), indent=2))
    elif task == "bench-l4":
        print(json.dumps(bench_l4.remote(speedtest_min, cuda_only), indent=2))
    elif task == "bench-cpu64":
        print(json.dumps(bench_cpu64.remote(speedtest_min), indent=2))
    elif task == "bench-both":
        f_l4 = bench_l4.spawn(speedtest_min)
        f_cpu = bench_cpu64.spawn(speedtest_min)
        print(json.dumps({"l4": f_l4.get(), "cpu64": f_cpu.get()}, indent=2))
    elif task == "searchgen-l4":
        args = [(mode, hours, seed + i, "l4") for i in range(workers)]
        print(json.dumps(list(searchgen_l4.starmap(args)), indent=2))
    elif task == "searchgen-cpu64":
        args = [(hours, seed + i, "cpu64") for i in range(workers)]
        print(json.dumps(list(searchgen_cpu64.starmap(args)), indent=2))
    elif task == "ppo-l4":
        print(json.dumps(ppo_l4.remote(hours, lr, games, ent_floor, explore_mull, seed, run_name), indent=2))
    else:
        raise SystemExit(
            f"Unknown --task '{task}'. Choices: upload, bench-l4, bench-cpu64, bench-both, "
            "searchgen-l4, searchgen-cpu64, ppo-l4"
        )
