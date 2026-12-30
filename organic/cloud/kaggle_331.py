"""Exp 331 on a free 4-thread Kaggle CPU session: --rounds 1 against 16 with 308's settings (256 games, two sets, no
priority change, no GPU). Started by run_kaggle.py's command mode from the box root.

  python organic/cloud/kaggle_331.py            the whole plan -> organic/runs/331-kaggle/result.jsonl
  python organic/cloud/kaggle_331.py standin K SCALE ... trainer flags    (used by the plan)

1. self-play alone (bench_331): rows a second, and a hash that must not depend on K.
2. the trainer's own collection loop beside a stand-in for 308's compiled learner. Real figures an update from 308c on a
   Kaggle T4 (runs 2_C, 3_C, 7_C): learning 23.0 s, waiting 11.7 s, whole update 34.7 s, 558 chunks, main thread 12.4 s
   of CPU, autograd's thread 4.5 s. The stand-in does 558 chunks of small torch operations (they take Python's lock),
   one large one (it doesn't) and a short sleep for the GPU. Its amount of work is fixed once, by pilot runs with K=1,
   so that learning takes 23.0 s; then both arms do the same work.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "organic/runs/331-kaggle"
J2 = ROOT / "organic/runs/239-mh3-joint/J2"
MH3, FDN = ROOT / "draft-zero/data/gorge-mh3/pool.tsv", ROOT / "draft-zero/data/gorge/pool.tsv"
SMALL = os.environ.get("SMALL") == "1"
LEARN_S, CHUNKS = 23.0, 558


def standin(scale: float, flags: list[str]) -> None:
    sys.path.insert(0, str(ROOT / "organic"))
    sys.argv = ["train_a4.py", *flags]
    import torch
    import train_a4
    real, x, w = train_a4.collect_only_update, torch.ones(256, 64), torch.ones(64, 64) / 64
    big, chunks = torch.ones(384, 384) / 384, max(1, CHUNKS // (10 if SMALL else 1))
    small_ops, big_ops = max(1, round(1000 * scale)), max(1, round(6 * scale))
    log = open(Path(flags[flags.index("--run") + 1]) / "standin.jsonl", "a", buffering=1)
    last = [None]

    def update(*a):
        real(*a)
        torch.set_num_threads(1)
        t, c = time.perf_counter(), time.thread_time()
        for _ in range(chunks):
            y = x
            for _ in range(small_ops):
                y = torch.relu(y @ w)
            z = big
            for _ in range(big_ops):
                z = z @ big
            time.sleep(0.0045)
        t1 = time.perf_counter()
        log.write(json.dumps({"learn_s": t1 - t, "learn_cpu_s": time.thread_time() - c,
                              "update_s": None if last[0] is None else t1 - last[0]}) + "\n")
        last[0] = t1

    train_a4.collect_only_update = update
    train_a4.main()


def env() -> dict:
    e = dict(os.environ, ORGANIC_SET="fdnblbmh3", ORGANIC_PLCTR="1", ORGANIC_GONET="vec", ORGANIC_LEANROW="1",
             ORGANIC_AVX512="1" if "avx512f" in Path("/proc/cpuinfo").read_text() else "0", PYTHONUNBUFFERED="1",
             CORES="4")
    return e


def note(**kw) -> None:
    line = json.dumps(kw)
    print("[331]", line, flush=True)
    with open(OUT / "result.jsonl", "a") as f:
        f.write(line + "\n")


def alone(name: str, k: int) -> str:
    o = OUT / f"{name}.json"
    r = subprocess.run([sys.executable, "organic/bench_331.py", str(J2 / "final.orgw"), str(o), str(MH3), str(FDN), "--rounds",
                        "160" if SMALL else "1600", "--step-rounds", str(k)], cwd=ROOT, env=env(), capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    d = json.loads(o.read_text())
    note(what="alone", name=name, k=k, **{x: d[x] for x in ("rows_a_second", "cpu_us_a_row", "cores", "go_step_s", "harvest_s", "hash")})
    return d["hash"]


def beside(name: str, k: int, scale: float, updates: int = 7) -> dict:
    run = OUT / name
    run.mkdir(parents=True)
    n = 4 if SMALL else updates
    flags = ["--run", str(run), "--init", str(J2 / "final.pt"), "--init-go", str(J2 / "final.orgw"), "--deck-pool", str(MH3),
             "--deck-pool2", str(FDN), "--share2", "0.5", "--games", "200" if SMALL else "2000", "--slots", "256", "--collectors", "1",
             "--collectors2", "1", "--lean-rows", "--len-chunks", "8", "--train-device", "cpu", "--eval-device", "cpu",
             "--eval-pairs", "2", "--updates", str(n), "--seed", "331", "--collect-only", "--rounds", str(k)]
    with open(run / "out.txt", "w") as f:
        if subprocess.run([sys.executable, __file__, "standin", str(scale), *flags], cwd=ROOT, env=env(), stdout=f, stderr=f).returncode:
            raise SystemExit((run / "out.txt").read_text()[-2000:])
    # the run's last update ends inside the trainer's own exit, before the stand-in: its line is not there
    a = [json.loads(s) for s in (run / "standin.jsonl").read_text().splitlines()][2:]
    rows = [json.loads(s)["rows"] for s in (run / "log.jsonl").read_text().splitlines()][2:]
    m = {q: round(sum(u[q] for u in a) / len(a), 3) for q in ("update_s", "learn_s", "learn_cpu_s")}
    note(what="beside", name=name, k=k, scale=round(scale, 4), updates=len(a), rows=round(sum(rows) / len(rows)),
         each=[round(u["update_s"], 2) for u in a], **m)
    return m


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cpu = [s.split(":")[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines() if s.startswith("model name")]
    note(what="machine", cpu=cpu[0], threads=len(cpu), avx512=env()["ORGANIC_AVX512"], load=os.getloadavg()[0])
    order = [1, 16, 16, 1] if SMALL else [1, 16, 16, 1, 1, 16, 16, 1]
    hashes = {alone(f"alone{i}_{k}", k) for i, k in enumerate(order)}
    note(what="same rows in every run", ok=len(hashes) == 1)
    scale, goal = float(os.environ.get("SCALE", "1")), LEARN_S / (10 if SMALL else 1)
    for i in range(3):
        scale *= goal / beside(f"pilot{i}", 1, scale, 5)["learn_s"]
    for i, k in enumerate(order):
        beside(f"beside{i}_{k}", k, scale)


if __name__ == "__main__":
    if sys.argv[1:2] == ["standin"]:
        standin(float(sys.argv[2]), sys.argv[3:])
    else:
        main()
