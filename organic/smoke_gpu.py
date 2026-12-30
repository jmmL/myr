#!/usr/bin/env python3
"""The two-update test before a long GPU run: the run's own start, engine and trainer settings for two updates, on the machine and PyTorch
that the run will use. Needed before any CUDA run of more than 2 hours that has a new save format, a converted optimizer state or new speed
switches (experiments/PROTOCOL.md). A few minutes; it learns nothing that is kept.

  python organic/smoke_gpu.py run OUT [--grad now|few|plain] -- TRAIN_A4_ARGS      the command line of the run, --run and all
  python organic/smoke_gpu.py covers OUT/smoke.json -- TRAIN_A4_ARGS              exit 0 if that test passed and was of this very run

What must hold:
  start      the start's optimizer state is there (--fresh-opt: a start that has none on purpose), and every number in it is finite
  training   both updates ran, with finite losses and weights, and moves stayed near the ones played (kl)
  optimizer  every parameter's step count went on from the start's by the same number of steps; new parameters began at 0
  steps      no weight went faster than --max-pace times the step size a step, on average over each part (Adam's normal pace is under 1). A rough
             mark: over 100 steps or more a lost state hardly shows here, so `start` looks for one itself. Parts without a state at the start may, and are listed as new
  speed      with --compile: few rows went the ordinary way, and the second update compiled fewer new graphs than the first (none, unless it chose its shapes again)
  save       the last save loads into a new network and optimizer, bit for bit
  gradient   --grad ARM: cloud/check_332.py ARM on the same start and deck pools: the fast step's gradient is the ordinary one's
OUT/smoke.json has the answer and what it was asked of: hashes of the start and the engine, PyTorch, the GPU, the trainer's code and flags.
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FREE = {"--run": 1, "--seed": 1, "--updates": 1, "--hours": 1, "--cpu-hours": 1, "--eval-every": 1, "--eval-pairs": 1, "--eval-seed": 1,
        "--ckpt-tail": 1, "--init": 1, "--init-go": 1, "--plateau": 1, "--plateau-window": 1, "--plateau-delta": 1,
        "--deck-pool": 1, "--deck-pool2": 1}   # what may differ between the test and the run (the start is compared by its hash)
CODE = ("train_a4.py", "compiled_learner.py", "few_ops.py", "learner_opts.py", "model.py", "rollout.py", "board_327.py")
FINITE = ("pi_loss", "v_loss", "entropy", "kl")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def split_flags(argv):
    """[(flag, [values])] of a trainer's command line."""
    out = []
    for x in argv:
        if x.startswith("--"):
            name, eq, value = x.partition("=")
            out.append((name, [value] if eq else []))
        elif not out:
            raise SystemExit(f"[smoke] {x!r} is not one of the trainer's switches")
        else:
            out[-1][1].append(x)
    return out


def value(flags, name, default=None):
    found = [v for n, v in flags if n == name]
    return found[-1][0] if found and found[-1] else default


def key(argv):
    """What the test was of. A run that differs in any of it is another run."""
    import torch
    flags = split_flags(argv)
    lib = os.environ.get("ORGANIC_LIB")
    lib = Path(lib) if lib else next((p for p in (HERE / "liborganic.so", HERE / "liborganic.dylib") if p.exists()), None)
    return {"start": sha(value(flags, "--init")), "engine": sha(lib) if lib else "none", "torch": torch.__version__,
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none",
            "code": hashlib.sha256("".join(sha(HERE / c) for c in CODE).encode()).hexdigest(),
            "flags": sorted(" ".join([n, *v]) for n, v in flags if n not in FREE),
            "env": {k: os.environ[k] for k in ("ORGANIC_SET", "ORGANIC_PLCTR", "ORGANIC_INPUTS3") if k in os.environ}}


def with_flags(argv, new):
    """The command line with these switches in place of its own."""
    keep = [x for n, v in split_flags(argv) if n not in new for x in (n, *v)]
    return keep + [x for n, v in new.items() for x in (n, str(v))]


def opt_state(ck):
    return ((ck.get("extra") or {}).get("opt") or {}).get("state") or {}


def judge(rows, start, end, lr, order, max_pace=2.0, max_kl=0.06, fresh_opt=False, compiled=False):
    """{check: {"ok": bool, ...}} from the trainer's two log rows and the saves before and after."""
    import torch
    out = {}
    s0, s1 = opt_state(start), opt_state(end)
    finite = lambda st: all(torch.isfinite(v).all() for x in st.values() for v in x.values() if torch.is_tensor(v))   # noqa: E731
    had = [k for k in order if k in start["state"]]   # an optimizer numbers its own network's parameters in order
    state = {had[i]: x for i, x in s0.items() if i < len(had)}
    wrong = [k for k, x in state.items() if x["exp_avg_sq"].shape != start["state"][k].shape]
    empty = [k for k, x in state.items() if int(x["step"]) > 0 and not x["exp_avg_sq"].any()]   # a few parts may never have had a gradient
    out["start"] = {"ok": bool(s0 or fresh_opt) and len(state) == len(s0) and not wrong and len(empty) <= 0.1 * len(s0) and finite(s0) and all(torch.isfinite(v).all() for v in start["state"].values() if v.is_floating_point()),
                    "with_state": len(s0), "parameters": len(s1), "wrong_shape": wrong, "empty": empty}
    bad = [k for r in rows for k in FINITE if not math.isfinite(float(r.get(k, math.nan)))]
    broken = [k for k, v in end["state"].items() if v.is_floating_point() and not torch.isfinite(v).all()]
    kl = [round(float(r.get("kl", math.nan)), 5) for r in rows]
    out["training"] = {"ok": len(rows) == 2 and not bad and not broken and max(kl, default=math.inf) <= max_kl, "updates": len(rows), "not_finite": bad + broken, "kl": kl}
    steps = {i: int(x["step"]) - (int(s0[i]["step"]) if i in s0 else 0) for i, x in s1.items()}
    took = sorted(set(steps.values()))
    out["optimizer"] = {"ok": len(took) == 1 and took[0] > 0 and finite(s1) and set(s0) <= set(s1), "steps_taken": took[:6], "new_parameters": len(set(s1) - set(s0))}
    pace, new = {}, []
    for k in (k for k in order if k in end["state"]):
        v, w = end["state"][k].float(), start["state"].get(k)
        if w is None or w.shape != v.shape or k not in state:
            new.append(k)
        elif took and took[0] > 0:
            pace[k] = float((v - w.float()).square().mean().sqrt()) / (lr * took[0])
    most = sorted(pace.items(), key=lambda x: -x[1])[:3]
    out["steps"] = {"ok": 0 < most[0][1] <= max_pace if pace else bool(new), "fastest": {k: round(x, 3) for k, x in most}, "new": new}
    if compiled:
        c = [r.get("compile") or {} for r in rows]
        n = [(x.get("compiled", 0), x.get("eager", 0), x.get("graphs", 0)) for x in c]
        out["speed"] = {"ok": len(n) == 2 and n[1][0] > 0 and n[1][1] <= 0.1 * n[1][0] and n[1][2] < max(1, n[0][2]), "compiled_eager_graphs": n}
    return out


def parameters(path):
    """The names of the network's parameters, in the optimizer's order."""
    import card_rows
    from model import load
    env = card_rows.probe()
    return [k for k, _ in load(str(path), env.spec, env.cards()).named_parameters()]


def reload(path, device):
    """The save in a new network and a new optimizer gives back the same numbers."""
    import torch
    import learner_opts
    import card_rows
    from model import load
    env = card_rows.probe()
    model = load(str(path), env.spec, env.cards()).to(device)
    ck = torch.load(path, map_location="cpu", weights_only=False)
    opt = torch.optim.Adam(model.parameters(), lr=1e-4, eps=1e-5, fused=device != "cpu")
    learner_opts.load_opt_state(opt, ck["extra"]["opt"])
    back = opt.state_dict()["state"]
    weights = all(torch.equal(v.cpu(), ck["state"][k]) for k, v in model.state_dict().items() if k in ck["state"])
    same = all(torch.equal(back[i][k].cpu(), torch.as_tensor(v).cpu()) for i, x in opt_state(ck).items() for k, v in x.items())
    return {"ok": bool(weights and same and len(back) == len(list(model.parameters()))), "weights": weights, "optimizer": same}


def call(cmd, log, minutes, env=None):
    """The command's exit code, or that it ran out of time."""
    with open(log, "w") as f:
        try:
            return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=minutes * 60, env=env).returncode
        except subprocess.TimeoutExpired:
            return f"stopped after {minutes:g} minutes"


def run(a, argv):
    import torch
    out = Path(a.out)
    if (out / "smoke.json").exists() or (out / "run").exists():
        raise SystemExit(f"[smoke] {out} holds an earlier test: name a new folder")
    out.mkdir(parents=True, exist_ok=True)
    flags = split_flags(argv)
    what = key(argv)
    start = value(flags, "--init")
    # update 0's save comes from --eval-every, update 1's from --ckpt-tail; the small checks play a few games only
    cmd = [sys.executable, str(HERE / "train_a4.py"), *with_flags(argv, {"--run": out / "run", "--updates": 2, "--eval-every": 1, "--eval-pairs": 2,
                                                                       "--ckpt-tail": 2, "--hours": 1, "--plateau": 100000})]
    rc = call(cmd, out / "train.log", a.minutes)
    result = {"what": what, "command": argv, "checks": {}}
    last = out / "run/final.pt"
    if rc or not last.exists():
        result["checks"]["training"] = {"ok": False, "exit": rc, "log": (out / "train.log").read_text().splitlines()[-12:]}
    else:
        rows = [json.loads(x) for x in (out / "run/log.jsonl").read_text().splitlines() if x.startswith('{"update"')]
        both = [torch.load(p, map_location="cpu", weights_only=False) for p in (start, last)]
        dev = value(flags, "--train-device", "cpu")
        result["checks"] = judge(rows, *both, float(value(flags, "--lr", 3e-4)), parameters(last), a.max_pace, a.max_kl, a.fresh_opt, any(n == "--compile" for n, _ in flags))
        result["checks"]["save"] = reload(last, dev)
        result["seconds"] = {"games": [round(r["wait_s"], 1) for r in rows], "learning": [round(r["train_s"], 1) for r in rows]}
    if a.grad and all(c["ok"] for c in result["checks"].values()):
        pools = [p for p in (value(flags, "--deck-pool"), value(flags, "--deck-pool2")) if p]
        if value(flags, "--pools"):
            from train_a4 import read_pools
            pools = [p for _, p, _ in read_pools(value(flags, "--pools"))]
        env = {**os.environ, **({"CHECK_POOLS": " ".join(pools)} if pools else {}), "CHECK_GAMES": str(a.grad_games)}
        rc = call([sys.executable, str(HERE / "cloud/check_332.py"), a.grad, start, str(out / "grad.json")], out / "grad.log", a.minutes, env)
        result["checks"]["gradient"] = {"ok": rc == 0, "arm": a.grad, "exit": rc}
    result["ok"] = all(c["ok"] for c in result["checks"].values())
    (out / "smoke.json").write_text(json.dumps(result, indent=1))
    for name, c in result["checks"].items():
        print(f"[smoke] {'pass' if c['ok'] else 'FAIL'} {name}: {json.dumps({k: v for k, v in c.items() if k != 'ok'})[:600]}")
    print("[smoke] PASSED" if result["ok"] else "[smoke] FAILED", out / "smoke.json", flush=True)
    return 0 if result["ok"] else 1


def covers(record, argv):
    rec, now = json.loads(Path(record).read_text()), key(argv)
    other = [k for k in now if rec["what"].get(k) != now[k]]
    if not rec.get("ok"):
        print("[smoke] that test did not pass")
    elif other:
        print("[smoke] that test was of another run:", "; ".join(f"{k}: {rec['what'].get(k)} there, {now[k]} here" for k in other))
    else:
        print("[smoke] covered")
        return 0
    return 1


if __name__ == "__main__":
    mine, dash, rest = (sys.argv[1:], "", []) if "--" not in sys.argv else (sys.argv[1:sys.argv.index("--")], "--", sys.argv[sys.argv.index("--") + 1:])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=("run", "covers"))
    ap.add_argument("out", help="run: a new folder; covers: a smoke.json")
    ap.add_argument("--grad", choices=("now", "few", "plain"), help="also hold the fast step's gradient against the ordinary one's")
    ap.add_argument("--grad-games", type=int, default=600, help="games from each deck pool for it")
    ap.add_argument("--max-pace", type=float, default=2.0)
    ap.add_argument("--max-kl", type=float, default=0.06)
    ap.add_argument("--minutes", type=float, default=45, help="limit for each of the two parts")
    ap.add_argument("--fresh-opt", action="store_true")
    a = ap.parse_args(mine)
    if not dash:
        ap.error("the trainer's own switches go after --")
    if not value(split_flags(rest), "--init"):
        ap.error("the trainer's --init must be there")
    sys.path.insert(0, str(HERE))
    if a.do == "run":
        import env  # noqa: F401 - first: cores.py may restart this script to set the thread variables
    sys.exit(run(a, rest) if a.do == "run" else covers(a.out, rest))
