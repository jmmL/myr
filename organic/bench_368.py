"""Exp 368: where self-play's processor time goes, with the network inside the engine ("go") against the existing route
where Python answers each position ("py", engine time timed apart). Same network, same deals. Processor only.

  python3 organic/bench_368.py SRC MODE OUT NDEALS [ROUNDS]
    SRC     a checkout of this repo (its organic/ is imported)
    MODE    go | py | ask | check
            ask: the new route (stage B, Env.step_ask): Python answers the positions that wait, one question a decision; ROUNDS is how
            many positions must wait before a call returns (0: every game; the engine then does nothing while Python answers, so
            step_s is the engine alone). check: the same with the Go network playing and Python's answers compared with its
    OUT     a folder with start.pt, start.orgw and decks/{mh3,fdn}/pool.tsv (draw them with draw_decks.decks(list, "train", 400, 7, OUT/decks/<set>))
    NDEALS  games to deal (3,000 for the numbers in the report); ROUNDS: search_rounds per call in go mode (16 as training)

Environment of the report's runs (engine package unpacked in ./base): ORGANIC_LIB=base/libs/liborganic.so LD_LIBRARY_PATH=base/libs
GORGE_CARDS=base/cards ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_GONET=vec ORGANIC_LEANROW=1 ORGANIC_AVX512=1 CORES=4
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4. Add ORGANIC_PPROF for the engine's own profile. Prints one JSON line."""
import json, os, sys, time
from pathlib import Path
import numpy as np
SRC = Path(sys.argv[1]); mode = sys.argv[2]; OUT = Path(sys.argv[3]); NDEALS = int(sys.argv[4]); ROUNDS = int(sys.argv[5]) if len(sys.argv) > 5 else 1
sys.path.insert(0, str(SRC / "organic"))
import torch
from env import OPP_SELF, Env
import card_rows
from model import load, to_tensors

def pool(path):
    path = Path(path)
    return [path.parent / f"decks/{r.split(chr(9))[0]}.json" for r in path.read_text().splitlines()[1:] if r.split("\t")[1] == "train"]
mh3, fdn = pool(OUT / "decks/mh3/pool.tsv"), pool(OUT / "decks/fdn/pool.tsv")
files = [*mh3, *fdn]
rng = np.random.default_rng(1)
pairs = [(int(rng.integers(len(mh3))), int(rng.integers(len(mh3)))) if i < 0.7 * NDEALS else
         (len(mh3) + int(rng.integers(len(fdn))), len(mh3) + int(rng.integers(len(fdn)))) for i in range(NDEALS)]
deals = [(a, b, int(rng.integers(1, 2**60)), i % 2) for i, (a, b) in enumerate(pairs)]
extra = {"search": True, "record": True, "deal_rng": True, "split_seats": False, "all_options": True, "opp_all_options": True, "keep_hand": [True, True]}
net_pt, net_go = OUT / "start.pt", OUT / "start.orgw"
if mode in ("go", "check"):
    extra["go_net"] = [str(net_go)] * 2
if mode in ("ask", "check"):
    extra["ask_check" if mode == "check" else "ask"] = True
env = Env(files, batch=int(os.environ.get("BENCH_SLOTS", 256)), seed=1, opp=OPP_SELF, deals=deals, mulligans=2, max_decisions=4000, extra=extra)
env.bind_search(); env.bind_record(); env.bind_record_act()
if mode in ("ask", "check"):
    env.bind_ask()
res = {"mode": mode, "deals": NDEALS, "rounds": ROUNDS, "threads": os.environ.get("CORES")}
t0 = time.perf_counter(); c0 = time.process_time()
rows = steps = done = 0
t_step = t_fwd = t_prep = 0.0
if mode in ("ask", "check"):
    MIN = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    probe = card_rows.probe()
    mdl = load(net_pt, probe.spec, probe.cards()).eval()
    probe.close()
    torch.set_num_threads(int(os.environ.get("TORCH_THREADS", 4)))
    mdl.set_cache()  # the card vectors once, as acting does
    env.search_reset()
    asked = batches = 0
    while True:
        a = time.perf_counter()
        ob = env.step_ask(MIN)
        b = time.perf_counter()
        t_step += b - a
        if ob is None:
            break
        with torch.no_grad():
            lg, v = mdl({k: torch.from_numpy(x) for k, x in ob.items() if k != "model"})
        env.ask_answer(torch.nan_to_num(lg, neginf=-30.0).numpy(), v.numpy())
        t_fwd += time.perf_counter() - b
        asked += len(v); batches += 1
        if batches % 16 == 0:
            r, ends = env.take_ask()
            rows += 0 if r is None else len(r["game"]); done += len(ends[0])
    r, ends = env.take_ask()
    rows += 0 if r is None else len(r["game"]); done += len(ends[0])
    res.update(asked=asked, batches=batches, min_wait=MIN)
    steps = batches
elif mode == "go" and ROUNDS > 1:
    env.search_reset()
    while True:
        r, ends = env.search_rounds(ROUNDS)
        rows += 0 if r is None else len(r["game"])
        done += len(ends[0]); steps += ROUNDS
        if done + env.stats()["BadDeals"] >= NDEALS:
            break
else:
    if mode == "py":
        probe = card_rows.probe()
        mdl = load(net_pt, probe.spec, probe.cards()).eval()
        probe.close()
        torch.set_num_threads(int(os.environ.get("TORCH_THREADS", 4)))
    obs = env.search_reset()
    while True:
        rows += int((env.rbuf["record"] > 0).sum())
        done += int((obs["end_game"] >= 0).sum())
        if done + env.stats()["BadDeals"] >= NDEALS:
            break
        if mode == "py":
            idx = np.nonzero(obs["active"])[0]
            if len(idx):
                a = time.perf_counter()
                ob = to_tensors(obs, idx, "cpu")
                b = time.perf_counter()
                with torch.no_grad():
                    lg, v = mdl(ob)
                lg = lg.numpy(); O = lg.shape[1]
                env.sbuf["logits"][idx, :O] = np.where(np.isfinite(lg), lg, -1e9)
                env.sbuf["value"][idx] = v.numpy()
                c = time.perf_counter()
                t_prep += b - a; t_fwd += c - b
                res["asked"] = res.get("asked", 0) + len(idx)
                res["batches"] = res.get("batches", 0) + 1
        a = time.perf_counter()
        obs = env.search_step()
        t_step += time.perf_counter() - a
        steps += 1
wall = time.perf_counter() - t0
st = env.stats()
res.update(rows=rows, games=done, steps=steps, wall_s=round(wall, 2), cpu_s=round(time.process_time() - c0, 1), rows_per_s=round(rows / wall),
           step_s=round(t_step, 2), fwd_s=round(t_fwd, 2), prep_s=round(t_prep, 2), bad=st["BadDeals"], panics=st["Panics"])
for k in ("Decisions", "AskEvals", "AskSkips", "AskChecked", "AskMoveDiff", "AskTopDiff", "AskKL", "AskValDiff", "AskMaxDP", "GoEvals"):
    if mode in ("ask", "check"):
        res[k] = st.get(k)
if mode == "py":
    res["engine_rows_per_s"] = round(rows / t_step) if t_step else None
print(json.dumps(res))
