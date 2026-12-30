#!/usr/bin/env python3
"""Exp 332, on the Colab machine (started by organic/cloud/colab_332.py from the bundle's mtg-rl folder): the learner with
far fewer GPU operations started one by one, in the real training update with 325's recipe.

First check_332.py on this GPU: with --compile --few-ops, real rows of both sets give the ordinary learner's gradients, also when
the row buffers are filled a second time and recorded graphs are replayed. If they don't, nothing is trained; without a passed
check nothing is trained either. `plain` has its own check, after the main comparison's four runs. Last, if there is time, the
same for `now`, which counts what it starts on the GPU, to set beside few's count.
Arms, 9 updates a run, the first two left out:
  now    today's fastest setup: 325's, and 331's --rounds 16
  few    + --few-ops --sync-depth 2
  plain  few without --sdpa: matrix attention written out, so the compiler can merge its steps
Everything lands in OUT: profile.json (numbers and `verdict`), one folder a part. MINUTES, ONLY, SMALL, DEVICE as in run_325.py.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean

os.environ["OUT_DIR"] = os.environ.get("OUT_DIR", "organic/runs/332-colab/out")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_331 as b  # noqa: E402

r = b.r
ROUNDS = os.environ.get("ROUNDS_332", "16")   # self-play rounds a call (331, kept on the L4), the same in every arm
FEW = ["--few-ops", "--sync-depth", "2"]
ARMS = {"now": ([], []), "few": (FEW, []), "plain": (FEW, ["--sdpa"])}   # flags added, flags taken out
_command = b._command


def say(*a):
    print(f"[332 {time.strftime('%H:%M:%S')}]", *a, flush=True)


r.say = b.say = say


def check(a):
    """Passed if check_332.py wrote that it did: it writes before it counts, so a profiler that dies there doesn't fail the check."""
    res = r.OUT / f"check-{a}.json"
    res.unlink(missing_ok=True)
    env = r.base_env(**r.JOINT, **r.FAST, CHECK_POOLS=f"{r.MH3} {r.FDN}", CHECK_GAMES="20" if r.SMALL else "300", CHECK_DEVICE=r.DEVICE,
                     CHECK_REUSE="0" if a == "few" else "1", **({"CHECK_MINIBATCH": "1024"} if r.SMALL else {}))
    with open(r.OUT / f"check-{a}.log", "w") as f:
        code = subprocess.run([r.PY, "organic/cloud/check_332.py", a, str(r.NET_DIR / "k2.pt"), str(res)], env=env,
                              stdout=f, stderr=subprocess.STDOUT, timeout=420).returncode
    got = json.loads(res.read_text()) if res.exists() else {}
    if not got.get("ok"):
        raise RuntimeError(f"gradient check of {a} failed (exit {code}): {r.tail(r.OUT / f'check-{a}.log')}")
    return {**got, "exit": code}


def passed(parts, a):
    return parts.get(f"check-{a}", {}).get("ok") is True


def train(name, a):
    add, drop = ARMS[a]
    r.command = lambda *x: [w for w in _command(*x) if w not in drop] + [*(add if r.DEVICE != "cpu" or r.SMALL else []), "--rounds", ROUNDS]
    if r.DEVICE == "cpu":   # rehearsal: --compile is left out by run_325's command there
        inner = r.command
        r.command = lambda *x: [*inner(*x), "--compile", "--fused-adam"]
    res = r.trainer(name, 4 if r.SMALL else 9)
    logged = r.rows_of(r.OUT / name / "run/log.jsonl")[2:]
    res.update({x: mean(u[x] for u in logged) for x in ("entropy", "v_loss", "kl", "clip")}, arm=a)
    res["compile"] = logged[-1]["compile"]
    res["update_each"] = [round(u["train_s"] + u["wait_s"], 3) for u in logged]
    res["grown_each"] = [u["compile"].get("grown", 0) for u in r.rows_of(r.OUT / name / "run/log.jsonl")]
    # a row buffer replaced by a larger one has every graph recorded again: such a run says nothing about speed
    res["slowed"] = res["grown_each"][-1] != res["grown_each"][1]
    if bool(res["compile"].get("few_ops")) != (a != "now"):
        raise RuntimeError(f"arm {a} ran the wrong learner: {res['compile']}")
    return res


def verdict(parts):
    """Each arm against `now`, means over runs. Kept if the arm's own check passed, learning is at least 1.05x as fast, the whole
    update no slower, and rows, entropy and value loss are within 5%; judged only with two runs on both sides, none of them slowed
    by recording again. The numbers are given either way."""
    runs = {}
    for name, p in parts.items():
        if name.startswith("train-") and "error" not in p:
            runs.setdefault(p["arm"], []).append(p)
    avg = lambda a, x: mean(p[x] for p in runs[a])   # noqa: E731
    res = {"check": {a: passed(parts, a) for a in ARMS}, "launches": {a: parts.get(f"check-{a}", {}).get("launches") for a in ARMS},
           "learning_s": {a: [p["train_s"] for p in v] for a, v in runs.items()},
           "update_s": {a: [p["update_s"] for p in v] for a, v in runs.items()}}
    for a in runs:
        if a != "now" and "now" in runs:
            off = {x: round(avg(a, x) / avg("now", x) - 1, 4) for x in ("rows", "entropy", "v_loss", "kl", "clip")}
            learn, whole = avg("now", "train_s") / avg(a, "train_s"), avg("now", "update_s") / avg(a, "update_s")
            res[a] = {"learning_times_as_fast": round(learn, 3), "update_times_as_fast": round(whole, 3), "differs_by": off,
                      "runs": len(runs[a]), "runs_now": len(runs["now"])}
            res[a]["keep"] = ("not judged: one run is not enough" if min(len(runs[a]), len(runs["now"])) < 2 else
                              "not judged: a row buffer grew while timing" if any(p.get("slowed") for p in runs[a]) else
                              res["check"][a] and learn >= 1.05 and whole >= 1
                              and all(abs(off[x]) <= 0.05 for x in ("rows", "entropy", "v_loss")))
    return res


def main():
    deadline = time.time() + 60 * (float(os.environ.get("MINUTES", "27")) - 1.5)
    r.OUT.mkdir(parents=True, exist_ok=True)
    out = {"machine": r.machine(), "arms": ARMS, "rounds": ROUNDS, "parts": {}, "done": [], "skipped": [], "skipped_repeats": [], "unchecked": [], "failed": 0}
    r.save(out)
    run = lambda a, i, need: (f"train-{a}_{i}", need, lambda: train(f"train-{a}_{i}", a))   # noqa: E731
    look = lambda a: (f"check-{a}", 3.5, lambda: check(a))   # noqa: E731
    # the main comparison first and whole; a part with + is a loss if left out, not a failure
    plan = [("setup", 1.0, b.setup), look("few"), run("now", 1, 4.2), run("few", 1, 4.2), run("few", 2, 3.2), run("now", 2, 3.2),
            *[("+" + n, need, f) for n, need, f in (look("plain"), run("plain", 1, 4.2), run("plain", 2, 3.2), look("now"))]]
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    for name, need, f in plan:
        extra, name = name.startswith("+"), name.lstrip("+")
        if only and name not in only:
            continue
        if name.startswith("train-") and not (passed(out["parts"], "few") and (passed(out["parts"], "plain") or "plain" not in name)):
            out["unchecked"].append(name)   # no training, and so no speed, without a passed check
            continue
        if deadline - time.time() < 60 * need * float(os.environ.get("NEED_SCALE", "1")):
            out["skipped_repeats" if extra else "skipped"].append(name)
            continue
        say(name)
        t, broken = time.time(), False
        try:
            res = f()
            if isinstance(res, dict):
                out["parts"][name] = res
                say(name, json.dumps({k: res[k] for k in ("update_s", "train_s", "wait_s", "launches") if k in res}))
        except Exception as ex:   # noqa: BLE001 - the other parts are still worth having
            out["parts"][name] = {"error": f"{type(ex).__name__}: {str(ex)[-2500:]}"}
            out["failed"] += 1
            broken = name in ("setup", "check-few")
            say(name, out["parts"][name]["error"])
        out["done"].append({"name": name, "seconds": round(time.time() - t, 1)})
        out["verdict"] = verdict(out["parts"])
        r.save(out)
        if broken:
            break
    say(json.dumps(out.get("verdict")))
    r.save(out, "done")


if __name__ == "__main__":
    main()
