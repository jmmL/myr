"""Exp 334: 8 million more self-play games on Foundations and MH3 together, on one Colab L4 (experiments/2026-12-25_334_scaling-8m.md).

  python organic/watch_334.py --out DIR --init START.pt [--goal 8000000] [--hours H]

watch_206.py's supervisor (segments, saves, stop rules, going on after a lost machine) with:
  - 308's recipe on both sets and the L4's fastest settings (exp 332); engine switches from setup_334.json
  - no search for a setting: it starts training at once, and stops the first time 15 minutes average under FLOOR games an hour
  - before the first game, and again on a machine with another PyTorch: check_332.py, the learner's gradients on this GPU
  - every update must come from the engine and the learner that were asked for
  - the check at --gate games: PAIRS pairs a set against the start, on this machine. Stops if the average of the two sets is
    under --gate-min, or either set under SET_MIN
  - the check at --flat games: the two newest saves against the two nearest to half as many games, --flat-pairs a pair of saves and set.
    Stops if the average is under --flat-min: the saves have stopped improving
  - a crash or a stall: goes on from the last save. The second time without --few-ops, the third time it stops. Counted over all machines
Files and exit codes as in watch_206.py.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch216  # noqa: E402
import watch_206 as w  # noqa: E402

ROOT, PY = w.ROOT, w.PY
MH3, FDN = "draft-zero/data/gorge-mh3/pool.tsv", "draft-zero/data/gorge/pool.tsv"
JOINT = {"ORGANIC_SET": "fdnblbmh3", "ORGANIC_PLCTR": "1"}
FAST = {"ORGANIC_GONET": "vec", "ORGANIC_LEANROW": "1", "ORGANIC_AVX512": "1", "PLAY_NICE": "19"}
FLOOR = 450_000   # games an hour. Expected 650,000; 8M games fit in the units at 560,000. This is for something being broken
SET_MIN = 0.49
CURVE = 250_000   # watch_206.py keeps a save on this grid
FEW = ["--few-ops", "--sync-depth", "2"]
CONFIG = dict(minibatch=8192, lr=1.5e-4, slots=256, few=True)
SETUP = json.loads((ROOT / "organic/setup_334.json").read_text())


def wrong_setup(row, few, lib_sha):
    """Why this update's log line is not from the run that was asked for (None: it is)."""
    b, c = row.get("build", {}), row.get("compile") or {}
    want = {"lib_sha": lib_sha, "gonet": "vec", "leanrow": "1", "avx512": "1"}
    bad = {k: b.get(k) for k, v in want.items() if v is not None and b.get(k) != v}
    if bad:
        return f"wrong engine or switches: {bad}"
    if not c or bool(c.get("few_ops")) != few:
        return f"wrong learner: {c}"
    return None


class Run(w.Run):
    def __init__(self, a):
        super().__init__(a)
        self.cfg = self.pr["config"] = {**CONFIG, **{k: v for k, v in (self.pr.get("config") or {}).items() if k == "few"}}
        self.pr.setdefault("faults", [])
        self.lib_sha = a.lib_sha
        self.save_progress()

    def env(self, **more):
        return dict(os.environ, **JOINT, **FAST, PYTHONUNBUFFERED="1", DECK_RESULTS="off", **more)

    def export(self, pt):
        old = dict(os.environ)
        os.environ.update(JOINT)
        try:
            return w.export_net(pt)
        finally:
            os.environ.clear()
            os.environ.update(old)

    def command(self, seg, init, go, updates):
        a, k, cuda = self.a, self.pr["seg"] - 1, self.a.device != "cpu"
        return [PY, "organic/train_a4.py", "--run", str(seg), "--init", str(init), "--init-go", str(go),
                "--deck-pool", MH3, "--deck-pool2", FDN, "--share2", "0.5", "--games", str(a.games), "--slots", str(self.cfg["slots"]),
                "--collectors", "1", "--collectors2", "1", "--minibatch", str(a.minibatch or self.cfg["minibatch"]), "--lr", str(self.cfg["lr"]),
                "--vf", "1.0", "--lam", "0.95", "--epochs", "2", "--ent", "0.01", "--len-chunks", "8",
                "--train-device", a.device, "--data-device", "--chunk-backward", "--lean-rows", "--sdpa", "--fast-gather", "2", "--rounds", "16",
                "--compile", "--embed-select", *(FEW if self.cfg["few"] else []), *(["--fused-adam", "--nb-copies"] if cuda else []),
                *SETUP["train_flags"], "--threads", "2", "--eval-every", str(a.save_every), "--eval-pairs", "1", "--eval-threads", "1",
                "--plateau", "1000000", "--updates", str(updates), "--hours", "30", "--cpu-hours", "600", "--seed", str(a.seed + 1000 * k)]

    def launch(self, goal, cfg):
        k = self.pr["seg"]
        seg = self.out / f"seg{k:02d}"
        shutil.rmtree(seg, ignore_errors=True)   # a crash between two saves of progress.json
        self.pr["seg"] = k + 1
        self.save_progress()
        init = Path(self.pr["ckpt"])
        cmd = self.command(seg, init, self.export(init), max(1, math.ceil((goal - self.pr["games"]) / self.a.games)))
        few = cfg["few"]
        w.bad_update = lambda row, base: _bad_update(row, base) or (wrong_setup(row, few, self.lib_sha) if self.lib_sha else None)
        with open(self.out / "trainer.log", "a") as log:
            self.child = subprocess.Popen(cmd, cwd=ROOT, env=self.env(CORES=str(self.a.play_threads)), stdout=log, stderr=subprocess.STDOUT,
                                          start_new_session=True)
        self.state(segment=k, config=cfg, rate=None)
        return seg

    def gradients(self):
        """check_332.py on this GPU, once for each PyTorch it meets. True: fine."""
        import importlib.metadata
        torch = importlib.metadata.version("torch")
        if self.a.device == "cpu" or torch in self.pr.get("gradients_ok", []):
            return True
        self.state(phase="gradient check")
        self.export(Path(self.pr["ckpt"]))
        res = self.out / "gradients.json"
        res.unlink(missing_ok=True)
        with open(self.out / "gradients.log", "a") as f:
            try:
                subprocess.run([PY, "organic/cloud/check_332.py", "few", self.pr["ckpt"], str(res)], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=600,
                               env=self.env(CORES=str(self.a.play_threads), CHECK_POOLS=f"{MH3} {FDN}", CHECK_GAMES="300", CHECK_DEVICE=self.a.device, CHECK_REUSE="0"))
            except subprocess.TimeoutExpired:
                pass
        if not (res.exists() and json.loads(res.read_text()).get("ok")):
            return False
        self.pr.setdefault("gradients_ok", []).append(torch)
        self.save_progress()
        return True

    def play(self, tag, net, opp, pairs, seed, pool):
        """One match on every thread, with the run's engine switches on both sides."""
        self.state(phase="gate match", match=tag)   # also says that this program is alive
        env = dict(os.environ, **JOINT, ORGANIC_GONET="vec", CORES=str(os.cpu_count()), PY=PY, MATCH_EXTRA=json.dumps(SETUP["match_extra"]),
                   MATCH_DECK_POOL=pool or self.a.fdn_pool)   # fdn_pool: rehearsals
        subprocess.run(["bash", "organic/raw_match.sh", tag, str(Path(net).resolve()), str(Path(opp).resolve()), str(pairs), str(seed),
                        str(self.out / "match")], cwd=ROOT, env=env, check=True, timeout=1500)
        r = json.loads((self.out / "match" / f"{tag}_s{seed}.json").read_text())
        return {k: r[k] for k in ("score", "ci95", "pairs")}

    def flat(self):
        """The two newest saves against the two nearest to half as many games: the average score of the four matches, or None without the saves."""
        a, g = self.a, self.pr["games"]
        saves = {int(p.stem[1:]): p for p in (self.out / "curve").glob("g0*.pt")}
        late = [g, max((x for x in saves if x <= g - 0.8 * self.a.curve), default=None)]
        early = [min((x for x in saves if x < 0.8 * g), key=lambda x: abs(x - g / 2), default=None)]
        early.append(max((x for x in saves if early[0] and x < early[0]), default=None))
        if None in late + early or late[1] <= early[0]:
            self.pr["flat"] = {"games": g, "skipped": "no saves to compare", "saves": sorted(saves)}
            self.save_progress()
            print(f"[334] check for a flat run at {g:,} games: {json.dumps(self.pr['flat'])}", flush=True)
            return None
        got = {}
        for i, (x, y) in enumerate(zip(late, early)):
            for j, (name, pool) in enumerate((("fdn", ""), ("mh3", MH3))):
                net = self.pr["ckpt"] if x == g else saves[x]
                got[f"{name}{i}"] = {"saves": [x, y], **self.play(f"flat{i}-{name}", net, saves[y], a.flat_pairs, 33403 + 2 * i + j, pool)}
        avg = sum(r["score"] for r in got.values()) / 4
        self.pr["flat"] = {"games": g, **got, "average": round(avg, 5), "stop_under": a.flat_min}
        self.save_progress()
        self.state(flat=self.pr["flat"])
        print(f"[334] check for a flat run at {g:,} games: {json.dumps(self.pr['flat'])}", flush=True)
        return avg

    def match(self):
        """The newest weights against the start on both sets' held-out decks, on every thread. Returns the average, or 0 if a set is under SET_MIN."""
        a, g = self.a, self.pr["games"]
        net = self.out / "curve" / f"gate{g:08d}.pt"
        shutil.copyfile(self.pr["ckpt"], net)
        got = {name: self.play(f"gate-{name}", net, a.init, a.gate_pairs, seed, pool) for name, pool, seed in (("fdn", "", 33401), ("mh3", MH3, 33402))}
        avg = (got["fdn"]["score"] + got["mh3"]["score"]) / 2
        self.pr["gate"] = {"games": g, **got, "average": round(avg, 5), "stop_under": a.gate_min, "stop_set_under": SET_MIN}
        self.save_progress()
        self.state(gate=self.pr["gate"])
        print(f"[334] check at {g:,} games: {json.dumps(self.pr['gate'])}", flush=True)
        return 0.0 if min(got["fdn"]["score"], got["mh3"]["score"]) < SET_MIN else avg

    def main(self):
        a = self.a
        new = False
        if not self.pr["faults"]:      # before the gradient check, so that it checks the torch that trains
            self.state(phase="installing torch")
            new = torch216.use()
        else:
            torch216.off()
        ok = self.gradients()
        if not ok and new:      # 2.16 failed it: try the image's torch before giving up on the machine
            print("[334] the gradient check failed on PyTorch 2.16: checking the image's torch", flush=True)
            torch216.off()
            ok = self.gradients()
        if not ok:
            return self.stop("stopped", "the gradient check failed on this GPU: gradients.log")
        while self.pr["games"] < a.goal:
            if a.gate and self.pr["games"] >= a.gate and "gate" not in self.pr:   # also after a machine lost during the check
                if self.match() < a.gate_min:
                    return self.stop("stopped", f"the check at {a.gate:,} games: {self.pr['gate']}")
            if a.flat and self.pr["games"] >= a.flat and "flat" not in self.pr:
                avg = self.flat()
                if avg is not None and avg < a.flat_min:
                    return self.stop("stopped", f"the saves have stopped improving at {a.flat:,} games: {self.pr['flat']}")
            self.state(phase="training")
            goal = a.gate if a.gate and "gate" not in self.pr else a.flat if a.flat and "flat" not in self.pr else a.goal
            r = self.segment(min(goal, a.goal), self.cfg)
            if r.startswith("stop:"):
                return self.stop("stopped", r[5:])
            if r == "slow":
                return self.stop("too slow", f"under {FLOOR:,} games an hour over 15 minutes")
            if r in ("stall", "crash"):
                torch216.off()
                self.pr["faults"].append({"why": r, "games": self.pr["games"], "few": self.cfg["few"], "t": time.time()})
                print(f"[334] {r} at {self.pr['games']:,} games", flush=True)
                if len(self.pr["faults"]) > 2:
                    self.save_progress()
                    return self.stop("stopped", f"{len(self.pr['faults'])} crashes or stalls: trainer.log")
                if len(self.pr["faults"]) == 2:
                    self.cfg["few"] = False
                self.save_progress()
        return self.stop("done", f"{self.pr['games']} games")


_bad_update = w.bad_update


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--init", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--goal", type=int, default=8_000_000)
    ap.add_argument("--hours", type=float, default=24, help="save and stop after this long")
    ap.add_argument("--gate", type=int, default=2_000_000, help="0: no check")
    ap.add_argument("--gate-min", type=float, default=0.505)
    ap.add_argument("--gate-pairs", type=int, default=10_000, help="a set")
    ap.add_argument("--flat", type=int, default=4_000_000, help="0: no check whether the saves still improve")
    ap.add_argument("--flat-min", type=float, default=0.503)
    ap.add_argument("--flat-pairs", type=int, default=5_000, help="a pair of saves and set, four matches")
    ap.add_argument("--curve", type=int, default=CURVE, help="rehearsals: the grid on which saves are kept")
    ap.add_argument("--games", type=int, default=2000, help="per update")
    ap.add_argument("--save-every", type=int, default=10, help="updates")
    ap.add_argument("--play-threads", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--seed", type=int, default=334_000)
    ap.add_argument("--poll", type=float, default=5)
    ap.add_argument("--lib-sha", default="", help="first 16 digits of the engine's sha256: every update must name it, and the fast switches")
    ap.add_argument("--minibatch", type=int, default=0, help="rehearsals")
    ap.add_argument("--fdn-pool", default="", help="rehearsals: held-out decks for the Foundations check")
    a = ap.parse_args()
    a.target = FLOOR / w.SLOW if a.device != "cpu" else 0.0
    r = Run(a)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        sys.exit(r.main())
    except Exception as ex:
        r.state(phase="failed", why=repr(ex)[:500])
        raise


if __name__ == "__main__":
    main()
