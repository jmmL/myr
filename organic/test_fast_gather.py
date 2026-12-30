"""Exp 206 --fast-gather (organic/train_a4.py): each update's rows copied by threads, the same arrays byte for byte.

  python organic/test_fast_gather.py                  # made-up rows, no library: seconds
  MTG_SMOKE=1 ORGANIC_LIB=... CORES=2 python organic/test_fast_gather.py --real OUT   # the trainer, small, CPU, 1 minute
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ORG = Path(__file__).resolve().parent
ROOT = ORG.parent
sys.path.insert(0, str(ORG))
os.environ.setdefault("MTG_SMOKE", "1")
import train_a4 as ta  # noqa: E402

THREADS = (1, 2, 4)


def chunk(r, games, wide=False):
    """One harvest: a row for some of the games now running, tokens and options ragged (wide: another dtype)."""
    n = int(r.integers(1, 9))
    nt, no = r.integers(1, 40, n), r.integers(2, 20, n)
    T, O = int(nt.sum()), int(no.sum())
    f = np.float32 if wide else np.float16
    i = np.int32 if wide else np.int16
    return {"tok_f": r.random((T, 5)).astype(f), "tok_i": r.integers(0, 99, (T, 3)).astype(i),
            "opt_i": r.integers(0, 99, (O, 4)).astype(i), "opt_f": r.random((O, 2)).astype(f), "tgt": r.random(O).astype(f),
            "glo_f": r.random((n, 6)).astype(np.float32), "game": r.choice(games, n).astype(np.int64),
            "seat": r.integers(0, 2, n).astype(np.int8), "ntok": nt.astype(np.int16), "nopt": no.astype(np.int16),
            "deck_i": r.integers(0, 99, (n, 7)).astype(np.int16), "logp": r.random(n).astype(np.float32)}


def updates(threads, seed, done, n_col=3, n_upd=4, mixed=False):
    """Blocks and put-back rows of several updates in a row; done: the share of the games that finish in each."""
    r, out = np.random.default_rng(seed), []
    cols = [SimpleNamespace(lock=threading.Lock(), chunks=[]) for _ in range(n_col)]
    first = np.zeros(n_col, np.int64)
    for _ in range(n_upd):
        takes = []
        for k, c in enumerate(cols):
            games = np.arange(first[k], first[k] + 12) + (k << 36)
            c.chunks += [chunk(r, games, mixed and r.random() < 0.3) for _ in range(int(r.integers(0, 30)))]
            fin = games[r.random(12) < done]
            fin = fin if done < 1 else np.unique(np.concatenate([ch["game"] for ch in c.chunks] + [games]))
            takes.append((c, c.chunks, dict.fromkeys(fin.tolist())))
            c.chunks = []
            first[k] += 6
        n_threads = threading.active_count()
        a = ta.gather_update(takes, threads) if threads else ta.gather_update(takes)
        assert threading.active_count() == n_threads
        for _, chs, _ in takes:  # --lean-rows: no chunk keeps an array once it is copied
            assert a is None or all(v is None for ch in chs for v in ch.values())
        out.append((a, [[dict(ch) for ch in c.chunks] for c in cols]))  # the next update empties the dicts themselves
    return out


def equal(x, y):
    if x is None or y is None:
        assert x is y
        return
    assert list(x) == list(y)
    for k in x:
        assert x[k].dtype == y[k].dtype and x[k].shape == y[k].shape and x[k].tobytes() == y[k].tobytes(), k
        assert y[k].flags.c_contiguous and y[k].flags.owndata


def test_same_bytes():
    seen = {"put back": 0, "nothing": 0, "blocks": 0}
    for job in (64, 3000, 4 << 20):  # jobs smaller than a chunk, across chunks, and one for all
        ta.FAST_JOB = job
        for done in (0.0, 0.05, 0.5, 0.95, 1.0):
            for mixed in (False, True):
                for n_col in (1, 4):
                    seed = int(done * 100) + 1000 * n_col
                    ref = updates(0, seed, done, n_col, mixed=mixed)
                    for n in THREADS:
                        new = updates(n, seed, done, n_col, mixed=mixed)
                        for (a, ra), (b, rb) in zip(ref, new, strict=True):
                            equal(a, b)
                            assert [len(x) for x in ra] == [len(x) for x in rb]
                            for x, y in zip(sum(ra, []), sum(rb, []), strict=True):
                                equal(x, y)
                    seen["put back"] += sum(len(x) for _, ra in ref for x in ra)
                    seen["nothing"] += sum(a is None for a, _ in ref)
                    seen["blocks"] += sum(a is not None for a, _ in ref)
    ta.FAST_JOB = 4 << 20
    assert min(seen.values()) > 20, seen


def raises(kind, what, f):
    n = threading.active_count()
    try:
        f()
    except kind as ex:
        assert what in str(ex), ex
        assert threading.active_count() == n, "a copy thread outlived the call"
        return
    raise AssertionError(f"no error: {what}")


def one(spoil=None):
    r = np.random.default_rng(5)
    chs = [chunk(r, np.arange(6)) for _ in range(40)]
    if spoil:
        spoil(chs[20])
    return [(SimpleNamespace(lock=threading.Lock(), chunks=[]), chs, dict.fromkeys(range(3)))]


def test_errors():
    real, calls = ta._copy_job, []

    def bad(job):
        calls.append(threading.current_thread().name)
        if len(calls) == 3:
            raise MemoryError("no room")
        return real(job)
    ta.FAST_JOB = 200
    ta._copy_job = bad
    try:
        for n in THREADS:
            calls.clear()
            raises(MemoryError, "no room", lambda: ta.gather_update(one(), n))
            assert all(c.startswith("gather206") for c in calls) == (n > 1)
    finally:
        ta._copy_job = real
        ta.FAST_JOB = 4 << 20
    for k in ("tok_f", "opt_i", "glo_f", "deck_i"):  # an array shorter or longer than its rows say: "clip" would hide it
        for cut in (lambda x: x[:-1], lambda x: np.concatenate([x, x[:1]])):
            for n in THREADS:
                raises(ValueError, k, lambda: ta.gather_update(one(spoil=lambda c: c.update({k: cut(c[k])})), n))


# --- the trainer itself --------------------------------------------------------------------------------------------------
def digest(v) -> str:
    return hashlib.sha256(f"{v.dtype} {v.shape}".encode() + np.ascontiguousarray(v).tobytes()).hexdigest()[:16]


def driver(argv):
    """train_a4.main() with a record of what each update() was given. So that a run repeats itself, every update ends
    with all collectors asleep at their caps."""
    rec, cols, real, init = open(argv[0], "w"), [], ta.update, ta.Collector.__init__
    sys.argv = ["train_a4.py"] + argv[1:]

    def col_init(self, *a, **k):
        init(self, *a, **k)
        cols.append(self)

    def update(model, aux, ref, opt, batch, adv, ret, *a, **k):
        # the library's worker threads race for the next game number (off against off too): number by appearance
        _, at, inv = np.unique(batch.a["game"], return_index=True, return_inverse=True)
        x = {**batch.a, "game": np.argsort(np.argsort(at))[inv], "adv": adv, "ret": ret}
        row = {"rows": batch.n, "block": {k: digest(v) for k, v in x.items()}}
        st = real(model, aux, ref, opt, batch, adv, ret, *a, **k)
        row["weights"] = {k: digest(v.cpu().numpy()) for k, v in model.state_dict().items()}
        rec.write(json.dumps(row) + "\n")
        rec.flush()
        while any(c.finished() < c.cap for c in cols) and not any(c.error for c in cols):
            time.sleep(0.01)
        return st
    ta.Collector.__init__, ta.update = col_init, update
    ta.Collector.finished = lambda self: min(len(self.results), self.cap)  # the first take: all at their caps too
    ta.main()


def real(out, net):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    def go(name, *extra):
        run = out / name
        cmd = [sys.executable, str(Path(__file__).resolve()), "--driver", str(out / f"{name}.jsonl"), "--run", str(run),
               "--init", f"{net}.pt", "--init-go", f"{net}.orgw", "--games", "24", "--slots", "24", "--collectors", "3",
               "--minibatch", "512", "--lr", "1.5e-4", "--vf", "1.0", "--lam", "0.95", "--epochs", "1", "--len-chunks", "4",
               "--train-device", "cpu", "--data-device", "--chunk-backward", "--threads", "1", "--eval-every", "1000",
               "--eval-pairs", "1", "--eval-threads", "1", "--updates", "4", "--hours", "0.05",
               "--deck-pool", str(ta.POOL_TSV), *extra]
        t = time.time()
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=100)
        if r.returncode:
            return r, None, None
        rows = [json.loads(ln) for ln in open(out / f"{name}.jsonl")]
        log = [json.loads(ln) for ln in open(run / "log.jsonl") if ln.startswith('{"update"')]
        print(f"{name}: {time.time() - t:.0f} s, rows {[x['rows'] for x in rows]}, gather_s {[x['gather_s'] for x in log]}")
        return r, rows, log
    runs = [go("off1", "--lean-rows"), go("off2", "--lean-rows"), go("on2", "--lean-rows", "--fast-gather", "2")]
    for r, *_ in runs:
        assert r.returncode == 0, r.stderr[-2000:]
    off1, off2, on = (x[1] for x in runs)
    print("off = off:", off1 == off2, " off = on:", off1 == on)
    assert off1 == off2 == on and len(on) == 4
    timing = {"wall_h", "cpu_h", "wait_s", "train_s", "wait_cores", "collect", "col_steps", "land_drop", "gather_s"}
    logs = [[json.dumps({k: v for k, v in x.items() if k not in timing}) for x in r[2]] for r in runs]
    assert logs[0] == logs[2]
    for extra in (["--fast-gather", "2"], ["--lean-rows", "--fast-gather", "-1"]):
        r = go("refused", *extra)[0]
        assert r.returncode == 1 and "--fast-gather needs" in r.stderr, r.stderr[-2000:]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--driver"]:
        driver(sys.argv[2:])
        sys.exit()
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", metavar="OUT")
    ap.add_argument("--net", default=str(ROOT / "organic/runs/170-retrain-corrected/pick/final"))
    a = ap.parse_args()
    if a.real:
        real(a.real, a.net)
    else:
        for name, f in list(globals().items()):
            if name.startswith("test_"):
                f()
                print("ok", name, flush=True)
    print("ok")
