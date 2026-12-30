"""Fixed-anchor ladder: run on every crowning (since 2026-12-14; first run exp 162 for a6).

Each crowning is decided head to head against the previous champion only, so a chain of small wins could drift (each
new bot beating the last on what the last does badly) without any fixed reference. This ladder plays every newly
crowned bot against three anchors that never change, with settings that never change, so crowns can be compared over
time:

  a3     a3 + the cheap play-out search (the a-line's first crowned search bot; dirac)
  g011   g011 at 5,000 sims (the last g-line bot, ~1 s per move; dirac/search)
  dz     DraftZero's public FDN GNN at 100 simulations on the Spellbench Foundations panel (XMage rules; external)

The crowned bot always plays with the cheap search (cap 144, stop z 2, about-equal 0.005, rounds of 8), as crowned
bots do since 2026-12-13. Results go to experiments/ANCHOR_LADDER.tsv, one row per crowned bot and anchor.

  python3 organic/anchor_ladder.py queue  --exp 2026-12-14_162_anchor-ladder-a6 --bot a6 \
        --model organic/runs/098-judge-credit/kaggle/J/final --lib organic/liborganic-162.dylib
  python3 organic/anchor_ladder.py play   --exp ... --bot a6 --model ... --anchor a3|g011 [--smoke]   (queue job)
  python3 organic/anchor_ladder.py record --exp ... --bot a6

`queue` adds the jobs to experiments/QUEUE.json (via queue_add's lock): for each anchor a short smoke then the match
(the DraftZero ones run organic/anchor_draftzero.py). Each match rewrites the bot's rows in the TSV when it ends;
`record` does the same by hand. Never change the
constants below for a later crowning: a different anchor setting is a different ladder.
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TSV = ROOT / "experiments" / "ANCHOR_LADDER.tsv"
PY = str(ROOT / "draft-zero/.venv/bin/python")

SEED = 21620          # held-out deals for the dirac anchors, the same for every crowning
PAIRS = 300           # per dirac anchor (95% range about +-0.03)
PROCS = 4             # match processes at once (the Mac's limit; memory note from 133)
CHEAP = ["--stop-z", "2", "--stop-eq", "0.005", "--stop-step", "8"]
OPP_CHEAP = ["--opp-stop-z", "2", "--opp-stop-eq", "0.005"]
SEARCH = ["--playout", "144", "--rows", "128", "--tau", "0.02", "--turns", "2", "--depth", "40", "--cap", "16",
          "--go-threads", "1", "--threads", "1"]
ANCHORS = {
    "a3": {"label": "a3 + cheap play-out search",
           "args": ["--vs", "playout", "--opp-playout", "144", "--opp-ckpt", "organic/runs/055-wide/final.pt",
                    "--opp-go", "organic/runs/069-speed/a3.orgw", "--opp-turns", "2", "--opp-depth", "40", *OPP_CHEAP]},
    "g011": {"label": "g011 at 5,000 sims",
             "args": ["--vs", "g011", "--g011-sims", "5000"]},
}
DZ = {"label": "DraftZero FDN GNN at 100 sims (Spellbench FDN panel, XMage)", "pairs": 64}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def out_dir(exp):
    number = exp.split("_")[1]  # 2026-12-14_162_anchor-ladder-a6 -> 162
    return ROOT / "organic" / "runs" / f"{number}-anchor-ladder"


def ranges(pairs, n):
    cuts = [round(pairs * k / n) for k in range(n + 1)]
    return [(cuts[k], cuts[k + 1]) for k in range(n) if cuts[k] < cuts[k + 1]]


def play(a):
    out = out_dir(a.exp)
    out.mkdir(parents=True, exist_ok=True)
    lib = os.environ.get("ORGANIC_LIB", "")
    if not lib or not Path(ROOT / lib).exists():
        sys.exit("set ORGANIC_LIB to the ladder's library")
    anchor = ANCHORS[a.anchor]
    pairs = 2 if a.smoke else PAIRS
    procs = []
    for lo, hi in ranges(pairs, 1 if a.smoke else PROCS):
        tag = f"{a.bot}-vs-{a.anchor}" + ("-smoke" if a.smoke else f"-{lo}-{hi}")
        cmd = ["nice", "-n", "5", PY, "organic/playout_eval.py", "--ckpt", a.model + ".pt", "--go", a.model + ".orgw",
               *SEARCH, *CHEAP, *anchor["args"], "--pairs", str(pairs), "--start-pair", str(lo), "--end-pair", str(hi),
               "--chunk", "1" if a.smoke else "25", "--seed", str(SEED), "--hours", str(a.hours), "--out", str(out),
               "--tag", tag]
        log = open(out / f"{tag}.log", "a")
        procs.append(subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT))
    codes = [p.wait() for p in procs]
    if not a.smoke:
        record(a)
    sys.exit(max(codes))


def dirac_result(out, bot, anchor):
    sweep = split = loss = 0
    cpu = wall = 0.0
    seen = set()
    for f in sorted(out.glob(f"{bot}-vs-{anchor}-[0-9]*_s{SEED}.jsonl")):
        for line in f.read_text().splitlines():
            r = json.loads(line)
            key = (r["pairs_from"], r["pairs"])
            if key in seen:
                continue
            seen.add(key)
            s, p, l = r["sweep_split_loss"]
            sweep, split, loss = sweep + s, split + p, loss + l
            cpu += r.get("cpu_s", 0)
            wall = max(wall, r.get("wall_s", 0))
    n = sweep + split + loss
    if not n:
        return None
    score = (sweep + split / 2) / n
    var = (sweep * (1 - score) ** 2 + split * (0.5 - score) ** 2 + loss * score ** 2) / max(n - 1, 1)
    return {"pairs": n, "score": score, "ci95": 1.96 * math.sqrt(var / n), "breakdown": [sweep, split, loss],
            "cpu_h": cpu / 3600}


def record(a):
    out = out_dir(a.exp)
    rows = []
    for anchor in ANCHORS:
        r = dirac_result(out, a.bot, anchor)
        if r:
            rows.append([a.bot, anchor, ANCHORS[anchor]["label"], str(r["pairs"]), f"{r['score']:.3f}",
                         f"{r['ci95']:.3f}", "/".join(map(str, r["breakdown"])), a.exp])
    dz = out / "draftzero" / "summary.json"
    if dz.exists():
        s = json.loads(dz.read_text())
        m = s["matchups"][0]
        if m["score"] is not None:
            lo_hi = m["ci95"] or [float("nan")] * 2
            rows.append([a.bot, "dz", DZ["label"], str(m["pairs"]), f"{m['score']:.3f}",
                         f"[{lo_hi[0]:.3f}, {lo_hi[1]:.3f}]", "/".join(map(str, m["pair_breakdown"])), a.exp])
    header = "bot\tanchor\tanchor_setting\tpairs\tscore\tci95\tbreakdown\texp_id\n"
    old = TSV.read_text().splitlines(keepends=True)[1:] if TSV.exists() else []
    keep = [l for l in old if l.split("\t")[-1].strip() != a.exp]  # this run's rows are rewritten
    TSV.write_text(header + "".join(keep) + "".join("\t".join(r) + "\n" for r in rows))
    (out / "ladder.json").write_text(json.dumps(rows, indent=2) + "\n")
    print("\n".join("\t".join(r) for r in rows) or "no results yet")


def queue(a):
    lib = a.lib
    sys.path.insert(0, str(ROOT / "organic"))
    import exp_queue as q  # noqa: E402
    short = a.exp.split("_", 2)[1]
    out = out_dir(a.exp).relative_to(ROOT)
    base = {"exp_id": a.exp, "resource": "mac-cpu", "exclusive": True, "track": f"queue-{short}",
            "scope_paths": f"{out}/", "status": "pending", "approved": True, "use_run_logged": True,
            "watch_paths": [str(out)], "env": {"ORGANIC_LIB": lib}}
    common = ["--exp", a.exp, "--bot", a.bot, "--model", a.model]
    jobs = []

    def add(stage, desc, cmd, wall, stall, claim, after=(), **extra):
        # each anchor's match waits only for its own smoke, so one anchor failing never blocks the others
        jobs.append(dict(base, id=f"{short}-{stage}", stage=stage, description=desc, command=cmd, wall_cap_h=wall,
                         stall_min=stall, cpu_claim=claim, depends_on=[f"{short}-{x}" for x in after],
                         log_path=f"{out}/queue_{stage}.log", **extra))

    for anchor in ANCHORS:
        add(f"{anchor}-smoke", f"{short}: 2-pair smoke, {a.bot} (cheap search) vs {ANCHORS[anchor]['label']}",
            ["python3", "organic/anchor_ladder.py", "play", *common, "--anchor", anchor, "--smoke", "--hours", "0.4"],
            0.5, 20, "mac-cpu (1 match process, nice 5)")
        add(anchor, f"{short}: {a.bot} (cheap search) vs {ANCHORS[anchor]['label']}, {PAIRS} held-out pairs seed {SEED}",
            ["python3", "organic/anchor_ladder.py", "play", *common, "--anchor", anchor, "--hours", "5"],
            5.5, 45, f"mac-cpu ({PROCS} match processes, nice 5)", after=[f"{anchor}-smoke"], accept_cap_exit=True)
    dz = ["draft-zero/.venv/bin/python", "organic/anchor_draftzero.py"]
    dzargs = ["--exp", a.exp, "--bot", a.bot, "--model", a.model]
    add("dz-probe", f"{short}: DraftZero panel probe (one pair), {a.bot} cheap search vs DraftZero GNN 100",
        [*dz, "probe", *dzargs], 0.5, 20, "mac-cpu (one Spellbench game at a time)")
    add("dz", f"{short}: {a.bot} cheap search vs DraftZero GNN 100, Spellbench FDN panel, {DZ['pairs']} pairs",
        [*dz, "play", *dzargs], 4.0, 45, "mac-cpu (two Spellbench games at a time)", after=["dz-probe"],
        accept_cap_exit=True)
    spec = ROOT / "experiments" / "queue_specs" / f"{short}_anchors.json"
    spec.parent.mkdir(exist_ok=True)
    spec.write_text(json.dumps({"jobs": jobs}, indent=1) + "\n")
    print(f"library {lib} sha256 {sha(ROOT / lib)}")
    subprocess.run([sys.executable, "organic/queue_add.py", str(spec)], cwd=ROOT, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["queue", "play", "record"])
    ap.add_argument("--exp", required=True)
    ap.add_argument("--bot", required=True)
    ap.add_argument("--model", help="crowned model path without extension (.pt and .orgw)")
    ap.add_argument("--lib", help="queue: the library the matches use (ORGANIC_LIB)")
    ap.add_argument("--anchor", choices=list(ANCHORS))
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--hours", type=float, default=5)
    a = ap.parse_args()
    {"queue": queue, "play": play, "record": record}[a.cmd](a)


if __name__ == "__main__":
    main()
