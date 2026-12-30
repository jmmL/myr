"""Exp 206: where one update's time goes, measured on the Colab machine just before the long run goes on (22 Dec).

  python prof_206.py OUT          # about 4 minutes, from the folder mtg-rl on the machine; colab_206_remote.py starts it

Plays and trains UPDATES updates with watch_206.py's own command for its first setting, from a copy of the newest weights,
in OUT/work. Nothing of it reaches the run: other folder, other seed, its weights are deleted. Files in OUT:
  times.json    each big step of the main thread (start, seconds, CPU seconds) and, every half second, the CPU used by thread
  stacks.json   update 4: where the main thread and the collectors were, sampled every 10 ms
  torch.json    update 5: the learner's operations over ACTIVE steps, by their own GPU and CPU time
  gpu.csv       nvidia-smi five times a second; log.jsonl: the trainer's log; go/: Go CPU profile of the self-play
Updates 1 to 3 carry only the first and the last of these, so their times are the ones to read.
"""
import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

UPDATES, LIMIT_S = int(os.environ.get("PROF_UPDATES", "6")), 420
STACKS, TORCH = UPDATES - 2, UPDATES - 1
WAIT, WARM, ACTIVE = map(int, os.environ.get("PROF_STEPS", "5,2,6").split(","))


def outer(out):
    sys.path.insert(0, "organic")
    import watch_206 as w
    work = out / "work"
    shutil.rmtree(out, ignore_errors=True)
    work.mkdir(parents=True)
    start = work / "start.pt"
    shutil.copyfile(os.environ.get("PROF_INIT") or out.parent / "latest.pt", start)
    games = int(os.environ.get("PROF_GAMES", "2000"))
    a = w.argparse.Namespace(out=str(work), init=str(start), goal=UPDATES * games, hours=1, games=games, seed=906_000,
                             device=os.environ.get("PROF_DEVICE", "cuda"), play_threads=max(1, (os.cpu_count() or 4) - 2))
    w.export_net(start)   # launch() would do it, but Popen is replaced there
    got, real = {}, subprocess.Popen
    w.subprocess.Popen = lambda cmd, **k: got.update(cmd=cmd, env=k["env"])   # the command only
    try:
        w.Run(a).launch(a.goal, w.CONFIGS[0])
    finally:
        w.subprocess.Popen = real
    env = dict(got["env"], ORGANIC_PPROF="cpu", ORGANIC_PPROF_DIR=str(out / "go"))
    smi = None
    if shutil.which("nvidia-smi"):
        smi = real(["nvidia-smi", "--query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used,power.draw,clocks.sm",
                    "--format=csv,noheader,nounits", "-lms", "200"], stdout=open(out / "gpu.csv", "w"), stderr=subprocess.DEVNULL)
    p = real([sys.executable, __file__, "--inner", str(out), *got["cmd"][2:]], env=env, stdout=open(out / "trainer.log", "w"),
             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        code = p.wait(LIMIT_S)
    except subprocess.TimeoutExpired:
        code = "too long"
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        if smi:
            smi.kill()
        for f in work.glob("seg*/log.jsonl"):
            shutil.copyfile(f, out / "log.jsonl")
        shutil.rmtree(work, ignore_errors=True)
    print("profile:", code, flush=True)


def thread_cpu():
    """CPU seconds so far by thread name (Linux)."""
    tick, d = os.sysconf("SC_CLK_TCK"), {}
    for t in Path("/proc/self/task").glob("*"):
        try:
            s = (t / "stat").read_text()
        except OSError:
            continue
        name, f = s[s.index("(") + 1:s.rindex(")")], s.rsplit(")", 1)[1].split()
        name = f"{name}:{t.name}" if int(t.name) == os.getpid() else name
        d[name] = d.get(name, 0) + (int(f[11]) + int(f[12])) / tick
    return d


def inner(out, argv):
    sys.path.insert(0, "organic")
    import train_a4 as T   # may start this script again with the engine's thread settings
    import torch
    steps, cpu, stacks, upd, main_id, t0 = [], [], {}, [-1], threading.get_ident(), time.time()

    def save():
        (out / "times.json").write_text(json.dumps({"t0": t0, "steps": steps, "cpu": cpu}))

    def timed(name):
        f = getattr(T, name)

        def g(*a, **k):
            t, c = time.time(), time.thread_time()
            try:
                return f(*a, **k)
            finally:
                if threading.get_ident() == main_id:
                    steps.append([upd[0], name, round(t - t0, 3), round(time.time() - t, 3), round(time.thread_time() - c, 3)])
        setattr(T, name, g)

    def sample():
        while True:
            if upd[0] == STACKS:   # which line each Python thread is on
                names = {t.ident: t.name for t in threading.enumerate()}
                for i, fr in sys._current_frames().items():
                    who = "main" if i == main_id else names.get(i, "?")
                    at = []
                    while fr is not None and len(at) < 3:
                        at.append(f"{Path(fr.f_code.co_filename).name}:{fr.f_code.co_name}:{fr.f_lineno}")
                        fr = fr.f_back
                    k = who + " | " + " < ".join(at)
                    stacks[k] = stacks.get(k, 0) + 1
                time.sleep(0.01)
            if upd[0] != STACKS or not cpu or time.time() - t0 - cpu[-1][0] > 0.5:
                cpu.append([round(time.time() - t0, 3), upd[0], thread_cpu()])
                if upd[0] != STACKS:
                    time.sleep(0.5)

    plain = T.update

    def update(*a, **k):
        if upd[0] != TORCH:
            return plain(*a, **k)
        from torch.profiler import ProfilerActivity as A, profile, schedule
        from torch.optim.optimizer import register_optimizer_step_post_hook as hook
        acts = [A.CPU] + ([A.CUDA] if torch.cuda.is_available() else [])
        with profile(activities=acts, schedule=schedule(wait=WAIT, warmup=WARM, active=ACTIVE, repeat=1),
                     on_trace_ready=lambda p: ops(p)) as p:
            h = hook(lambda *_: p.step())
            try:
                return plain(*a, **k)
            finally:
                h.remove()

    def ops(p):
        rows = [{"op": e.key, "n": e.count, "cpu_ms": round(e.self_cpu_time_total / 1e3, 2),
                 "gpu_ms": round((getattr(e, "self_device_time_total", None) or getattr(e, "self_cuda_time_total", 0) or 0) / 1e3, 2)}
                for e in p.key_averages()]
        top = {r["op"]: r for k in ("gpu_ms", "cpu_ms") for r in sorted(rows, key=lambda r: -r[k])[:40]}
        (out / "torch.json").write_text(json.dumps({"steps": ACTIVE, "gpu_ms": round(sum(r["gpu_ms"] for r in rows), 1),
                                                    "cpu_ms": round(sum(r["cpu_ms"] for r in rows), 1), "ops": list(top.values())}, indent=1))

    T.update = update
    for n in ("gather_update", "gae", "DeviceRows", "update", "export"):
        timed(n)
    take = T.gather_update

    def gather(*a, **k):
        upd[0] += 1   # an update starts when its games are complete
        save()
        return take(*a, **k)
    T.gather_update = gather
    threading.Thread(target=sample, daemon=True).start()
    leave = os._exit

    def finish(code):   # train_a4 ends with os._exit, which would skip the Go profile's last part
        save()
        (out / "stacks.json").write_text(json.dumps(sorted(stacks.items(), key=lambda x: -x[1])[:150], indent=0))
        atexit._run_exitfuncs()
        leave(code)
    os._exit = finish
    sys.argv = ["organic/train_a4.py", *argv]
    try:
        T.main()
    finally:
        save()


if __name__ == "__main__":
    if sys.argv[1] == "--inner":
        inner(Path(sys.argv[2]), sys.argv[3:])
    else:
        outer(Path(sys.argv[1]).resolve())
