"""python organic/test_325_gae.py: the faster gae() gives the same bits as the row-by-row loop it replaced, on
random games. With --time: how long each takes on an update's worth of rows, alone and beside threads that run Python."""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import END_NATURAL  # noqa: E402
from train_a4 import gae  # noqa: E402


def old_gae(a, results, lam):
    v = a["value"].astype(np.float64)
    key = a["game"].astype(np.int64) * 2 + a["seat"].astype(np.int64)
    order = np.argsort(key, kind="stable")
    n = len(v)
    adv = np.zeros(n)
    ks, vs = key[order], v[order]
    run = 0.0
    for j in range(n - 1, -1, -1):
        g, s = divmod(int(ks[j]), 2)
        if j == n - 1 or ks[j + 1] != ks[j]:
            w, code, _ = results[g]
            R = 0.0 if (code != END_NATURAL or w < 0) else (1.0 if w == s else -1.0)
            run = R - vs[j]
        else:
            run = vs[j + 1] - vs[j] + lam * run
        adv[order[j]] = run
    return adv.astype(np.float32), (adv + v).astype(np.float32)


def games(rng, rows, n_games, base=0):
    a = {"game": rng.integers(n_games, size=rows) + base, "seat": rng.integers(2, size=rows).astype(np.int8),
         "value": rng.uniform(-1, 1, rows).astype(np.float32)}
    results = {g + base: (int(rng.integers(-1, 2)), END_NATURAL if rng.random() < .9 else END_NATURAL + 1, 10)
               for g in range(n_games)}
    return a, results


def main():
    rng = np.random.default_rng(325)
    for rows, n_games in [(0, 1), (1, 1), (2, 1), (50, 40), (3000, 3), (20000, 200), (5000, 5000), (100000, 700)]:
        for lam in (0.95, 1.0, 0.0):
            a, results = games(rng, rows, n_games, base=1 << 39 if rows == 3000 else 0)
            for x, y in zip(old_gae(a, results, lam), gae(a, results, lam)):
                assert x.dtype == y.dtype and x.tobytes() == y.tobytes(), (rows, n_games, lam)
    print("PASS gae: same bits")
    if "--time" in sys.argv:
        import threading
        a, results = games(rng, 285_000, 2000)
        for busy in (0, 3):   # beside threads doing what a collector does: a short wait, then Python
            stop = threading.Event()

            def other():
                while not stop.is_set():
                    time.sleep(0.005)
                    end = time.perf_counter() + 0.005
                    while time.perf_counter() < end:
                        sum(range(100))
            th = [threading.Thread(target=other) for _ in range(busy)]
            for x in th:
                x.start()
            for name, f in (("old", old_gae), ("new", gae)):
                t = time.perf_counter()
                for _ in range(3):
                    f(a, results, 0.95)
                print(f"{busy} other threads, {name}: {(time.perf_counter() - t) / 3:.3f} s for 285,000 rows")
            stop.set()
            for x in th:
                x.join()


if __name__ == "__main__":
    main()
