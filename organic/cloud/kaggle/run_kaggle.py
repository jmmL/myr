"""Kaggle background runner for mtg-rl (exp 085 / 076) — 100% OFFLINE capable (zero internet needed).

Expects private Kaggle dataset attached under /kaggle/input/*/ containing:
  - box.tgz.dat (opaque tarball of mtg-rl code, a4 weights, train decks only)
  - liborganic.so, liborganic-torch.so, and OpenBLAS/gfortran shared libs (Ubuntu 24.04 prebuilt)

Modes (configured via organic/cloud/kaggle/push.sh kernel <mode> [slug] [hours] [seed]):
  - "bench"           : Test 2 (bench_gpu_train.sh 1000) + Test 1 (speedtest.sh 5) (~15 min).
  - "stage2_ppo_2x"   : Run 2 independent train_a4.py arms in parallel on Kaggle's T4 x2.
  - "stage2_searchgen": Run searchgen.py on both T4 GPUs in parallel + verify shards with --check.
  - "exp098"          : exp 098, arms J and JC from the packed model (a5) on the two T4s, with real progress checks
                        (100 pairs vs the init every 5 updates on ~1% of train decks carved out of training) and a
                        plateau stop.
  - "command"         : run RUN_CMD (e.g. "bash organic/run_173.sh G") from the box root, copy RUN_OUT to
                        /kaggle/working/out/ every RUN_COPY_MIN minutes and at the end (generic queue job on Kaggle).

All outputs are written to /kaggle/working/ so `kaggle kernels output` downloads them back to the Mac.
Held-out eval decks are never included in the dataset.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

MODE = "bench"              # "bench" | "stage2_ppo_2x" | "stage2_searchgen" | "exp098"
SPEEDTEST_MIN = 5           # minutes per mode in "bench"
RUN_HOURS = 7.0             # wall-hour cap for stage2 modes (keep <= 11.0 under Kaggle's 12 h limit)
BASE_SEED = 8601            # offset per worker/kernel so parallel kernels never collide
PAIR_START = 0              # exp086 / eval_search: this kernel's pair range [PAIR_START, PAIR_END)
PAIR_END = 0

# Reusable cheap-search CPU evaluation config for MODE == "eval_search" (exp 137; patched by push.sh env vars)
EVAL_MODEL0 = ""            # model basename under organic/model/ (default: packed INIT_NAME)
EVAL_MODEL1 = ""            # opponent basename under organic/model/ (default: a5 if present else INIT_NAME)
EVAL_TOTAL_PAIRS = 200      # full pair list size (seed=BASE_SEED); this kernel plays [PAIR_START, PAIR_END)
EVAL_CHUNK = 10             # pairs per saved JSONL chunk (small to prevent lost work on timeout)
EVAL_PLAYOUT = 144          # cap per candidate move
EVAL_STOP_Z = 2.0           # exp 126 stop rule: leader clear by z paired SEs (0 = full search)
EVAL_STOP_EQ = 0.005        # exp 126 stop rule: rivals confidently within +-eq win chance
EVAL_STOP_STEP = 8          # worlds per early-stop round
EVAL_TURNS = 2              # imagined-game turn horizon
EVAL_DEPTH = 40             # imagined-game decision cap
EVAL_TAG = "eval"           # output tag prefix
EVAL_WORKERS = 2            # parallel playout_eval processes on this 4-vCPU box
EVAL_USE_REAL_SPLIT = True  # True: evaluate on real held-out eval split when packed (since 2026-12-14); False: train-check slice
EVAL_EXTRA = ""             # exp 158: extra playout_eval.py flags appended last (e.g. "--prior-floor 0.02"; later flags win)

# Generic command mode for MODE == "command" (kaggle-command-mode, 2026-12-14; patched by push.sh env vars). Runs one
# shell command from the unpacked box root, e.g. a queue job's own "bash organic/run_173.sh G", on a free CPU session.
RUN_CMD = ""                # shell command, run from the box root (empty: refuse)
RUN_OUT = ""                # path under the box root copied to /kaggle/working/out/<same path> (periodically + at end)
RUN_ENV = ""                # space-separated KEY=VALUE pairs exported for the command (e.g. "HOURS=7.5 CPU_HOURS=28")
RUN_COPY_MIN = 20           # minutes between periodic copies of RUN_OUT (a 12 h Kaggle timeout still leaves checkpoints)

# Dual-T4 parallel PPO arms for MODE == "stage2_ppo_2x"
PPO_ARMS = [
    {"name": "ppo_gpu0_L",  "gpu": "0", "lr": "1.5e-4", "games": "2000", "ent_floor": "0.0", "explore_mull": "0.0"},
    {"name": "ppo_gpu1_LX", "gpu": "1", "lr": "1.5e-4", "games": "2000", "ent_floor": "0.2", "explore_mull": "0.1"},
]

# exp 098: start from the packed model (a5); halved lr, doubled value weight; JC also longer credit (lam 0.98)
ARMS_098 = [
    {"name": "J",  "gpu": "0", "lr": "7.5e-5", "vf": "1.0", "lam": "0.95"},
    {"name": "JC", "gpu": "1", "lr": "7.5e-5", "vf": "1.0", "lam": "0.98"},
]

WORK = Path("/tmp/mtg-rl")
OUT = Path("/kaggle/working")
OUT.mkdir(parents=True, exist_ok=True)
T0 = time.time()  # kernel start (command mode stops its command before RUN_HOURS from here)


def run(cmd: str, env: dict | None = None, check: bool = True) -> int:
    print(f"\n>>> {cmd}", flush=True)
    r = subprocess.run(["bash", "-c", cmd], env=env)
    if check and r.returncode != 0:
        raise SystemExit(r.returncode)
    return r.returncode


class UtilLog(threading.Thread):
    """Resource-use gate (AGENTS.md): sample what we are given every `every` s (whole-box CPU busy share from
    /proc/stat, each GPU's utilisation and memory from nvidia-smi) into util.log, and summarise at the end."""

    def __init__(self, path: Path, every: float = 60.0):
        super().__init__(daemon=True, name="util")
        self.path, self.every, self.rows, self.stop = path, every, [], threading.Event()

    @staticmethod
    def _cpu():
        f = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        return sum(f), f[3] + (f[4] if len(f) > 4 else 0)  # total, idle + iowait

    def run(self):
        t0, i0 = self._cpu()
        while not self.stop.wait(self.every):
            t1, i1 = self._cpu()
            cpu = 100.0 * (1 - (i1 - i0) / max(t1 - t0, 1))
            t0, i0 = t1, i1
            gpus = []
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
                gpus = [[float(v) for v in ln.split(",")] for ln in out.stdout.strip().splitlines() if ln.strip()]
            except Exception:
                pass
            row = {"t": round(time.time()), "cpu_busy_pct": round(cpu, 1), "gpu_util_pct": [g[0] for g in gpus],
                   "gpu_mem_mib": [g[1] for g in gpus]}
            self.rows.append(row)
            with open(self.path, "a") as fh:
                fh.write(json.dumps(row) + "\n")

    def summary(self):
        self.stop.set()
        if not self.rows:
            return {}
        n = len(self.rows)
        ng = max(len(r["gpu_util_pct"]) for r in self.rows)
        out = {"samples": n, "cpu_busy_pct_mean": round(sum(r["cpu_busy_pct"] for r in self.rows) / n, 1),
               "gpu_util_pct_mean": [round(sum(r["gpu_util_pct"][g] for r in self.rows if len(r["gpu_util_pct"]) > g)
                                           / n, 1) for g in range(ng)]}
        (self.path.parent / "util_summary.json").write_text(json.dumps(out, indent=1))
        print("=== UTILISATION ===", json.dumps(out), flush=True)
        return out


def find_dataset_dir() -> tuple[Path, Path]:
    for pat in ("/kaggle/input/**/box.tgz.dat", "/kaggle/input/**/box.tar.gz"):
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            tb = Path(hits[0])
            return tb.parent, tb
    raise SystemExit("box.tgz.dat / box.tar.gz not found under /kaggle/input/ — attach mtg-rl-box-085!")


def setup():
    print(f"=== Hardware (MODE={MODE}, HOURS={RUN_HOURS}, BASE_SEED={BASE_SEED}) ===", flush=True)
    print("vCPUs:", os.cpu_count(), flush=True)
    run("nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv", check=False)
    run("free -h && df -h /tmp /kaggle/working", check=False)

    ds_dir, tb = find_dataset_dir()
    print(f"Unpacking {tb} ({tb.stat().st_size / 2**20:.1f} MiB) -> /tmp", flush=True)
    if WORK.exists():
        shutil.rmtree(WORK)
    run(f"tar --warning=no-unknown-keyword -xzf '{tb}' -C /tmp")
    print("=== BUILD_INFO ===", flush=True)
    print((WORK / "BUILD_INFO").read_text(), flush=True)

    # Use prebuilt Ubuntu 24.04 .so libs from the dataset if present (100% offline, ~5 s setup!)
    prebuilt = ds_dir / "liborganic.so"
    prebuilt_torch = ds_dir / "liborganic-torch.so"
    if prebuilt.exists() and prebuilt_torch.exists():
        print("Using prebuilt Ubuntu 24.04 .so libraries (offline mode, zero apt/go needed)", flush=True)
        lib_dir = WORK / "organic" / "prebuilt"
        lib_dir.mkdir(parents=True, exist_ok=True)
        for p in ds_dir.glob("*.so*"):
            shutil.copy2(p, lib_dir / p.name)
        info = dict(ln.split("=", 1) for ln in (WORK / "BUILD_INFO").read_text().splitlines() if "=" in ln)
        name = info.get("model", "a4")
        env_sh = WORK / "env.sh"
        env_sh.write_text(
            f"export LD_LIBRARY_PATH={lib_dir}:${{LD_LIBRARY_PATH:-}}\n"
            f"export OPENBLAS_NUM_THREADS=1\n"
            f"export OMP_NUM_THREADS=1\n"
            f"export ORGANIC_LIB={lib_dir}/liborganic.so\n"
            f"export ORGANIC_LIB_TORCH={lib_dir}/liborganic-torch.so\n"
            f"export GORGE_CARDS={WORK}/gorge-organic/.cards\n"
            f"export PY={sys.executable}\n"
            f"export INIT_NAME={name}\n"
            f"export INIT_PT={WORK}/organic/model/{name}.pt\n"
            f"export INIT_GO={WORK}/organic/model/{name}.orgw\n"
            + (f"export A4_PT={WORK}/organic/model/a4.pt\nexport A4_GO={WORK}/organic/model/a4.orgw\n"
               if (WORK / "organic/model/a4.pt").exists() else "")
        )
        run(f"chmod +x '{WORK}'/organic/cloud/*.sh")
        # Quick smoke verify that Python loads both libs and torch sees CUDA
        run(
            f"cd '{WORK}' && . ./env.sh && $PY -c "
            "\"import ctypes, os, torch; "
            "ctypes.CDLL(os.environ['ORGANIC_LIB']); "
            "ctypes.CDLL(os.environ['ORGANIC_LIB_TORCH']); "
            "print('OK torch', torch.__version__, 'cuda', torch.cuda.is_available(), 'gpus', torch.cuda.device_count())\""
        )
    else:
        run(f"cd '{WORK}' && bash organic/cloud/setup.sh")


def run_bench():
    summary = {"mode": "bench", "vcpus": os.cpu_count(), "test2": [], "test1": {}}
    run(f"cd '{WORK}' && . ./env.sh && bash organic/cloud/bench_gpu_train.sh 1000")
    src = WORK / "organic/runs/085-searchgen"
    for p in sorted(src.glob("train-bench-*.jsonl")):
        shutil.copy2(p, OUT / p.name)
        for ln in p.read_text().splitlines():
            if ln.strip():
                summary["test2"].append(json.loads(ln))

    run(f"cd '{WORK}' && . ./env.sh && bash organic/cloud/speedtest.sh {SPEEDTEST_MIN}")
    for d in sorted(src.glob("speed-*")):
        lp = d / "log.jsonl"
        if lp.exists():
            lines = [ln for ln in lp.read_text().splitlines() if ln.strip()]
            if lines:
                summary["test1"][d.name] = json.loads(lines[-1])
    run(f"cd '{src}' && tar -czf '{OUT}/test1_logs.tar.gz' speed-*/log.jsonl speed-*/config.json", check=False)

    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== BENCH SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


def make_dummy_eval_pool() -> Path:
    """Build a training-only pool with 2 dummy eval rows (strictly stripping any real held-out eval decks)."""
    pool_in = WORK / "draft-zero/data/gorge/pool.tsv"
    pool_ppo = pool_in.with_name("pool_kaggle_ppo.tsv")
    lines = pool_in.read_text().splitlines()
    train_only = [ln for ln in lines[1:] if len(ln.split("\t")) > 1 and ln.split("\t")[1] == "train"]
    dummy = [ln.replace("\ttrain\t", "\teval\t", 1) for ln in train_only[:2]]
    pool_ppo.write_text("\n".join([lines[0]] + train_only + dummy) + "\n")
    return pool_ppo


def make_check_pool(every: int = 100) -> Path:
    """Exp 098: every `every`-th train deck becomes a progress-check deck (split "eval" in this pool, so the trainer
    neither trains on it nor deals it in self-play). Any real held-out eval rows in pool.tsv are strictly dropped."""
    pool_in = WORK / "draft-zero/data/gorge/pool.tsv"
    lines = pool_in.read_text().splitlines()
    out, k = [lines[0]], 0
    for ln in lines[1:]:
        f = ln.split("\t")
        if len(f) < 2 or f[1] != "train":
            continue  # never leak real held-out eval decks into training or train-slice diagnostics
        if k % every == 0:
            f[1] = "eval"
        k += 1
        out.append("\t".join(f))
    pool = pool_in.with_name("pool_kaggle_check.tsv")
    pool.write_text("\n".join(out) + "\n")
    print(f"check pool: {sum(1 for l in out[1:] if l.split(chr(9))[1] == 'eval')} check decks, "
          f"{sum(1 for l in out[1:] if l.split(chr(9))[1] == 'train')} train decks (real held-out eval stripped)", flush=True)
    return pool


def run_exp098():
    pool = make_check_pool()
    procs = []
    for idx, arm in enumerate(ARMS_098):
        run_dir = OUT / arm["name"]
        run_dir.mkdir(parents=True, exist_ok=True)
        seed = BASE_SEED + idx
        # progress checks: 100 pairs vs the init every 5 updates on one background CPU thread; plateau stop when the
        # mean of the last 4 checks has not beaten its best by 0.01 for 8 checks (~40 updates, ~2.5 h)
        cmd = (
            f"cd '{WORK}' && . ./env.sh && "
            f"CUDA_VISIBLE_DEVICES={arm['gpu']} GOMAXPROCS=2 "
            f"$PY organic/train_a4.py --run '{run_dir}' --init $INIT_PT --init-go $INIT_GO "
            f"--deck-pool '{pool}' --train-device cuda --games 2000 --slots 256 "
            f"--go-threads 2 --threads 2 --lr {arm['lr']} --vf {arm['vf']} --lam {arm['lam']} --len-chunks 8 "
            f"--eval-every 5 --eval-pairs 100 --eval-threads 1 --eval-device cuda --eval-seed 9877 "
            f"--plateau 8 --plateau-window 4 --plateau-delta 0.01 --seed {seed} "
            f"--hours {RUN_HOURS} --cpu-hours 20 > '{run_dir}/stdout.log' 2>&1"
        )
        print(f"Starting arm {arm['name']} (seed={seed}) on GPU {arm['gpu']}: {cmd}", flush=True)
        procs.append((arm["name"], run_dir, subprocess.Popen(["bash", "-c", cmd])))
    rc = 0
    for name, run_dir, p in procs:
        code = p.wait()
        print(f"Finished {name}: exit={code}", flush=True)
        for f in ("status.json",):
            if (run_dir / f).exists():
                print(f"  {name} {f}: {(run_dir / f).read_text()}", flush=True)
        # keep the download small: final + every 25th checkpoint
        for ck in sorted((run_dir / "ckpt").glob("u*.pt")):
            if int(ck.stem[1:]) % 25:
                ck.unlink()
        rc = rc or code
    if rc != 0:
        raise SystemExit(rc)


def run_exp086():
    """Exp 086 (a5 revision) on a free CPU-only kernel: a5 + crowned play-out search vs a5 raw on pairs
    [PAIR_START, PAIR_END) of the seed-2086 deal list (train-deck check slice), seven second opinions per searched
    move. One pair per chunk (2 games x 2 Go threads fill 4 vCPUs) so every finished pair is saved."""
    pool = make_check_pool()  # check decks are labelled "eval" here; belief reads only the "train" rows
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    check = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if r[1] == "eval"]
    run_dir = WORK / "run-check"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": check}))
    m = WORK / "organic/model"
    ops = json.dumps([
        {"salt": 1}, {"playout": 65, "salt": 2}, {"playout": 65, "turns": 4, "depth": 80, "salt": 3},
        {"turns": 4, "depth": 80, "salt": 4}, {"judge": str(m / "a4.orgw"), "salt": 5},
        {"player": str(m / "a4.orgw"), "judge": str(m / "a5.orgw"), "salt": 6}, {"player": str(m / "a4.orgw"), "salt": 7},
    ])
    out = OUT / "086a5"
    out.mkdir(parents=True, exist_ok=True)
    for k in range(PAIR_START, PAIR_END):
        cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/playout_eval.py --run '{run_dir}' "
               f"--ckpt '{m}/a5.pt' --go '{m}/a5.orgw' --playout 144 --rows 128 --tau 0.02 --cap 16 --depth 40 "
               f"--turns 2 --vs raw --go-threads 2 --threads 1 --pairs 30 --start-pair {k} --end-pair {k + 1} "
               f"--chunk 1 --seed 2086 --hours {RUN_HOURS} --belief 28366 --belief-pool '{pool}' --out '{out}' "
               f"--tag S_{k:03d} --shadow '{ops}'")
        run(cmd, check=False)
        print(f"pair {k} done; files: {sorted(p.name for p in out.iterdir())}", flush=True)


def run_build_libs():
    """Build Ubuntu/Kaggle liborganic.so + liborganic-torch.so inside a free CPU-only kernel (ENABLE_INTERNET=true)."""
    import shutil
    dst = OUT / "ubuntu24_libs_a5"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    # Install Go 1.27.4 + libopenblas-dev if missing
    run("which gcc >/dev/null && (dpkg -s libopenblas-dev >/dev/null 2>&1 || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libopenblas-dev))")
    run("if [ ! -x /usr/local/go/bin/go ]; then curl -fsSL https://go.dev/dl/go1.27.4.linux-amd64.tar.gz -o /tmp/go.tgz && tar -C /usr/local -xzf /tmp/go.tgz && rm /tmp/go.tgz; fi")
    g = WORK / "gorge-organic"
    run(f"cd '{g}' && PATH=/usr/local/go/bin:$PATH go build -tags openblas -buildmode=c-shared -o '{dst}/liborganic.so' ./organic/cmd/liborganic")
    run(f"cd '{g}' && PATH=/usr/local/go/bin:$PATH go build -buildmode=c-shared -o '{dst}/liborganic-torch.so' ./organic/cmd/liborganic")
    run(f"ldd '{dst}/liborganic.so' | awk '/openblas|gfortran|quadmath/ && $3 ~ /^\\// {{print $3}}' | xargs -r -I{{}} cp -L {{}} '{dst}/'")
    if (WORK / "BUILD_INFO").exists():
        (dst / "BUILD_INFO").write_text((WORK / "BUILD_INFO").read_text())
    print("Built libs:", sorted(p.name for p in dst.iterdir()), flush=True)


def run_exp117a():
    """Exp 117 Stage A on a free CPU-only kernel: bottom_gen.py on hands [PAIR_START, PAIR_END) of seed 21170."""
    out = OUT / "117a"
    out.mkdir(parents=True, exist_ok=True)
    count = max(0, PAIR_END - PAIR_START)
    cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/bottom_gen.py "
           f"--out '{out}' --net '{WORK}/organic/model/a5.orgw' --hands 40000 "
           f"--start {PAIR_START} --count {count} --seed 21170 --chunk 2500 --slots 256 "
           f"--hours {RUN_HOURS} --cpu-hours 40")
    run(cmd)


def run_exp117b():
    """Exp 117 Stage B on a free CPU-only kernel: open_gen.py on openings [PAIR_START, PAIR_END) of seed 21174
    with BottomNet (packed in organic/model/bottom_p12.json). Kernel 0 also runs Stage A's 5,000-pair check-slice eval."""
    out = OUT / "117b"
    out.mkdir(parents=True, exist_ok=True)
    if PAIR_START == 0:
        pool = make_check_pool()
        run(f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/bottom_eval.py "
            f"--bottom '{WORK}/organic/model/bottom_p12.json' --net '{WORK}/organic/model/a5.orgw' "
            f"--pool '{pool}' --split eval --pairs 5000 --seed 21173 --games 256 --out '{out}' --tag bottom-p12-check", check=False)
    count = max(0, PAIR_END - PAIR_START)
    cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/open_gen.py "
           f"--out '{out}' --net '{WORK}/organic/model/a5.orgw' "
           f"--bottom-net '{WORK}/organic/model/bottom_p12.json' --openings 200000 "
           f"--start {PAIR_START} --count {count} --seed 21174 --chunk 10000 --slots 256 "
           f"--hours {RUN_HOURS} --cpu-hours 40")
    run(cmd)


def run_exp117c():
    """Exp 117 Stages B (held-out raw screens) & C (150 selected 144-play-out search pairs + 5 control + 10 ordinary)
    on a free CPU-only kernel using the private eval-only dataset mtg-rl-box-117eval."""
    out = OUT / "117c"
    out.mkdir(parents=True, exist_ok=True)
    m = WORK / "organic/model"
    base = f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/open_eval.py --net '{m}/a5.orgw' --out '{out}'"
    ctrl = 0
    if PAIR_START == 0:
        ctrl = 5
        # Stage B raw screens on held-out eval split: last-3 passes (300p), 5000p vs a5, 5000p of 090 vs a5, and raw on same 150 selected
        for p in ("10", "11", "12"):
            run(f"{base} --open '{m}/open_p{p}.json' --bottom-net '{m}/bottom_p12.json' --mode raw --pairs 300 --seed 21176 --games 256 --tag p{p}-300")
        run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode raw --pairs 5000 --seed 21177 --games 256 --tag p12-5000")
        run(f"{base} --open '{m}/open090_p12.json' --mode raw --pairs 5000 --seed 21177 --games 256 --tag open090-5000")
        run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode select --pairs 150 --classify-pairs 25000 --classify-seed 21178 --classify-decisions 8 --control-pairs 5 --playout 0 --games 256 --seed 21178 --tag p12-raw-sel150")
        # Stage C 10-pair ordinary unfiltered search check (seed 21179)
        run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode ordinary --pairs 10 --seed 21179 --playout 144 --rows 128 --games 2 --chunk 2 --go-threads 2 --tag p12-po144-ord10")
    # Stage C selected 144-play-out search slice [PAIR_START, PAIR_END)
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode select --pairs 150 "
        f"--select-start {PAIR_START} --select-end {PAIR_END} --classify-pairs 25000 --classify-seed 21178 "
        f"--classify-decisions 8 --control-pairs {ctrl} --playout 144 --rows 128 --games 2 --chunk 5 "
        f"--go-threads 2 --seed 21178 --tag p12-po144-{PAIR_START:03d}_{PAIR_END:03d}")


def run_exp117c_raw():
    """Fast (~15 min) backup kernel for Stage B held-out raw screens + raw replay of the 150 selected pairs."""
    out = OUT / "117c_raw"
    out.mkdir(parents=True, exist_ok=True)
    m = WORK / "organic/model"
    base = f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/open_eval.py --net '{m}/a5.orgw' --out '{out}'"
    for p in ("10", "11", "12"):
        run(f"{base} --open '{m}/open_p{p}.json' --bottom-net '{m}/bottom_p12.json' --mode raw --pairs 300 --seed 21176 --games 256 --tag p{p}-300")
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode raw --pairs 5000 --seed 21177 --games 256 --tag p12-5000")
    run(f"{base} --open '{m}/open090_p12.json' --mode raw --pairs 5000 --seed 21177 --games 256 --tag open090-5000")
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode select --pairs 150 --classify-pairs 25000 --classify-seed 21178 --classify-decisions 8 --control-pairs 5 --playout 0 --games 256 --seed 21178 --tag p12-raw-sel150")


def run_exp117c_p0a():
    """Split backup for p0: selected pairs 0..14 + 5 control pairs (~3.5 h)."""
    out = OUT / "117c_p0a"
    out.mkdir(parents=True, exist_ok=True)
    m = WORK / "organic/model"
    base = f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/open_eval.py --net '{m}/a5.orgw' --out '{out}'"
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode select --pairs 150 "
        f"--select-start 0 --select-end 15 --classify-pairs 25000 --classify-seed 21178 "
        f"--classify-decisions 8 --control-pairs 5 --playout 144 --rows 128 --games 2 --chunk 5 "
        f"--go-threads 2 --seed 21178 --tag p12-po144-000_015")


def run_exp117c_p0b():
    """Split backup for p0: selected pairs 15..29 + 10 ordinary search pairs (~4.5 h)."""
    out = OUT / "117c_p0b"
    out.mkdir(parents=True, exist_ok=True)
    m = WORK / "organic/model"
    base = f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/open_eval.py --net '{m}/a5.orgw' --out '{out}'"
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode select --pairs 150 "
        f"--select-start 15 --select-end 30 --classify-pairs 25000 --classify-seed 21178 "
        f"--classify-decisions 8 --control-pairs 0 --playout 144 --rows 128 --games 2 --chunk 5 "
        f"--go-threads 2 --seed 21178 --tag p12-po144-015_030")
    run(f"{base} --open '{m}/open_p12.json' --bottom-net '{m}/bottom_p12.json' --mode ordinary --pairs 10 "
        f"--seed 21179 --playout 144 --rows 128 --games 2 --chunk 2 --go-threads 2 --tag p12-po144-ord10")


def run_exp063_093():
    """Exps 063 & 093 on a free CPU-only kernel (train-check slice, 30 pairs, seed 20930):
    second-opinion screen of softening a5's prior weight tau inside search:
      N (noise floor, tau=0.02), T15 (063 T=1.5 -> tau=0.013333), T20/093 (T=2.0 -> tau=0.01), T30 (tau=0.006667)."""
    pool = make_check_pool()
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    check = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if r[1] == "eval"]
    run_dir = WORK / "run-check"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": check}))
    m = WORK / "organic/model"
    ops = json.dumps([
        {"salt": 1},
        {"tau": 0.01333333, "salt": 2},
        {"tau": 0.01, "salt": 3},
        {"tau": 0.00666667, "salt": 4},
    ])
    out = OUT / "063_093"
    out.mkdir(parents=True, exist_ok=True)
    for k in range(PAIR_START, PAIR_END):
        cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/playout_eval.py --run '{run_dir}' "
               f"--ckpt '{m}/a5.pt' --go '{m}/a5.orgw' --playout 144 --rows 128 --tau 0.02 --cap 16 --depth 40 "
               f"--turns 2 --vs raw --go-threads 2 --threads 1 --pairs 30 --start-pair {k} --end-pair {k + 1} "
               f"--chunk 1 --seed 20930 --hours {RUN_HOURS} --belief 28366 --belief-pool '{pool}' --out '{out}' "
               f"--tag S_{k:03d} --shadow '{ops}'")
        run(cmd, check=False)
        print(f"pair {k} done; files: {sorted(p.name for p in out.iterdir())}", flush=True)


def run_exp103():
    """Exp 103 on a free CPU-only kernel (train-check slice, 30 pairs, seed 21030):
    nested follow-up search at <80% confidence (Nested=1) and favourite-only control (Nested=2) vs noise N (Salt=1)."""
    pool = make_check_pool()
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    check = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if r[1] == "eval"]
    run_dir = WORK / "run-check"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": check}))
    m = WORK / "organic/model"
    ops = json.dumps([
        {"salt": 1},
        {"nested": 1, "salt": 0},
        {"nested": 2, "salt": 0},
    ])
    out = OUT / "103"
    out.mkdir(parents=True, exist_ok=True)
    for k in range(PAIR_START, PAIR_END):
        cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/playout_eval.py --run '{run_dir}' "
               f"--ckpt '{m}/a5.pt' --go '{m}/a5.orgw' --playout 64 --rows 64 --tau 0.02 --cap 16 --depth 40 "
               f"--turns 2 --vs raw --go-threads 2 --threads 1 --pairs 30 --start-pair {k} --end-pair {k + 1} "
               f"--chunk 1 --seed 21030 --hours {RUN_HOURS} --belief 28366 --belief-pool '{pool}' --out '{out}' "
               f"--tag S_{k:03d} --shadow '{ops}'")
        run(cmd, check=False)
        print(f"pair {k} done; files: {sorted(p.name for p in out.iterdir())}", flush=True)


def run_exp107():
    """Exp 107 on a free CPU-only kernel (train-check slice, 30 pairs, seed 21070):
    opponent-only swaps in play-outs: N (a5 repeat), opp=a4, opp=077 hunter, opp=50/25/25 mixture [a5,a5,a4,077]."""
    pool = make_check_pool()
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    check = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if r[1] == "eval"]
    run_dir = WORK / "run-check"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": check}))
    m = WORK / "organic/model"
    ops = json.dumps([
        {"salt": 1},
        {"opp_mix": [str(m / "a4.orgw")], "salt": 0},
        {"opp_mix": [str(m / "hunter.orgw")], "salt": 0},
        {"opp_mix": ["", "", str(m / "a4.orgw"), str(m / "hunter.orgw")], "salt": 0},
    ])
    out = OUT / "107"
    out.mkdir(parents=True, exist_ok=True)
    for k in range(PAIR_START, PAIR_END):
        cmd = (f"cd '{WORK}' && . ./env.sh && GOMAXPROCS=4 $PY organic/playout_eval.py --run '{run_dir}' "
               f"--ckpt '{m}/a5.pt' --go '{m}/a5.orgw' --playout 64 --rows 64 --tau 0.02 --cap 16 --depth 40 "
               f"--turns 2 --vs raw --go-threads 2 --threads 1 --pairs 30 --start-pair {k} --end-pair {k + 1} "
               f"--chunk 1 --seed 21070 --hours {RUN_HOURS} --belief 28366 --belief-pool '{pool}' --out '{out}' "
               f"--tag S_{k:03d} --shadow '{ops}'")
        run(cmd, check=False)
        print(f"pair {k} done; files: {sorted(p.name for p in out.iterdir())}", flush=True)


def run_stage2_ppo_2x():
    pool_ppo = make_dummy_eval_pool()
    ngpu = int(subprocess.check_output(
        ["bash", "-c", f"cd '{WORK}' && . ./env.sh && $PY -c 'import torch; print(torch.cuda.device_count())'"]
    ).decode().strip())
    arms = PPO_ARMS[:max(1, ngpu)]
    procs = []
    print(f"Launching {len(arms)} parallel PPO arm(s) across {ngpu} GPU(s) for {RUN_HOURS} h", flush=True)
    for idx, arm in enumerate(arms):
        run_dir = OUT / arm["name"]
        run_dir.mkdir(parents=True, exist_ok=True)
        seed = BASE_SEED + idx
        cmd = (
            f"cd '{WORK}' && . ./env.sh && "
            f"CUDA_VISIBLE_DEVICES={arm['gpu']} GOMAXPROCS=2 "
            f"$PY organic/train_a4.py --run '{run_dir}' --init $INIT_PT --init-go $INIT_GO "
            f"--deck-pool '{pool_ppo}' --train-device cuda --games {arm['games']} --slots 256 "
            f"--go-threads 2 --threads 2 --lr {arm['lr']} --len-chunks 8 "
            f"--ent-floor {arm['ent_floor']} --explore-mull {arm['explore_mull']} "
            f"--eval-every 50 --eval-pairs 1 --plateau 999999 --seed {seed} "
            f"--hours {RUN_HOURS} --cpu-hours 48 > '{run_dir}/stdout.log' 2>&1"
        )
        print(f"Starting {arm['name']} (seed={seed}) on GPU {arm['gpu']}", flush=True)
        procs.append((arm["name"], run_dir, subprocess.Popen(["bash", "-c", cmd])))
    rc = 0
    for name, run_dir, p in procs:
        code = p.wait()
        print(f"Finished {name}: exit={code}", flush=True)
        log_f = run_dir / "log.jsonl"
        if log_f.exists():
            lines = [ln for ln in log_f.read_text().splitlines() if ln.strip()]
            if lines:
                print(f"  last log ({name}): {lines[-1]}", flush=True)
        rc = rc or code
    if rc != 0:
        raise SystemExit(rc)


def run_stage2_searchgen():
    ngpu = int(subprocess.check_output(
        ["bash", "-c", f"cd '{WORK}' && . ./env.sh && $PY -c 'import torch; print(torch.cuda.device_count())'"]
    ).decode().strip())
    n = max(1, ngpu)
    procs = []
    print(f"Launching {n} parallel searchgen worker(s) across {ngpu} GPU(s) for {RUN_HOURS} h", flush=True)
    for g in range(n):
        out_dir = OUT / f"searchgen_gpu{g}"
        out_dir.mkdir(parents=True, exist_ok=True)
        seed = BASE_SEED + g
        cmd = (
            f"cd '{WORK}' && . ./env.sh && "
            f"CUDA_VISIBLE_DEVICES={g} ORGANIC_LIB=$ORGANIC_LIB_TORCH "
            f"$PY organic/searchgen.py --out '{out_dir}' --device cuda --ckpt $INIT_PT "
            f"--envs 2 --games 64 --rows 64 --threads 1 "
            f"--playout 144 --playout-frac 0.25 --cap 16 --turns 2 --depth 40 "
            f"--tau 0.02 --target-tau 0.05 --shard-games 200 --hours {RUN_HOURS} "
            f"--report-s 120 --seed {seed} > '{out_dir}/stdout.log' 2>&1"
        )
        procs.append((g, out_dir, subprocess.Popen(["bash", "-c", cmd])))
    rc = 0
    for g, out_dir, p in procs:
        code = p.wait()
        print(f"Finished searchgen gpu{g}: exit={code}", flush=True)
        chk = run(f"cd '{WORK}' && . ./env.sh && $PY organic/searchgen.py --check --out '{out_dir}'", check=False)
        rc = rc or code or chk
    if rc != 0:
        raise SystemExit(rc)


def run_eval_search():
    """Exp 137: reusable cheap-search CPU evaluation mode (126 stop rule: z=2, eq=0.005, rounds of 8).

    Splits [PAIR_START, PAIR_END) across EVAL_WORKERS parallel playout_eval.py processes to saturate
    all 4 vCPUs of a free Kaggle CPU-only kernel ($0, 0 GPU quota), saving small chunks continuously.
    """
    m_dir = WORK / "organic" / "model"
    info = dict(ln.split("=", 1) for ln in (WORK / "BUILD_INFO").read_text().splitlines() if "=" in ln)
    default_m = info.get("model", "a5")
    m0 = EVAL_MODEL0 or default_m
    m1 = EVAL_MODEL1 or ("a5" if (m_dir / "a5.pt").exists() else default_m)
    for name in (m0, m1):
        for ext in (".pt", ".orgw"):
            p = m_dir / f"{name}{ext}"
            if not p.exists():
                raise SystemExit(f"eval_search: missing model file {p}")

    if EVAL_STOP_Z > 0:
        lib_so = WORK / "organic" / "prebuilt" / "liborganic.so"
        if lib_so.exists() and b"playout_stop_eq" not in lib_so.read_bytes():
            raise SystemExit(
                f"eval_search: {lib_so} lacks exp 126 stop rule (playout_stop_eq); "
                "rebuild libs from gorge-organic >= 6a5370a2b9 or set EVAL_STOP_Z=0"
            )

    if EVAL_USE_REAL_SPLIT:
        pool = WORK / "draft-zero/data/gorge/pool.tsv"
        split_label = "held-out eval"
    else:
        pool = make_check_pool()
        split_label = "train-check slice"
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    train_ids = {r[0] for r in rows if len(r) > 1 and r[1] == "train"}
    eval_ids = [r[0] for r in rows if len(r) > 1 and r[1] == "eval"]
    assert not (train_ids & set(eval_ids)), "eval_search: overlap between train and eval deck IDs!"
    eval_decks = [str(pool.parent / "decks" / f"{did}.json") for did in eval_ids]
    eval_decks = [d for d in eval_decks if Path(d).exists()]
    if len(eval_decks) < 2:
        raise SystemExit(
            f"eval_search: fewer than 2 {split_label} decks found in {pool} "
            f"(pack with INCLUDE_EVAL=1 for held-out eval, or set EVAL_USE_REAL_SPLIT=False)"
        )
    print(f"eval_search: split={split_label}, {len(eval_decks)} eval decks, {len(train_ids)} train belief decks", flush=True)

    run_dir = WORK / "run-eval-search"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": eval_decks}))

    p_start = PAIR_START
    p_end = PAIR_END if PAIR_END > PAIR_START else EVAL_TOTAL_PAIRS
    total_pairs = max(EVAL_TOTAL_PAIRS, p_end)
    n_workers = max(1, min(EVAL_WORKERS, p_end - p_start))
    gomax = max(1, (os.cpu_count() or 4) // n_workers)

    out_dir = OUT / "eval_search"
    out_dir.mkdir(parents=True, exist_ok=True)
    procs = []
    span = p_end - p_start
    print(
        f"eval_search: {m0} vs {m1}, pairs [{p_start}, {p_end}) of {total_pairs} (seed={BASE_SEED}), "
        f"{n_workers} workers x GOMAXPROCS={gomax}, stop_z={EVAL_STOP_Z} eq={EVAL_STOP_EQ} step={EVAL_STOP_STEP}",
        flush=True,
    )
    for w in range(n_workers):
        ws = p_start + (span * w) // n_workers
        we = p_start + (span * (w + 1)) // n_workers
        if we <= ws:
            continue
        tag = f"{EVAL_TAG}_p{ws:04d}_{we:04d}"
        cmd = (
            f"cd '{WORK}' && . ./env.sh && GOMAXPROCS={gomax} "
            f"$PY organic/playout_eval.py --run '{run_dir}' "
            f"--ckpt '{m_dir}/{m0}.pt' --go '{m_dir}/{m0}.orgw' "
            f"--opp-ckpt '{m_dir}/{m1}.pt' --opp-go '{m_dir}/{m1}.orgw' "
            f"--playout {EVAL_PLAYOUT} --vs playout --opp-playout {EVAL_PLAYOUT} "
            f"--stop-z {EVAL_STOP_Z} --stop-eq {EVAL_STOP_EQ} --stop-step {EVAL_STOP_STEP} "
            f"--opp-stop-z {EVAL_STOP_Z} --opp-stop-eq {EVAL_STOP_EQ} "
            f"--rows 128 --tau 0.02 --turns {EVAL_TURNS} --depth {EVAL_DEPTH} "
            f"--opp-turns {EVAL_TURNS} --opp-depth {EVAL_DEPTH} --cap 16 "
            f"--go-threads 1 --threads 1 --belief 28366 --belief-pool '{pool}' "
            f"--pairs {total_pairs} --start-pair {ws} --end-pair {we} --chunk {EVAL_CHUNK} "
            f"--seed {BASE_SEED} --hours {RUN_HOURS} --out '{out_dir}' --tag '{tag}' "
            f"{EVAL_EXTRA} > '{out_dir}/{tag}.log' 2>&1"
        )
        print(f"Starting worker {w} [{ws}, {we}): {tag}", flush=True)
        procs.append((tag, subprocess.Popen(["bash", "-c", cmd])))

    rc = 0
    for tag, p in procs:
        code = p.wait()
        print(f"Finished {tag}: exit={code}", flush=True)
        rc = rc or code

    # Pool shard JSONL files into one summary.json for easy consumption by queue.py
    sw = sp = lo = 0
    wall_s = cpu_s = 0.0
    for jf in sorted(out_dir.glob(f"{EVAL_TAG}_*_s{BASE_SEED}.jsonl")):
        for ln in jf.read_text().splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            sl = r.get("sweep_split_loss")
            if sl:
                sw += int(sl[0])
                sp += int(sl[1])
                lo += int(sl[2])
            wall_s += float(r.get("wall_s", 0.0))
            cpu_s += float(r.get("cpu_s", 0.0))
    n = sw + sp + lo
    summary = {
        "mode": "eval_search",
        "model0": m0,
        "model1": m1,
        "seed": BASE_SEED,
        "pair_start": p_start,
        "pair_end": p_end,
        "pairs": n,
        "sweep_split_loss": [sw, sp, lo],
        "score": (sw + 0.5 * sp) / n if n else None,
        "cpu_s": round(cpu_s, 1),
        "sum_worker_wall_s": round(wall_s, 1),
        "rc": rc,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("=== EVAL_SEARCH SUMMARY ===", json.dumps(summary), flush=True)
    if rc != 0:
        raise SystemExit(rc)


def _copy_run_out(rel: str) -> None:
    """Copy WORK/rel to OUT/out/rel, keeping its path. Files the command is writing or deleting meanwhile are skipped
    (the next copy, or the final one after the command exits, picks them up)."""
    src, dst = WORK / rel, OUT / "out" / rel
    if not src.exists():
        return
    try:
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    except (shutil.Error, OSError) as e:
        print(f"command: copy of {rel} incomplete ({str(e)[:300]})", flush=True)


def _command_env_exports(spec: str) -> str:
    """RUN_ENV ("K=V K2=V2") as shell export statements; refuses anything that is not KEY=VALUE."""
    import re
    import shlex
    out = []
    for kv in shlex.split(spec or ""):
        k, sep, v = kv.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            raise SystemExit(f"command: RUN_ENV entry {kv!r} is not KEY=VALUE")
        out.append(f"export {k}={shlex.quote(v)}")
    return " && ".join(out)


def _box_cores() -> int:
    """The CPUs this session may use: the box's organic/cores.py (cgroup-aware), else os.cpu_count()."""
    try:
        sys.path.insert(0, str(WORK / "organic"))
        import cores  # noqa: E402
        return int(cores.machine_cores())
    except Exception:  # noqa: BLE001
        return os.cpu_count() or 4
    finally:
        if sys.path and sys.path[0] == str(WORK / "organic"):
            sys.path.pop(0)


def _run_env_keys(spec: str) -> dict[str, str]:
    import shlex
    return {k: v for k, _, v in (kv.partition("=") for kv in shlex.split(spec or ""))}


def _proc_cpu_ticks(pid: int) -> int | None:
    try:
        f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])   # utime + stime (fields 14, 15)
    except (OSError, IndexError, ValueError):
        return None


def _descendants(root: int) -> list[int]:
    kids: dict[int, list[int]] = {}
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            kids.setdefault(ppid, []).append(int(d.name))
    out, todo = [], [root]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


def _box_cpu() -> tuple[int, int] | None:
    try:
        v = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
        return sum(v), v[3] + (v[4] if len(v) > 4 else 0)   # total, idle + iowait
    except (OSError, ValueError, IndexError):
        return None


def _profile_ride_along(root_pid: int, keys: dict[str, str]) -> None:
    """Exp 256 (RUN_ENV PROFILE=1): PROFILE_AT seconds after the command starts (default 900), record its busiest
    process for PROFILE_SECS (default 60) with py-spy (--native, 50 Hz: each sample pauses the target briefly, so ride
    along only on jobs that are not timing-sensitive) into
    /kaggle/working/profile/: pyspy_raw.txt (collapsed stacks, organic/profile_256.py reads them), meta.json (target,
    box CPU busy share over the window, per-thread CPU, ptrace and perf settings, py-spy's exit). py-spy comes from
    the box's organic/cloud/wheels/ if packed there, else PyPI (needs ENABLE_INTERNET=true on the push). perf is
    recorded only as availability (perf_event_paranoid); Go-side profiles come from exp 254's ORGANIC_PPROF."""
    import shlex
    d = OUT / "profile"
    d.mkdir(parents=True, exist_ok=True)
    meta: dict = {"at_s": float(keys.get("PROFILE_AT", 900)), "secs": float(keys.get("PROFILE_SECS", 60))}

    def rd(path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None
    meta["ptrace_scope"] = rd("/proc/sys/kernel/yama/ptrace_scope")
    meta["perf_event_paranoid"] = rd("/proc/sys/kernel/perf_event_paranoid")
    meta["cap_eff"] = next((ln.split()[1] for ln in (rd("/proc/self/status") or "").splitlines()
                            if ln.startswith("CapEff")), None)
    meta["perf_bin"] = shutil.which("perf")
    time.sleep(meta["at_s"])
    try:
        wheels = WORK / "organic" / "cloud" / "wheels"
        cmds = ([f"{shlex.quote(sys.executable)} -m pip install -q --no-index --find-links {shlex.quote(str(wheels))} py-spy"]
                if wheels.is_dir() else []) + [f"{shlex.quote(sys.executable)} -m pip install -q py-spy"]
        spy = shutil.which("py-spy")
        for c in cmds:
            if spy:
                break
            r = subprocess.run(["bash", "-c", c], capture_output=True, text=True, timeout=180)
            meta.setdefault("install", []).append({"cmd": c, "rc": r.returncode, "err": r.stderr[-400:]})
            spy = shutil.which("py-spy") or (str(Path(sys.executable).parent / "py-spy")
                                             if (Path(sys.executable).parent / "py-spy").exists() else None)
        meta["py_spy"] = spy
        # the busiest descendant over 5 s
        before = {p: _proc_cpu_ticks(p) for p in _descendants(root_pid)}
        time.sleep(5)
        busy = sorted(((_proc_cpu_ticks(p) or 0) - (t or 0), p) for p, t in before.items() if t is not None)
        if not busy:
            raise RuntimeError("no live descendant of the command")
        pid = busy[-1][1]
        meta["target"] = {"pid": pid, "cmdline": (rd(f"/proc/{pid}/cmdline") or "").replace("\x00", " ")[:500],
                          "threads": len(list(Path(f"/proc/{pid}/task").glob("*")))}
        thr0 = {t.name: _proc_cpu_ticks_task(pid, t.name) for t in Path(f"/proc/{pid}/task").iterdir()}
        box0, w0 = _box_cpu(), time.time()
        if spy:
            r = subprocess.run([spy, "record", "--pid", str(pid), "--native", "--rate", "50",
                                "--duration", str(int(meta["secs"])), "--format", "raw", "--threads",
                                "-o", str(d / "pyspy_raw.txt")], capture_output=True, text=True,
                               timeout=meta["secs"] + 120)
            meta["py_spy_rc"], meta["py_spy_err"] = r.returncode, (r.stderr or "")[-1500:]
        else:
            time.sleep(meta["secs"])
        box1, w1 = _box_cpu(), time.time()
        if box0 and box1 and box1[0] > box0[0]:
            meta["box_busy_frac"] = round(1 - (box1[1] - box0[1]) / (box1[0] - box0[0]), 4)
        hz = os.sysconf("SC_CLK_TCK")
        thr = []
        for t in Path(f"/proc/{pid}/task").iterdir():
            a, b = thr0.get(t.name), _proc_cpu_ticks_task(pid, t.name)
            if a is not None and b is not None:
                thr.append(round((b - a) / hz / max(w1 - w0, 1e-3), 3))
        thr.sort(reverse=True)
        meta["thread_cores"] = thr[:32]
        meta["target_cores"] = round(sum(thr), 2)
        meta["box_cores"] = _box_cores()
    except Exception as e:  # noqa: BLE001 - a failed profile must never touch the command
        meta["error"] = f"{type(e).__name__}: {e}"
    (d / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"profile: {json.dumps({k: meta.get(k) for k in ('target_cores', 'box_busy_frac', 'py_spy_rc', 'error')})}",
          flush=True)


def _proc_cpu_ticks_task(pid: int, tid: str) -> int | None:
    try:
        f = Path(f"/proc/{pid}/task/{tid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])
    except (OSError, IndexError, ValueError):
        return None


def run_command(t0: float | None = None) -> int:
    """MODE == "command": run RUN_CMD from the box root with env.sh's libraries (ORGANIC_LIB = the box's Linux
    liborganic.so, which the run scripts' ${ORGANIC_LIB:-...dylib} defaults then keep), CORES = this session's CPUs
    unless RUN_ENV sets it, and RUN_ENV exported. A draft-zero/.venv/bin/python wrapper points at this kernel's
    Python, since the run scripts hard-code that path. Output goes to /kaggle/working/command.log; RUN_OUT is copied
    to /kaggle/working/out/RUN_OUT every RUN_COPY_MIN minutes and at the end. The command is stopped (SIGTERM, then
    SIGKILL) 10 min before RUN_HOURS from kernel start, so the final copy happens before Kaggle's own limit.
    Returns (and the kernel exits with) the command's exit code; 124 if it was stopped at the deadline."""
    import shlex
    import signal
    t0 = time.time() if t0 is None else t0
    if not RUN_CMD.strip():
        raise SystemExit("command: RUN_CMD is empty (set RUN_CMD for push.sh kernel command)")
    rel = RUN_OUT.strip().strip("/")
    if rel and (rel.startswith("..") or "/../" in f"/{rel}/"):
        raise SystemExit(f"command: RUN_OUT must be a path under the box root, got {RUN_OUT!r}")

    py = WORK / "draft-zero" / ".venv" / "bin" / "python"
    if not py.exists():
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        py.chmod(0o755)
        print(f"command: {py} -> {sys.executable}", flush=True)

    env = os.environ.copy()
    env.setdefault("CORES", str(_box_cores()))
    # exp 200: a sharded command job reads its own range of the job's total_pairs (push.sh patches these per shard)
    env.setdefault("PAIR_START", str(PAIR_START))
    env.setdefault("PAIR_END", str(PAIR_END))
    parts = [f"cd {shlex.quote(str(WORK))}"]
    if (WORK / "env.sh").exists():
        parts.append(". ./env.sh")
    exports = _command_env_exports(RUN_ENV)
    if exports:
        parts.append(exports)
    parts.append(RUN_CMD)
    script = " && ".join(parts)

    deadline = t0 + max(0.1, min(float(RUN_HOURS), 11.9)) * 3600.0 - 600.0
    log_path = OUT / "command.log"
    print(f"command: {RUN_CMD!r} (RUN_ENV={RUN_ENV!r}, CORES={env['CORES']}, RUN_OUT={rel!r}, "
          f"stop at +{(deadline - t0) / 3600:.2f} h)", flush=True)
    status = {"mode": "command", "cmd": RUN_CMD, "run_env": RUN_ENV, "run_out": rel, "cores": env["CORES"],
              "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with log_path.open("ab") as lf:
        proc = subprocess.Popen(["bash", "-c", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)

        def pump():
            for line in iter(proc.stdout.readline, b""):
                lf.write(line)
                lf.flush()
                sys.stdout.write(line.decode("utf-8", "replace"))
                sys.stdout.flush()

        reader = threading.Thread(target=pump, daemon=True, name="command-log")
        reader.start()
        if _run_env_keys(RUN_ENV).get("PROFILE") == "1":   # exp 256
            threading.Thread(target=_profile_ride_along, args=(proc.pid, _run_env_keys(RUN_ENV)), daemon=True,
                             name="profile").start()
        killed = False
        next_copy = time.time() + RUN_COPY_MIN * 60.0
        while proc.poll() is None:
            time.sleep(min(5.0, max(0.05, RUN_COPY_MIN * 60.0 / 4)))
            now = time.time()
            if rel and now >= next_copy:
                _copy_run_out(rel)
                next_copy = now + RUN_COPY_MIN * 60.0
            if not killed and now >= deadline:
                print(f"command: deadline reached after {(now - t0) / 3600:.2f} h; stopping it", flush=True)
                killed = True
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                except ProcessLookupError:
                    pass
        reader.join(timeout=30)
    rc = 124 if killed else proc.returncode
    if rel:
        _copy_run_out(rel)
    status.update(rc=rc, stopped_at_deadline=killed, wall_s=round(time.time() - t0, 1),
                  finished_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    (OUT / "command_status.json").write_text(json.dumps(status, indent=1) + "\n")
    print("=== COMMAND STATUS ===", json.dumps(status), flush=True)
    return rc


def main():
    util = UtilLog(OUT / "util.log")
    util.start()
    try:
        _main()
    finally:
        util.summary()


def _main():
    setup()
    if MODE == "bench":
        run_bench()
    elif MODE == "stage2_ppo_2x":
        run_stage2_ppo_2x()
    elif MODE == "stage2_searchgen":
        run_stage2_searchgen()
    elif MODE == "exp098":
        run_exp098()
    elif MODE == "exp086":
        run_exp086()
    elif MODE == "build_libs":
        run_build_libs()
    elif MODE == "exp117a":
        run_exp117a()
    elif MODE == "exp117b":
        run_exp117b()
    elif MODE == "exp117c":
        run_exp117c()
    elif MODE == "exp117c_raw":
        run_exp117c_raw()
    elif MODE == "exp117c_p0a":
        run_exp117c_p0a()
    elif MODE == "exp117c_p0b":
        run_exp117c_p0b()
    elif MODE == "exp063_093":
        run_exp063_093()
    elif MODE == "exp103":
        run_exp103()
    elif MODE == "exp107":
        run_exp107()
    elif MODE == "eval_search":
        run_eval_search()
    elif MODE == "command":
        rc = run_command(T0)
        if rc != 0:
            raise SystemExit(rc)
    else:
        raise SystemExit(f"Unknown MODE: {MODE}")


if __name__ == "__main__":
    main()
