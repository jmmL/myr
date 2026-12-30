"""Exp 206: runs and guards the long self-play training on one rented or Colab GPU machine.

  python organic/watch_206.py run  --out DIR --init A8NET.pt [--goal 4000000] [--target 250000]
  python organic/watch_206.py step --batch B.npz --init A8NET.pt --out FILE     # what larger steps do to one update
  python organic/watch_206.py settle --batch B.npz --init A8NET.pt --out FILE   # the same with settled Adam averages

`run` starts organic/train_a4.py in segments and reads its log once every few seconds:
  1. Speed check. Self-play and training run together with the first of CONFIGS. After the warm-up, a config passes
     when it reaches --target finished-and-trained games an hour; the next one is tried when it does not. None passes
     within --check-min minutes: stop. Games trained during the check count, so a pass costs nothing extra.
  2. Long run. When the last 15 minutes average under 80% of the target, or no update lands for 10 minutes, the
     trainer is restarted once from its newest weights (optimizer state included). A second time: save and stop.
  3. Gate at --gate games: 20,000 raw pairs against the starting network on this machine (about 7 minutes). Under
     --gate-min: stop.
Every update also has to be finite, and the mean move entropy within 35% of the first updates' (173 died by flattening).
progress.json (games so far, newest checkpoint) is enough to go on after a lost machine: start again with the same --out.
state.json is what the Mac side reads. A file named PAUSE in --out, or --hours, saves and stops.
Exit codes: 0 goal reached, 3 stopped on a rule (state.json: phase, why), 1 crash.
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

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
# (rows per step, step size, collector threads, games in flight). Adam's step grows with the square root of the batch.
CONFIGS = [dict(minibatch=8192, lr=1.5e-4, collectors=3, slots=384),
           dict(minibatch=8192, lr=1.5e-4, collectors=5, slots=640),
           dict(minibatch=16384, lr=2.1e-4, collectors=5, slots=640)]
WARM = 2               # updates left out of every rate: the first waits for games from an empty start
MIN_UPD, MIN_S = 6, 240  # a rate needs this many updates and seconds after the warm-up
WINDOW_S, STALL_S, SLOW = 900, 600, 0.8
CURVE = [10_000, 30_000, 100_000] + [250_000 * k for k in range(1, 200)]


class Pace:
    """Finished-and-trained games against time for one trainer segment; no clock of its own, so it can be tested."""

    def __init__(self, t0):
        self.t0, self.pts = t0, []

    def add(self, t, games):
        self.pts.append((t, games))

    def rate(self, window=None):
        """Games an hour since the warm-up, or over the last `window` seconds; None while there is too little."""
        p = self.pts[WARM - 1:]
        if window is not None and p:
            if p[-1][0] - p[0][0] < window:
                return None
            old = [x for x in p if x[0] <= p[-1][0] - window]
            p = [old[-1]] + [x for x in p if x[0] > old[-1][0]]
        if len(p) <= MIN_UPD or p[-1][0] - p[0][0] < MIN_S:
            return None
        return 3600 * (p[-1][1] - p[0][1]) / (p[-1][0] - p[0][0])

    def stalled(self, now):
        return now - (self.pts[-1][0] if self.pts else self.t0) > STALL_S


def bad_update(row, base_ent):
    """Why an update must stop the run (None: fine)."""
    for k in ("pi_loss", "v_loss", "entropy", "kl"):
        if not math.isfinite(row.get(k, float("nan"))):
            return f"{k} is {row.get(k)}"
    if base_ent and abs(row["entropy"] / base_ent - 1) > 0.35:
        return f"entropy {row['entropy']:.3f} against {base_ent:.3f} at the start"
    return None


def write(path: Path, obj):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)


def export_net(pt: Path):
    """x.pt -> x.orgw (export_go.py's own command also writes a parity file, not needed here)."""
    out = pt.with_suffix(".orgw")
    if not out.exists():
        code = ("import sys; from pathlib import Path; sys.path.insert(0, 'organic')\n"
                "from env import Env; from export_go import export; from model import load\n"
                "p = Path('draft-zero/data/gorge/pool.tsv')\n"
                "d = p.parent / 'decks' / (p.read_text().splitlines()[1].split('\\t')[0] + '.json')\n"
                "e = Env([d, d], batch=1)\n"
                "export(load(sys.argv[1], e.spec, e.cards()).eval(), Path(sys.argv[2]))\n")
        subprocess.run([PY, "-c", code, str(pt), str(out)], cwd=ROOT, check=True, timeout=300)
    return out


class Run:
    def __init__(self, a):
        self.a, self.out = a, Path(a.out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "curve").mkdir(exist_ok=True)
        self.child, self.deadline = None, time.time() + 3600 * a.hours
        p = self.out / "progress.json"
        self.pr = json.loads(p.read_text()) if p.exists() else {"games": 0, "ckpt": str(Path(a.init).resolve()), "seg": 0}
        self.pr.setdefault("base_ent", None)
        if not os.path.isabs(self.pr["ckpt"]):
            self.pr["ckpt"] = str(self.out / self.pr["ckpt"])
        self.cfg = self.pr.get("config")
        self.st = {"phase": "starting", "games": self.pr["games"], "goal": a.goal, "started": time.time()}

    def state(self, **kw):
        self.st.update(kw, updated=time.time(), games=self.pr["games"])
        write(self.out / "state.json", self.st)

    def save_progress(self):
        d = dict(self.pr)
        c = Path(d["ckpt"])
        if c.is_relative_to(self.out):   # a path that still holds on another machine
            d["ckpt"] = str(c.relative_to(self.out))
        write(self.out / "progress.json", d)

    def keep(self, pt: Path, games: int):
        """The newest weights, and a copy at every point of the learning curve."""
        new = self.out / "latest.pt"
        shutil.copyfile(pt, new.with_suffix(".partial"))
        new.with_suffix(".partial").replace(new)
        new.with_suffix(".orgw").unlink(missing_ok=True)
        passed = [c for c in CURVE if self.pr.get("curve", 0) < c <= games]
        if passed:
            shutil.copyfile(pt, self.out / "curve" / f"g{games:08d}.pt")
            self.pr["curve"] = passed[-1]
        self.pr.update(games=games, ckpt=str(new))
        self.save_progress()

    def launch(self, goal, cfg):
        a, k = self.a, self.pr["seg"]
        seg = self.out / f"seg{k:02d}"
        self.pr["seg"] = k + 1
        self.save_progress()
        init = Path(self.pr["ckpt"])
        go = export_net(init)
        n = max(1, math.ceil((goal - self.pr["games"]) / a.games))
        cmd = [PY, "organic/train_a4.py", "--run", str(seg), "--init", str(init), "--init-go", str(go),
               "--deck-pool", "draft-zero/data/gorge/pool.tsv", "--games", str(a.games), "--slots", str(cfg["slots"]),
               "--collectors", str(cfg["collectors"]), "--minibatch", str(cfg["minibatch"]), "--lr", str(cfg["lr"]),
               "--vf", "1.0", "--lam", "0.95", "--epochs", "2", "--ent", "0.01", "--len-chunks", "8",
               "--train-device", a.device, "--data-device", "--chunk-backward", "--sdpa", "--lean-rows",
               *(["--fast-gather", os.environ["FAST_GATHER"]] if os.environ.get("FAST_GATHER") else []),
               *(["--pick-rows", os.environ["PICK_ROWS"], "--pick-cap", os.environ.get("PICK_CAP") or "0"]
                 if os.environ.get("PICK_ROWS") else []),   # exp 307
               *(["--fused-adam", "--nb-copies"] if a.device != "cpu" else []),
               "--threads", "2", "--eval-every", "5", "--eval-pairs", "1", "--eval-threads", "1", "--plateau", "1000000",
               "--updates", str(n), "--hours", "30", "--cpu-hours", "600", "--seed", str(a.seed + 1000 * k)]
        env = dict(os.environ, CORES=str(a.play_threads), PYTHONUNBUFFERED="1")
        log = open(self.out / "trainer.log", "a")
        self.child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        log.close()
        self.state(segment=k, config=cfg, rate=None)
        return seg

    def end(self, seg, before, kill=False):
        """Stop the trainer (after its current update unless kill) and keep its last weights."""
        c = self.child
        if c.poll() is None and not kill:
            (seg / "STOP").touch()
            try:
                c.wait(240)
            except subprocess.TimeoutExpired:
                pass
        if c.poll() is None:
            os.killpg(c.pid, signal.SIGKILL)
            c.wait()
        self.newest(seg, before)
        self.child = None

    def newest(self, seg, before):
        """Record the segment's newest checkpoint; older ones go (each holds the optimizer state)."""
        done = len(self.rows(seg))
        if done and self.child.poll() is not None and (seg / "final.pt").exists():
            pt, g = seg / "final.pt", self.rows(seg)[-1]["games"]
        else:
            cks = sorted((seg / "ckpt").glob("u*.pt"))
            logged = {r["update"]: r["games"] for r in self.rows(seg)}
            cks = [c for c in cks if int(c.stem[1:]) in logged]   # its log line follows the save: a whole file
            if not cks:
                return
            pt, g = cks[-1], logged[int(cks[-1].stem[1:])]
            for c in cks[:-1]:
                c.unlink()
        if before + g > self.pr["games"]:
            self.keep(pt, before + g)

    @staticmethod
    def rows(seg):
        f = seg / "log.jsonl"
        out = []
        if f.exists():
            for ln in f.read_text().splitlines():
                if ln.startswith('{"update"'):
                    try:
                        out.append(json.loads(ln))
                    except ValueError:   # a line still being written
                        pass
        return out

    def segment(self, goal, cfg, check_until=None):
        """Trains to `goal` games. Returns done | fast (check passed) | slow | stall | crash | stop:<why>."""
        before, t0 = self.pr["games"], time.time()
        seg = self.launch(goal, cfg)
        pace, seen, checking = Pace(t0), 0, check_until is not None
        try:
            while True:
                time.sleep(self.a.poll)
                now = time.time()
                if (self.out / "PAUSE").exists():
                    self.end(seg, before)
                    return "stop:asked to stop"
                if now > self.deadline:
                    self.end(seg, before)
                    return "stop:out of time"
                rows = self.rows(seg)
                for r in rows[seen:]:
                    pace.add(t0 + 3600 * r["wall_h"], r["games"])
                    if self.pr["base_ent"] is None:
                        self.pr["base_ent"] = r["entropy"]
                    why = bad_update(r, self.pr["base_ent"])
                    if why:
                        self.end(seg, before, kill=True)
                        return "stop:" + why
                if len(rows) > seen:
                    seen = len(rows)
                    self.newest(seg, before)
                    x = rows[-1]
                    print(f"[206] {self.st['phase']}: {before + x['games']:,} games, {pace.rate(WINDOW_S) or pace.rate() or 0:,.0f} an "
                          f"hour, waited {x['wait_s']:.0f} s, trained {x['train_s']:.0f} s on {x['rows']:,} rows, kl {x['kl']:.4f}, "
                          f"entropy {x['entropy']:.3f}, v_loss {x['v_loss']:.3f}", flush=True)
                    self.state(rate=pace.rate(WINDOW_S) or pace.rate(), segment_games=rows[-1]["games"],
                               last={k: rows[-1].get(k) for k in ("wait_s", "train_s", "wait_cores", "rows", "kl", "entropy", "v_loss")})
                if self.child.poll() is not None:
                    self.newest(seg, before)
                    return "done" if self.child.returncode == 0 and self.pr["games"] >= goal else "crash"
                if checking:
                    r = pace.rate()
                    if r is not None and r >= self.a.target:
                        checking = False
                        self.cfg = self.pr["config"] = cfg
                        self.save_progress()
                        self.state(phase="training", check_rate=round(r))
                    elif r is not None or now > check_until:
                        self.st.setdefault("check", []).append({**cfg, "rate": r and round(r)})
                        self.end(seg, before)
                        return "slow"
                else:
                    r = pace.rate(WINDOW_S)
                    if r is not None and r < SLOW * self.a.target:
                        self.end(seg, before)
                        return "slow"
                if pace.stalled(now):
                    self.end(seg, before, kill=True)
                    return "stall"
        except BaseException:
            if self.child is not None and self.child.poll() is None:
                os.killpg(self.child.pid, signal.SIGKILL)
            raise

    def stop(self, phase, why):
        self.state(phase=phase, why=why)
        print(f"[206] {phase}: {why}", flush=True)
        return 0 if phase == "done" else 3

    def match(self):
        """Raw pairs of the newest weights against the starting network, on every thread of this machine."""
        a = self.a
        self.state(phase="gate match")
        g = self.pr["games"]
        net = self.out / "curve" / f"gate{g:08d}.pt"
        shutil.copyfile(self.pr["ckpt"], net)
        export_net(net)
        env = dict(os.environ, CORES=str(os.cpu_count()), PY=PY)
        subprocess.run(["bash", "organic/raw_match.sh", f"g{g}", str(net), str(Path(a.init).resolve()), str(a.gate_pairs),
                        "22061", str(self.out / "match")], cwd=ROOT, env=env, check=True, timeout=3600)
        r = json.loads((self.out / "match" / f"g{g}_s22061.json").read_text())
        self.pr["gate"] = {"games": g, "score": r["score"], "ci95": r["ci95"], "pairs": a.gate_pairs}
        self.save_progress()
        self.state(gate=self.pr["gate"])
        return r["score"]

    def main(self):
        a = self.a
        restarts = 0
        self.state(phase="installing torch")
        torch216.use()
        t_check = time.time() + 60 * a.check_min      # the install isn't part of the speed check
        self.state(phase="training" if self.cfg else "speed check")
        while self.pr["games"] < a.goal:
            goal = a.gate if a.gate and "gate" not in self.pr and self.pr["games"] < a.gate else a.goal
            if self.st["phase"] == "training":   # a config passed, now or before an earlier machine was lost
                r = self.segment(goal, self.cfg)
            else:
                r = "slow"
                for cfg in CONFIGS[:self.a.configs]:
                    if time.time() > t_check:
                        break
                    r = self.segment(goal, cfg, t_check)
                    if r != "slow" or self.st["phase"] == "training":
                        break
                if r == "slow" and self.st["phase"] != "training":
                    return self.stop("too slow", f"no setting reached {a.target} games an hour: {self.st.get('check')}")
            if r.startswith("stop:"):
                return self.stop("stopped", r[5:])
            if r in ("slow", "stall", "crash"):
                torch216.off()
                restarts += 1
                self.st.setdefault("restarts", []).append({"why": r, "games": self.pr["games"], "t": time.time()})
                if restarts > 1:
                    return self.stop("stopped", f"{r} again after one restart")
                continue
            if a.gate and self.pr["games"] >= a.gate and "gate" not in self.pr:
                if self.match() < a.gate_min:
                    return self.stop("stopped", f"gate: {self.pr['gate']}")
                self.state(phase="training")
        return self.stop("done", f"{self.pr['games']} games")


def one_update(a):
    """For step and settle: half of a batch's games to train on, the other half to judge on. Returns (fresh model, saved
    optimizer state, judge(model), learn(model, optimizer, rows per step, epochs, seed), sizes)."""
    import copy
    import numpy as np
    import torch
    sys.path.insert(0, str(ROOT / "organic"))
    import bench_train
    import learner_opts
    import train_a4
    from env import Env
    from model import Model, ModelConfig
    from rollout import Batch
    from verify_244 import ns
    z = np.load(a.batch)
    rows = {k: z[k] for k in z.files if k != "_res"}
    res = {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in z["_res"]}
    probe = Env(bench_train.decks(ROOT / "draft-zero/data/gorge/pool.tsv")[:2], batch=1)
    spec, tables = probe.spec, probe.cards()
    probe.close()
    ck = torch.load(a.init, map_location="cpu", weights_only=False)
    m0 = Model(spec, tables, ModelConfig(**ck["cfg"]))
    m0.load_state_dict(ck["state"])
    full = Batch(rows)
    odd = rows["game"].astype(np.int64) % 2 == 1
    tr, te = full.select(~odd), full.select(odd)
    adv, ret = train_a4.gae(tr.a, res, 0.95)
    tadv, tret = train_a4.gae(te.a, res, 0.95)
    tadv = (tadv - tadv.mean()) / tadv.std()
    learner_opts.patch_sdpa()

    def judge(m):
        """On the other games: how far the move odds went (kl), the policy objective and the value error."""
        m.eval()
        m.clear_cache()
        out = np.zeros(3)
        with torch.no_grad():
            cards = m.cards()
            order = np.argsort(te.a["ntok"], kind="stable")
            for p in np.array_split(order, max(1, te.n // 2048)):
                l, v = m(te.tensors(p, a.device), cards=cards)
                lp = torch.log_softmax(l, -1).gather(1, torch.from_numpy(te.a["act"][p].astype(np.int64)).to(a.device)[:, None])[:, 0]
                d = lp.cpu().numpy() - te.a["logp"][p]
                out += [(np.exp(d) - 1 - d).sum(), (np.exp(d) * tadv[p]).sum(), ((v.cpu().numpy() - tret[p]) ** 2).sum()]
        return dict(zip(("kl", "objective", "value_error"), (out / te.n).round(6).tolist()))

    def learn(m, opt, mb, epochs, seed, target_kl=0.03):
        np.random.seed(seed)
        train_a4.update(m, None, None, opt, tr, adv, ret, None,
                        ns(epochs=epochs, minibatch=mb, chunk_backward=True, data_device=True, target_kl=target_kl), a.device)
    return (lambda: copy.deepcopy(m0).to(a.device)), (ck.get("extra") or {}).get("opt"), judge, learn, {"train_rows": tr.n, "test_rows": te.n}


def step(a):
    """One update from the same start and games with today's step (2,048 rows at 7.5e-5) and the larger ones, the saved
    optimizer averages as they are."""
    import copy
    import torch
    import learner_opts
    fresh, saved, judge, learn, sizes = one_update(a)
    done = {**sizes, "start": judge(fresh())}
    for mb, lr in ((2048, 7.5e-5), (8192, 7.5e-5), (8192, 1.5e-4), (16384, 2.1e-4)):
        for seed in (0, 1):
            m = fresh()
            opt = torch.optim.Adam(m.parameters(), lr=lr, eps=1e-5)
            if saved:
                learner_opts.load_opt_state(opt, copy.deepcopy(saved))
            for g in opt.param_groups:
                g["lr"] = lr
            learn(m, opt, mb, 2, seed)
            done[f"mb{mb}_lr{lr}_s{seed}"] = judge(m)
            print(json.dumps({f"mb{mb}_lr{lr}_s{seed}": done[f"mb{mb}_lr{lr}_s{seed}"]}), flush=True)
    write(Path(a.out), done)


SETTLE_RULE = dict(low=0.5, high=2.0, seeds=3)   # fixed 22 Dec 05:50 UTC, before the first run


def settle_verdict(kl, seeds=SETTLE_RULE["seeds"]):
    """kl: {arm: [one per seed]}. An arm passes when its KL over today's step's lies within the range for every seed and
    it stays below the step that exp 170 found worse (2,048 at 1.5e-4, arm NL)."""
    ref, worse = kl["mb2048_lr7.5e-05"], kl["mb2048_lr0.00015"]
    out = {}
    for arm in ("mb8192_lr0.00015", "mb16384_lr0.00021"):
        x = [k / r for k, r in zip(kl[arm], ref)]
        out[arm] = {"ratios": [round(v, 3) for v in x], "pass": len(x) == seeds and
                    all(SETTLE_RULE["low"] <= v <= SETTLE_RULE["high"] for v in x) and sum(kl[arm]) < sum(worse)}
    return out


def settle(a):
    """step's comparison as it is in a long run: Adam's averages of the gradient and its square first settle on the arm's
    own batch size, at rate 0 so that the weights stay the start's (a.settle passes of about 98% of their weight; the
    larger batch's averages are smaller, so its steps grow). Then one update of 2 epochs with Adam's usual settings."""
    import copy
    import torch
    fresh, _, judge, learn, sizes = one_update(a)
    arms = ((2048, 7.5e-5), (2048, 1.5e-4), (8192, 1.5e-4), (16384, 2.1e-4))
    done, kl, state = {**sizes, "rule": SETTLE_RULE, "start": judge(fresh())}, {}, {}
    for mb in (2048, 8192, 16384):
        m = fresh()
        w0 = copy.deepcopy(m.state_dict())
        opt = torch.optim.Adam(m.parameters(), lr=0.0, betas=(0.9, 0.98), eps=1e-5)
        per = -(-sizes["train_rows"] // mb)
        learn(m, opt, mb, max(1, math.ceil(a.settle / per)), 100, target_kl=1e9)
        assert all(torch.equal(w0[k], v) for k, v in m.state_dict().items()), "the weights moved while settling"
        state[mb] = copy.deepcopy(opt.state_dict())
        done[f"root_mean_square_{mb}"] = float(torch.cat([x["exp_avg_sq"].flatten() for x in opt.state.values()]).sqrt().mean())
        print(json.dumps({"settled": mb, "steps": int(next(iter(opt.state.values()))["step"]), "root": done[f"root_mean_square_{mb}"]}), flush=True)
    for seed in range(SETTLE_RULE["seeds"]):
        for mb, lr in arms:
            m = fresh()
            opt = torch.optim.Adam(m.parameters(), lr=lr, eps=1e-5)
            opt.load_state_dict(copy.deepcopy(state[mb]))
            for g in opt.param_groups:
                g["lr"], g["betas"] = lr, (0.9, 0.999)
            for x in opt.state.values():
                x["step"].fill_(100_000)   # settled: no start-up correction
            learn(m, opt, mb, 2, seed)
            r = judge(m)
            kl.setdefault(f"mb{mb}_lr{lr}", []).append(r["kl"])
            done[f"mb{mb}_lr{lr}_s{seed}"] = r
            print(json.dumps({f"mb{mb}_lr{lr}_s{seed}": r}), flush=True)
    done["verdict"] = settle_verdict(kl)
    done["pass"] = done["verdict"]["mb8192_lr0.00015"]["pass"]
    write(Path(a.out), done)
    print("[206] settled steps:", json.dumps({k: done[k] for k in ("pass", "verdict")}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "step", "settle"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--init", required=True)
    ap.add_argument("--batch")
    ap.add_argument("--settle", type=int, default=200, help="settle: steps at rate 0 before the update")
    ap.add_argument("--configs", type=int, default=len(CONFIGS), help="run: how many of CONFIGS the speed check may try")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--goal", type=int, default=4_000_000)
    ap.add_argument("--target", type=float, default=250_000, help="games an hour")
    ap.add_argument("--hours", type=float, default=24, help="save and stop after this long")
    ap.add_argument("--check-min", type=float, default=30)
    ap.add_argument("--gate", type=int, default=2_000_000, help="0: no gate")
    ap.add_argument("--gate-min", type=float, default=0.51)
    ap.add_argument("--gate-pairs", type=int, default=20_000)
    ap.add_argument("--games", type=int, default=2000, help="per update")
    ap.add_argument("--play-threads", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--seed", type=int, default=22060)
    ap.add_argument("--poll", type=float, default=5)
    a = ap.parse_args()
    if a.mode == "step":
        return step(a)
    if a.mode == "settle":
        return settle(a)
    r = Run(a)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        sys.exit(r.main())
    except Exception as ex:
        r.state(phase="failed", why=repr(ex)[:500])
        raise


if __name__ == "__main__":
    main()
