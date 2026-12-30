#!/usr/bin/env python3
"""Exp 368 stage C: one Kaggle T4 session that times the training speed-ups. From the unpacked package's mtg-rl folder (pack_t4_368.py).

Trainer arms, 355's settings as its dress rehearsal ran them, 2,000 games an update, UPDATES updates each, the last ones counted:
  base      today
  answers   + --card-answers on the second T4 if there is one, 3 + 1 collectors of about 64 games
  learner   answers + --few-ops --sync-depth 1 --idle-wait --pad-step 8
  half      learner + --amp float16
  base2     base again: how much the machine drifts
  picked    half + --pick-rows 0.33 --pick-cap 20 (timing only: it changes what is learned)
Before them, both at once on the two cards (one after the other on a single card):
  same      does --amp float16 --pad-step 8 --few-ops learn the same as base? The same recorded moves (exp 369's), then how far the two
            networks' move odds are apart on held-out games, beside two yardsticks: base again, and base with another shuffle
  check     the engine's own network plays, the card answers the same questions: how many moves would differ
No network is kept. result.json is rewritten after every part. MINUTES: all of it; a part that no longer fits is left out.
DEVICE=cpu SMALL=1: a rehearsal.
  --learn NAME DEVICE | --kl | --check DEVICE: the parts themselves, each in its own process"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = Path(os.environ.get("OUT", "/kaggle/working/368"))
CPU, SMALL = os.environ.get("DEVICE") == "cpu", os.environ.get("SMALL") == "1"
CARD = "cpu" if CPU else "cuda"
IN369 = ROOT / "in369"
START = ROOT / "nets/start.pt"
UPDATES, SETTLE = (3, 1) if SMALL else (6, 3)     # the first compiles; the next two still work off the games it left over
ANSWERS = ["--card-answers", "--answer-device", "auto", "--collectors", "3", "--collectors2", "1"]
LEARNER = ["--few-ops", "--sync-depth", "1", "--idle-wait", "--pad-step", "8"]
HALF = ["--amp", "float16"]
ARMS = {"base": [], "answers": ANSWERS, "learner": ANSWERS + LEARNER, "half": ANSWERS + LEARNER + HALF,
        "base2": [], "picked": ANSWERS + LEARNER + HALF + ["--pick-rows", "0.33", "--pick-cap", "20"]}   # picked last: the first to go if time runs out
NEED = {"base": 6, "answers": 5.5, "learner": 6.5, "half": 6.5, "picked": 5, "base2": 5}   # minutes; my estimates from 335's and 355's logs
MOST = 5 if CPU else 1.6   # a part is stopped at this many times its need


def say(*a):
    print(f"[368 {time.strftime('%H:%M:%S', time.gmtime())}]", *a, flush=True)


def cards():
    if CPU:
        return 0
    r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True)
    return r.stdout.count("GPU ")


def run(cmd, log, limit, env=None):
    with open(log, "w") as f:
        try:
            return subprocess.run([str(x) for x in cmd], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=limit, env=env).returncode
        except subprocess.TimeoutExpired:
            return "too long"


def tail(p, n=1500):
    return Path(p).read_text(errors="replace")[-n:] if Path(p).exists() else ""


# ---- one trainer arm

def command(arm):
    d = OUT / arm
    games, slots, mb = ("40", "32", "1024") if SMALL else ("2000", "256", "8192")
    return [sys.executable, "organic/train_a4.py", "--run", d / "run", "--init", START, "--init-go", START.with_suffix(".orgw"),
            "--deck-pool", "decks/mh3/pool.tsv", "--deck-pool2", "decks/fdn/pool.tsv", "--share2", "0.3", "--games", games, "--slots", slots,
            "--seed", "355000", "--lr", "0.00015", "--epochs", "2", "--minibatch", mb, "--vf", "1.0", "--ent", "0.01", "--lam", "0.95",
            "--len-chunks", "8", "--lean-rows", "--fast-gather", "2", "--chunk-backward", "--data-device", "--fused-adam", "--nb-copies",
            "--sdpa", "--embed-select", "--compile", "--rounds", "16", "--all-options", "--keep-hand", "--threads", "2",
            "--play-nice", "0" if CPU else "19", "--train-device", CARD, "--eval-device", "cpu", "--eval-threads", "1",
            "--eval-every", "1000", "--eval-pairs", "1", "--plateau", "1000000", "--updates", str(UPDATES), "--hours", "1", "--cpu-hours", "20", *ARMS[arm]]


def watch_cards(path, halt):
    """Each card's busy share and memory every second."""
    with open(path, "w") as f:
        p = subprocess.Popen(["nvidia-smi", "--query-gpu=timestamp,index,utilization.gpu,memory.used", "--format=csv,noheader,nounits", "-l", "1"], stdout=f)
        halt.wait()
        p.kill()
        p.wait()


def train(arm, limit):
    d = OUT / arm
    d.mkdir(parents=True)
    halt, th = threading.Event(), None
    if cards():
        th = threading.Thread(target=watch_cards, args=(d / "smi.csv", halt), daemon=True)
        th.start()
    code = run(command(arm), d / "trainer.log", limit)
    halt.set()
    if th:
        th.join(5)
    log = d / "run/log.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    for p in (d / "run").rglob("*"):   # the networks stay behind
        if p.suffix in (".pt", ".orgw"):
            p.unlink()
    if code or len(rows) != UPDATES:
        done = [{k: x.get(k) for k in ("wall_h", "cpu_h", "games", "rows", "train_s", "wait_s")} for x in rows]
        raise RuntimeError(f"{tail(d / 'trainer.log', 900)}\n{arm}: exit {code}, finished updates {json.dumps(done)}")
    kept, before = rows[SETTLE:], rows[SETTLE - 1]
    wall = 3600 * (rows[-1]["wall_h"] - before["wall_h"])
    games = rows[-1]["games"] - before["games"]
    res = {"update_s": wall / len(kept), "games_an_hour": round(3600 * games / wall), "cpu_s": 3600 * (rows[-1]["cpu_h"] - before["cpu_h"]) / len(kept),
           "first_update_s": 3600 * rows[0]["wall_h"], **{k: mean(x[k] for x in kept) for k in ("train_s", "wait_s", "gather_s", "rows", "entropy", "v_loss", "kl")},
           "learner_cpu_s": mean(x["sched"]["learner_cpu_s"] for x in kept if x.get("sched")) if any(x.get("sched") for x in kept) else None,
           "compile": rows[-1]["compile"], "compiled_while_timed": sum(x["compile"]["graphs"] for x in kept), "eager": sum(x["compile"]["eager"] for x in kept),
           "answers": rows[-1].get("answers"), "pick": rows[-1].get("pick")}
    res["s_a_1000_rows"] = 1000 * res["update_s"] / res["rows"]
    return res


# ---- the same recorded moves, learned two ways

LEARN = {"base": {}, "half": {"amp": "float16", "pad_step": 8, "few_ops": True, "sync_depth": 1, "idle_wait": True}}


def learner(dev):
    import pickle
    import numpy as np
    sys.path.insert(0, str(ROOT / "organic"))
    import torch216
    torch216.use()   # before anything imports torch
    import env  # noqa: F401 - cores.py may restart this script
    import torch
    import learner_opts
    from model import Model, ModelConfig
    from rollout import Batch
    kept = pickle.loads((IN369 / "spec.pkl").read_bytes())
    ck = torch.load(IN369 / "start.pt", map_location="cpu", weights_only=False)

    def batch(name, n):
        z = np.load(IN369 / name)
        d = {k: z[k] for k in z.files}
        adv, ret = d.pop("_adv", None), d.pop("_ret", None)
        b = Batch(d)
        if n and n < b.n:
            keep = np.arange(b.n) < n
            b, adv, ret = b.select(keep), None if adv is None else adv[keep], None if ret is None else ret[keep]
        return b, adv, ret

    def model():
        m = Model(kept["spec"], kept["tables"], ModelConfig(**ck["cfg"])).to(dev)
        m.load_state_dict(ck["state"])
        return m
    return torch, np, learner_opts, kept, ck, batch, model


def learn(name, dev):
    """Updates with seeds 1, 1 again and 2 from the same start: times, and the weights each one ends with."""
    import argparse
    torch, np, learner_opts, kept, ck, batch, model = learner(dev)
    import train_a4
    learner_opts.patch_nb_copies()
    learner_opts.patch_sdpa()
    learner_opts.patch_embed_select(padding=name == "half")
    torch.set_num_threads(2)
    b, adv, ret = batch("rows.npz", 3000 if SMALL else 0)
    args = argparse.Namespace(**{**kept["args"], "lr": 1.5e-4, "target_kl": 1e9, "compile": True, "few_ops": False, "sync_depth": 0, "data_device": True,
                                 "chunk_backward": True, "minibatch": 1024 if SMALL else 8192, "len_chunks": 8, "epochs": 2, "vf": 1.0,
                                 "train_device": dev, "pick_rows": 0.0, "pick_cap": 0.0, **LEARN[name]})
    m = model()
    opt = torch.optim.Adam(m.parameters(), lr=args.lr, eps=1e-5, fused=True)
    learner_opts.load_opt_state(opt, ck["extra"]["opt"])
    for g in opt.param_groups:
        g["lr"] = args.lr
    w0 = [p.detach().clone() for p in m.parameters()]
    o0 = [{k: v.clone() for k, v in opt.state.get(p, {}).items()} for p in m.parameters()]
    runs = []
    for i, seed in enumerate((1,) if SMALL else (1, 1, 2)):
        with torch.no_grad():   # in place: recorded graphs hold the addresses
            for p, w, s in zip(m.parameters(), w0, o0):
                p.copy_(w)
                for k, v in s.items():
                    opt.state[p][k].copy_(v)
                if not s:
                    opt.state.pop(p, None)
        np.random.seed(seed)
        torch.manual_seed(seed)
        t = time.perf_counter()
        st = train_a4.update(m, None, None, opt, b, adv, ret, None, args, dev)
        runs.append({"seed": seed, "s": round(time.perf_counter() - t, 2), **{k: st[k] for k in ("pi_loss", "v_loss", "entropy", "kl", "clip", "compile")}})
        torch.save({n: p.detach().cpu() for n, p in m.named_parameters()}, OUT / f"w-{name}-{i}.pt")
        (OUT / f"learn-{name}.json").write_text(json.dumps({"rows": b.n, "device": dev, "runs": runs}))


def kl():
    """How far each learned network's move odds are from base's first, on held-out moves with a choice."""
    dev = "cpu" if CPU else "cuda:0"
    torch, np, _, _, _, batch, model = learner(dev)
    held, _, _ = batch("held.npz", 2000 if SMALL else 0)
    rows = np.flatnonzero(held.a["nopt"] > 1)
    m = model().eval()

    def odds(f):
        if f is not None:
            with torch.no_grad():
                w = torch.load(f, map_location=dev, weights_only=True)
                for n, p in m.named_parameters():
                    p.copy_(w[n])
        got = []
        with torch.inference_mode():
            m.set_cache()
            for i in range(0, len(rows), 2048):
                lg, v = m(held.tensors(rows[i:i + 2048], dev))
                ok = torch.isfinite(lg)
                got.append((torch.log_softmax(lg.float(), -1).masked_fill(~ok, 0), v.float(), ok))
        return got

    def far(a, b):
        k = top = sq = n = 0.0
        for (p, v, ok), (q, w, _) in zip(a, b):
            k += float((p.exp() * ok * (p - q)).sum())
            top += float((p.masked_fill(~ok, -1e9).argmax(1) != q.masked_fill(~ok, -1e9).argmax(1)).sum())
            sq += float(((v - w) ** 2).sum())
            n += len(v)
        return {"kl": k / n, "other_top_move": top / n, "value_rms": (sq / n) ** 0.5}
    start = odds(None)
    first = odds(OUT / "w-base-0.pt")
    names = {"base again": "base-1", "base, other shuffle": "base-2", "half": "half-0", "half again": "half-1", "half, other shuffle": "half-2"}
    out = {"positions": int(len(rows)), "start": far(first, start),
           **{k: far(first, odds(OUT / f"w-{f}.pt")) for k, f in names.items() if (OUT / f"w-{f}.pt").exists()}}
    (OUT / "kl.json").write_text(json.dumps(out))


def check(dev):
    """The engine's network plays; the card's answers to the same questions are compared with it, in batches as training makes them."""
    sys.path.insert(0, str(ROOT / "organic"))
    import torch216
    torch216.use()
    from env import OPP_SELF, Env
    import card_rows
    import gpu_answers
    from model import load
    sets = [[ROOT / f"decks/{s}/decks/{ln.split(chr(9))[0]}.json" for ln in (ROOT / f"decks/{s}/pool.tsv").read_text().splitlines()[1:]
             if ln.split("\t")[1] == "train"][::7] for s in ("mh3", "fdn")]
    decks = [d for pair in zip(*sets) for d in pair]   # MH3 and Foundations in turn
    probe = card_rows.probe()
    net = load(START, probe.spec, probe.cards(), dev).eval()
    probe.close()
    n = 40 if SMALL else 600
    deals = [(i % len(decks), (i * 7 + 2) % len(decks), 1000 + i, -1) for i in range(n)]   # -1: one network on both seats
    extra = {"search": True, "record": True, "deal_rng": True, "split_seats": False, "all_options": True, "opp_all_options": True, "keep_hand": [True, True],
             "go_net": [str(START.with_suffix(".orgw"))] * 2, "ask_check": True}
    e = Env(decks, batch=min(256, n), seed=1, opp=OPP_SELF, deals=deals, mulligans=2, max_decisions=4000, extra=extra)
    e.bind_search()
    e.bind_record()
    e.bind_record_act()
    e.bind_ask()
    e.search_reset()
    who, t = gpu_answers.Answerer(net, dev), time.time()
    gpu_answers.play(e, who, lambda rows, ends: None, min(256, n) // 2)
    (OUT / "check.json").write_text(json.dumps({"device": dev, "s": round(time.time() - t, 1), "answers": who.timing(),
                                                **{k: v for k, v in e.stats().items() if k.startswith("Ask") or k == "BadDeals"}}))


# ---- the session

def main():
    t0, end = time.time(), time.time() + 60 * float(os.environ.get("MINUTES", "52"))
    OUT.mkdir(parents=True)
    n = cards()
    out = {"cards": n, "smi": "" if CPU else subprocess.run(["nvidia-smi"], capture_output=True, text=True).stdout, "cpus": os.cpu_count(), "parts": {}, "left_out": []}

    def save():
        out["minutes"] = round((time.time() - t0) / 60, 1)
        b = [out["parts"][a]["s_a_1000_rows"] for a in ("base", "base2") if "s_a_1000_rows" in out["parts"].get(a, {})]
        if b:   # per move: the arms' games differ a little in length
            out["times_as_fast_as_base"] = {a: round(mean(b) / p["s_a_1000_rows"], 3) for a, p in out["parts"].items() if "s_a_1000_rows" in p}
        (OUT / "result.tmp").write_text(json.dumps(out, indent=1, default=str))
        (OUT / "result.tmp").rename(OUT / "result.json")

    me, py = Path(__file__).resolve(), sys.executable
    if not CPU:   # once, before two processes want it
        code = run([py, "-c", "import sys; sys.path.insert(0, 'organic'); import torch216; torch216.use(); import torch; print(torch.__version__)"],
                   OUT / "torch.log", 480)
        out["torch"] = tail(OUT / "torch.log", 300).strip()
        say("torch:", code, out["torch"])
        if code or not any(x.startswith("2.16") for x in out["torch"].splitlines()):
            save()
            raise SystemExit("PyTorch 2.16 did not install: nothing timed, so no more hours are spent")
    dev, use = "cpu" if CPU else "cuda:0", [0, 1 if n > 1 else 0]
    codes = {}

    def go(name, card, *cmd):   # sees only its own card, as cuda:0: events and streams belong to the current device
        codes[name] = run([py, me, *cmd], OUT / f"{name}.log", 540, {**os.environ, "CUDA_VISIBLE_DEVICES": str(card)})
    ths = [threading.Thread(target=go, args=(f"learn-{a}", c, "--learn", a, dev)) for a, c in zip(LEARN, use)]
    for th in ths:
        th.start()
        if n < 2:   # one after the other
            th.join()
    for th in ths:
        th.join()
    go("kl", 0, "--kl")
    go("check", use[1], "--check", dev)
    for f in ("learn-base", "learn-half", "kl", "check"):
        out["parts"][f] = json.loads((OUT / f"{f}.json").read_text()) if (OUT / f"{f}.json").exists() else {}
        if codes[f] or not out["parts"][f]:
            out["parts"][f]["error"] = f"{codes[f]}: {tail(OUT / f'{f}.log')}"
        say(f, json.dumps(out["parts"][f])[:900])
    for p in OUT.glob("w-*.pt"):
        p.unlink()
    save()
    for arm in ARMS:
        left = (end - time.time()) / 60
        if left < NEED[arm]:
            out["left_out"].append(arm)
            continue
        try:
            out["parts"][arm] = train(arm, 60 * min(left, MOST * NEED[arm]))
        except Exception as ex:   # noqa: BLE001 - the other arms are still worth having
            out["parts"][arm] = {"error": str(ex)[-1500:]}
        say(arm, json.dumps(out["parts"][arm], default=str)[:900])
        save()
    save()
    say("done", out["minutes"], "minutes;", json.dumps(out.get("times_as_fast_as_base")), "left out:", out["left_out"])


if __name__ == "__main__":
    a = sys.argv[1:]
    {"--learn": learn, "--kl": kl, "--check": check}[a[0]](*a[1:]) if a else main()
