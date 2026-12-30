"""Queue-launched Modal CPU jobs (exp 196 Modal adapter; 2026-12-16, for 185 wave-1 shards and
extra 192 match pairs). Reuses modal_135.py's pattern: cpu request = limit (Modal bills CPU used,
and a container may burst above a bare request), memory request = limit, the cost cap lives in the function timeout.

Builds are pinned: each job unpacks the same box the Kaggle shards used and loads the same prebuilt Ubuntu 24.04
liborganic.so (17x libs, gorge-organic 63e3911a15) in an ubuntu:24.04 image, so Modal rows pool with Kaggle rows.
The job checks the library's sha256 against EXPECT_LIB_SHA before it plays.

The boxes and libs travel with the launch (image add_local_*); the volume (mtg-rl-085-vol) holds outputs only:
/192/<tag>/ and /185/w1/<tag>/, each with a DONE.json at the end (the queue's done_file).

Sizes come from the environment when the queue runs `modal run` (read at import, so they fix the container):
  M_CORES (Modal CPU cores = schedulable CPUs in the container), M_MEM_MIB, M_TIMEOUT_S.
Most a job can cost: M_TIMEOUT_S/3600 x (M_CORES x $0.0473 + M_MEM_MIB/1024 x $0.008).

Lessons (16 Dec, 192 extension and 185 k3/k4; much of the spend saved nothing):
  - Size memory from a smoke at the real chunk size. A match process's memory grows with pairs per chunk (20 games x 129
    play-out rows at 10 pairs, without gorge fix f93d3f49c3): 2-pair smoke chunks used ~0.56 GiB per process, the
    10-pair chunks ~2.7 GiB. Five of them in a 10 GiB limit sat at the cap and made no progress for 2.8 h at 80% CPU.
    Give 1.5x the measured peak, and prefer 1-2 pair chunks on Modal so a stop loses little.
  - Functions are preemptible: 185 k3 was preempted twice and k4 once in ~2.5 h, and after the second the input was
    not restarted. Keep runs short (< ~1 h per call) and resumable, or pay 3x for nonpreemptible=True.
  - Watch the first chunk: a job whose first chunk has not landed by 2x its expected time is broken; stop it.

  modal run --detach organic/cloud/modal_cpu.py::match --tag ext1 --start 1000 --end 1250
  modal run --detach organic/cloud/modal_cpu.py::searchgen185 --k 2 --max-games 1630
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

VOL_NAME = "mtg-rl-085-vol"
VOL = Path("/vol")
WORK = Path("/tmp/mtg-rl")
CORES = float(os.environ.get("M_CORES", "8"))
MEM = int(os.environ.get("M_MEM_MIB", "32768"))
TIMEOUT = int(os.environ.get("M_TIMEOUT_S", str(3 * 3600)))
RATE = CORES * 0.0473 + MEM / 1024 * 0.008  # $/h for this container
VCPU = int(CORES)  # Modal cpu=N gives N schedulable CPUs (smoke 16 Dec: cores.py machine=8 at cpu=8)
EXPECT_LIB_SHA = "593c6e6363ae8ee5472cb7bc8ba8db9679b73b682833f3dd942ae26dafd4065b"  # 17x libs, gorge-organic 63e3911a15 (as the Kaggle shards)

app = modal.App("mtg-rl-cpu")
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)
image = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.11")
    .apt_install("ca-certificates", "tar", "gzip", "procps")
    .pip_install("torch==2.6.0", "numpy<2.3", extra_index_url="https://download.pytorch.org/whl/cpu")
    # the exact boxes and Linux libs the Kaggle shards use, sent with the launch (content-addressed, so a second
    # launch re-sends nothing); paths are from the repo root, where the queue runs `modal run`
    .add_local_file("organic/runs/kcmd/17x-box/box.tar.gz", "/boxes/box-17x.tar.gz")
    .add_local_file("organic/runs/kcmd/192-box/box.tar.gz", "/boxes/box-192.tar.gz")
    .add_local_dir("organic/runs/kcmd/17x-box/mtg-rl-build-libs-17x/ubuntu24_libs_a5", "/libs-17x")
)
BOXES, LIBS = Path("/boxes"), Path("/libs-17x")
# the container imports this file too, without the launcher's environment: hand it the same sizes
SIZES = modal.Secret.from_dict({"M_CORES": str(CORES), "M_MEM_MIB": str(MEM), "M_TIMEOUT_S": str(TIMEOUT)})
FN = dict(image=image, cpu=(CORES, CORES), memory=(MEM, MEM), timeout=TIMEOUT, volumes={VOL: vol}, retries=0,
          secrets=[SIZES])


def sh(cmd: str, env: dict | None = None, check: bool = True, cwd: Path | None = WORK) -> int:
    print(f">>> {cmd}", flush=True)
    r = subprocess.run(["bash", "-c", cmd], env=env, cwd=str(cwd) if cwd else None)
    if check and r.returncode != 0:
        raise RuntimeError(f"failed ({r.returncode}): {cmd}")
    return r.returncode


def setup(box: str) -> dict:
    """Unpack the box, install the pinned Linux libs, return the run environment."""
    if WORK.exists():
        shutil.rmtree(WORK)
    sh(f"tar --warning=no-unknown-keyword -xzf '{BOXES / box}' -C /tmp", cwd=None)
    print((WORK / "BUILD_INFO").read_text(), flush=True)
    lib_dir = WORK / "organic/prebuilt"
    lib_dir.mkdir(parents=True, exist_ok=True)
    for p in LIBS.glob("*.so*"):
        shutil.copy2(p, lib_dir / p.name)
    sha = hashlib.sha256((lib_dir / "liborganic.so").read_bytes()).hexdigest()
    if sha != EXPECT_LIB_SHA:
        raise SystemExit(f"liborganic.so sha {sha} != pinned {EXPECT_LIB_SHA}")
    venv = WORK / "draft-zero/.venv/bin"
    venv.mkdir(parents=True, exist_ok=True)
    (venv / "python").write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
    (venv / "python").chmod(0o755)
    env = os.environ.copy()
    env.update({"LD_LIBRARY_PATH": f"{lib_dir}:{env.get('LD_LIBRARY_PATH', '')}", "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1", "ORGANIC_LIB": str(lib_dir / "liborganic.so"),
                "ORGANIC_LIB_TORCH": str(lib_dir / "liborganic-torch.so"),
                "GORGE_CARDS": str(WORK / "gorge-organic/.cards"), "PY": sys.executable,
                "QUEUE_JOB_ID": os.environ.get("QUEUE_JOB_ID", "modal")})
    sh(f"{sys.executable} -c \"import ctypes,os,torch; ctypes.CDLL(os.environ['ORGANIC_LIB']); "
       f"print('libs ok, torch', torch.__version__)\"", env=env)
    return {"env": env, "lib_sha": sha, "build_info": (WORK / "BUILD_INFO").read_text()}


class Monitor(threading.Thread):
    """Every `every` s: CPU busy share of the container (/proc/stat, vCPUs we pay for) and the summed resident memory
    of our processes; commits the volume so a stop loses at most one interval of finished chunks."""

    def __init__(self, path: Path, every: float = 60.0):
        super().__init__(daemon=True)
        self.path, self.every, self.rows, self.stop = path, every, [], threading.Event()

    @staticmethod
    def _cpu():
        f = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        return sum(f), f[3] + (f[4] if len(f) > 4 else 0), sum(f[:3]) + sum(f[5:8])

    @staticmethod
    def _rss_gib() -> float:
        tot = 0
        for st in Path("/proc").glob("[0-9]*/status"):
            try:
                for ln in st.read_text().splitlines():
                    if ln.startswith("VmRSS:"):
                        tot += int(ln.split()[1])
            except OSError:
                pass
        return tot / 2**20

    def run(self):
        t0, i0, b0 = self._cpu()
        w0 = time.time()
        while not self.stop.wait(self.every):
            t1, i1, b1 = self._cpu()
            dt = time.time() - w0
            # busy cores = jiffies busy / (100 Hz x seconds); share of the vCPUs we pay for
            row = {"t": round(time.time()), "busy_vcpus": round((b1 - b0) / 100 / max(dt, 1), 2),
                   "busy_share": round((b1 - b0) / 100 / max(dt, 1) / VCPU, 3), "rss_gib": round(self._rss_gib(), 2)}
            t0, i0, b0, w0 = t1, i1, b1, time.time()
            self.rows.append(row)
            with self.path.open("a") as fh:
                fh.write(json.dumps(row) + "\n")
            try:
                vol.commit()
            except Exception as ex:  # noqa: BLE001
                print(f"volume commit failed: {ex}", flush=True)

    def summary(self) -> dict:
        self.stop.set()
        if not self.rows:
            return {}
        n = len(self.rows)
        return {"samples": n, "busy_share_mean": round(sum(r["busy_share"] for r in self.rows) / n, 3),
                "busy_vcpus_mean": round(sum(r["busy_vcpus"] for r in self.rows) / n, 2),
                "rss_gib_max": max(r["rss_gib"] for r in self.rows), "vcpus_paid": VCPU}


def _finish(root: Path, t0: float, result: dict) -> dict:
    h = (time.time() - t0) / 3600
    result.update({"container_h": round(h, 3), "est_cost_usd": round(h * RATE, 3), "cores": CORES, "mem_mib": MEM,
                   "rate_usd_h": round(RATE, 4)})
    (root / "DONE.json").write_text(json.dumps(result, indent=1) + "\n")
    vol.commit()
    print("=== DONE ===", json.dumps(result), flush=True)
    return result


@app.function(**FN)
def match(tag: str, start: int, end: int, total: int = 2000, seed: int = 21920, chunk: int = 10,
          model0: str = "c170", model1: str = "a6", run_tag: str = "B",
          extra: str = ("--tau 0.0067 --opp-tau 0.0067 --open-net organic/model/open134.json "
                        "--bottom-net organic/model/bottom134.json"),
          box: str = "box-192.tar.gz", margin_min: float = 30.0) -> dict:
    """192's eval_search on pairs [start, end) of the seed's `total`-pair list, exactly as run_kaggle.py's
    eval_search (same flags, EXTRA last), one single-threaded playout_eval per physical core (GOMAXPROCS 2, as on
    Kaggle), one process per chunk of `chunk` pairs. Chunks already on the volume are skipped (resume after a stop).
    No chunk starts later than `margin_min` before the timeout."""
    t0 = time.time()
    vol.reload()
    root = VOL / "192" / tag
    out = root / "eval_search"
    out.mkdir(parents=True, exist_ok=True)
    s = setup(box)
    env = s["env"]
    pool = WORK / "draft-zero/data/gorge/pool.tsv"
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    train_ids = {r[0] for r in rows if len(r) > 1 and r[1] == "train"}
    eval_decks = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if len(r) > 1 and r[1] == "eval"]
    assert not (train_ids & {Path(d).stem for d in eval_decks}), "train/eval overlap"
    run_dir = WORK / "run-eval-search"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "config.json").write_text(json.dumps({"deck_pool": str(pool), "eval_decks": eval_decks}))
    m = WORK / "organic/model"
    chunks = [(k, min(k + chunk, end)) for k in range(start, end, chunk)]
    todo = [c for c in chunks if not (out / f"{run_tag}_p{c[0]:04d}_{c[1]:04d}_s{seed}.jsonl").exists()
            or not (out / f"{run_tag}_p{c[0]:04d}_{c[1]:04d}_s{seed}.jsonl").read_text().strip()]
    workers = max(1, VCPU // 2 + 1)  # a worker uses ~1.7 CPUs at GOMAXPROCS 2 (Kaggle 192-s-0: 77,528 CPU-s / 44,708 s)
    deadline = t0 + TIMEOUT - margin_min * 60
    print(f"match {model0} vs {model1} seed {seed}: {len(todo)}/{len(chunks)} chunks to play, {workers} workers",
          flush=True)
    mon = Monitor(root / "util.log")
    mon.start()

    def play(c):
        if time.time() > deadline:
            return (c, "skipped: deadline")
        t = f"{run_tag}_p{c[0]:04d}_{c[1]:04d}"
        cmd = (f"GOMAXPROCS=2 $PY organic/playout_eval.py --run '{run_dir}' "
               f"--ckpt '{m}/{model0}.pt' --go '{m}/{model0}.orgw' --opp-ckpt '{m}/{model1}.pt' "
               f"--opp-go '{m}/{model1}.orgw' --playout 144 --vs playout --opp-playout 144 "
               f"--stop-z 2.0 --stop-eq 0.005 --stop-step 8 --opp-stop-z 2.0 --opp-stop-eq 0.005 "
               f"--rows 128 --tau 0.02 --turns 2 --depth 40 --opp-turns 2 --opp-depth 40 --cap 16 "
               f"--go-threads 1 --threads 1 --belief 28366 --belief-pool '{pool}' "
               f"--pairs {total} --start-pair {c[0]} --end-pair {c[1]} --chunk {chunk} "
               f"--seed {seed} --hours 24 --out '{out}' --tag '{t}' {extra} > '{out}/{t}.log' 2>&1")
        rc = sh(cmd, env=env, check=False)
        return (c, rc)

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(play, todo))
    util = mon.summary()
    played = sum(1 for _, rc in res if rc == 0)
    sw = sp = lo = 0
    cpu_s = 0.0
    for jf in sorted(out.glob(f"{run_tag}_p*_s{seed}.jsonl")):
        for ln in jf.read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                a, b, c = r["sweep_split_loss"]
                sw, sp, lo, cpu_s = sw + a, sp + b, lo + c, cpu_s + float(r.get("cpu_s", 0))
    n = sw + sp + lo
    return _finish(root, t0, {"job": "match", "tag": tag, "range": [start, end], "seed": seed, "chunks_played": played,
                              "chunk_results": [[c[0], c[1], rc] for c, rc in res], "pairs_on_volume": n,
                              "sweep_split_loss": [sw, sp, lo], "score": (sw + 0.5 * sp) / n if n else None,
                              "cpu_s_per_pair": round(cpu_s / n, 1) if n else None, "lib_sha": s["lib_sha"],
                              "util": util})


@app.function(**FN)
def searchgen185(k: int, max_games: int = 1630, games: int = 0, hours: float = 0.0, box: str = "box-17x.tar.gz",
                 tag: str = "") -> dict:
    """185 wave-1 shard set k: organic/run_185.sh's exact searchgen flags (seed 21850 + 97k), plus --max-games so the
    set matches a Kaggle session's ~1,629 games, with games in flight sized to the container. Writes straight to the
    volume (shards every 100 games); a restart after a stop writes to a fresh -rN directory with a new seed."""
    t0 = time.time()
    vol.reload()
    s = setup(box)
    env = dict(s["env"], CORES=str(VCPU))
    name = tag or f"k{k}"
    base = VOL / "185" / "w1"
    root = base / name
    n = 0
    while (root / "config.json").exists():
        n += 1
        root = base / f"{name}-r{n}"
    root.mkdir(parents=True)
    seed = 21850 + 97 * k + 100000 * n
    games = games or 2 * VCPU
    hours = hours or max(0.25, (TIMEOUT / 3600) - 0.4)
    a6 = "organic/runs/098-judge-credit/kaggle/J"
    mon = Monitor(root / "util.log")
    mon.start()
    cmd = (f"$PY organic/searchgen.py --out '{root}' --go {a6}/final.orgw --ckpt {a6}/final.pt "
           f"--playout 144 --cap 16 --tau 0.0067 --rows 128 --playout-frac 0.25 --games {games} --split train "
           f"--seed {seed} --hours {hours} --cpu-hours {hours * VCPU:.1f} --shard-games 100 --max-games {max_games} "
           f"2>&1 | tee '{root}/stdout.log'")
    rc = sh(f"set -o pipefail; {cmd}", env=env, check=False)
    util = mon.summary()
    last = {}
    lj = root / "log.jsonl"
    if lj.exists():
        lines = [ln for ln in lj.read_text().splitlines() if ln.strip()]
        last = json.loads(lines[-1]) if lines else {}
    res = _finish(root, t0, {"job": "searchgen185", "k": k, "dir": str(root), "seed": seed, "rc": rc,
                             "games_in_flight": games, "last_log": last, "lib_sha": s["lib_sha"], "util": util})
    (base / f"{name}.DONE.json").write_text(json.dumps(res, indent=1) + "\n")  # the queue's done_file
    vol.commit()
    return res
