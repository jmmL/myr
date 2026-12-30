#!/usr/bin/env python3
"""Exp 397, the next crown match: writes its bot files, plan and job file once the pieces are there. Plays nothing, sends nothing.

  crown_397.py make --net NET.orgw --rules DIR --champion-rules DIR|own [--champion FILE] [--allow-weak] [--trial]
      DIR: the refit's results folder, with fdn-net/rules.json and mh3-net/rules.json (organic/run_313.sh). FILE: today's champion on both
      sets; default: what organic/bots/current.json names. --champion-rules: the champion's own refit on the complete lists, a folder like
      DIR, or "own" to keep the rules its file names (older lists: the report says what that means). Writes
        organic/bots/397/{fdn,mh3}/      the challenger's opening rules
        organic/bots/397-candidate.json  the challenger: the champion's search settings, its own network and rules, payment planner on
        organic/bots/397-champion.json   the champion as its file has it, payment planner on
        organic/matches/397-crown.json   the plan. Size and looks: SIZE, fixed in the report before any game
      --allow-weak: the match against 355's parts 11 to 13 is only written when asked for (the report, section 2, says why)
      --trial: takes rules from a small trial run, under other names (397-trial-*), for a rehearsal
  crown_397.py jobs --engine PATH --thread cmsg_... --out FILE.json [--trial]
      The job file for tools/queue submit: match_sets.py's own, every job held, and held too if another bot takes the champion's place.
      PATH: the engine package without .tgz, in the repository's folder; both seats and all blocks play that one build. Keep FILE outside experiments/submit/
      until it may be sent: a file pushed there is a submission.
Between the two: match_sets.py check --plan ... on the match's own engine (report, launch steps)."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETS = ("fdn", "mh3")
NET = "a73afb29a13385e198d70476fea3b803f6b49c55c936232183c252cf38a240be"   # parts 17 to 19, averaged and exported (report, section 1)
OLD_355 = "bc5c6451eb3d92b046b8c570d9908df5dca26152a78cffe21e26719e7790a1de"      # parts 11 to 13: the network of 355-crownb
C1 = "c2d30731ac11a23df787424572cbf83dcccb656439fdb16172935e48e1cc4456"          # c1w: c1 with a row for every card
SIZE = {"c1": 2000, "355": 10000}      # pairs a set at the last look; the first look comes at half of it (the report's power analysis)
SEEDS = {"fdn": 39701, "mh3": 39702}
Z = (2.797, 1.977)      # the crown template's limits, for a look at the half and one at the end


def sha(p):
    return hashlib.sha256((ROOT / p).read_bytes()).hexdigest()


def write(p, x):
    p = ROOT / p
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(x, indent=1) + "\n", encoding="utf-8")


def with_planner(bot):
    """The bot with the payment planner on, with search and without: both seats of a new match have it."""
    b = json.loads(json.dumps(bot))
    for s in (b["raw_settings"], *b["search_settings"].values()):
        s["solver"] = [True, True]
    return b


def champion_file(given):
    if given:
        return given
    cur = json.loads((ROOT / "organic/bots/current.json").read_text(encoding="utf-8"))
    files = {cur[k]["file"] for k in ("foundations", "mh3")}
    if len(files) != 1:
        raise SystemExit(f"two champions ({sorted(files)}): name one with --champion, or write the plan by hand")
    f = files.pop()
    return "organic/bots/c1w.json" if f == "organic/bots/c1.json" else f      # c1's network with a row for every card


def rules_of(src, net_sha, trial, dst):
    """Copies one set's fitted rules into git's folder and names them there."""
    r = json.loads((src / "rules.json").read_text(encoding="utf-8"))
    if r["net_sha256"] != net_sha:
        raise SystemExit(f"{src}: these rules were fitted to another network")
    if not trial and r["check"]["pairs"] < 10000:
        raise SystemExit(f"{src}: only {r['check']['pairs']} pairs checked: a trial's rules")
    dst.mkdir(parents=True, exist_ok=True)
    if r["use"]:
        f = Path(r["open_rule"]) if Path(r["open_rule"]).is_absolute() else ROOT / r["open_rule"]
        f = f if f.exists() else src / f.name      # the refit ran in another checkout
        shutil.copy(f, dst / f.name)
        r["open_rule"] = str((dst / f.name).relative_to(ROOT))
    (dst / "rules.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")


def make(a):
    name = "397-trial" if a.trial else "397"
    net, champ = sha(a.net), champion_file(a.champion)
    if net != NET:
        raise SystemExit(f"{a.net} isn't the network this match is about ({net[:12]}, not {NET[:12]})")
    old = json.loads((ROOT / champ).read_text(encoding="utf-8"))
    if sha(old["net"]) != old["net_sha256"]:
        raise SystemExit(f"{champ}: its network isn't the one it names")
    case = "355" if old["net_sha256"] == OLD_355 else "c1" if old["net_sha256"] == C1 else None
    if not case:
        raise SystemExit(f"{champ} is neither c1 nor 355's parts 11 to 13: size the match for it first")
    if case == "355" and not a.allow_weak:
        raise SystemExit("against 355's parts 11 to 13 this match would most likely decide nothing: read the report, section 2 (--allow-weak writes it all the same)")
    for s in SETS:
        rules_of(Path(a.rules).resolve() / f"{s}-net", net, a.trial, ROOT / f"organic/bots/{name}/{s}")
    old, new = with_planner(old), with_planner(old)
    old |= {"name": f"{old['name']}-planner", "champion_sha256": sha(champ), "_doc": f"The champion of {champ} with the payment planner on, for exp 397's match only."}
    new |= {"name": name, "_doc": "Exp 397's challenger: the average of run 355's last five saves of parts 17 to 19, opening rules fitted to it, the champion's search settings, payment planner on.",
            "net": a.net, "net_sha256": net, "rules": {s: {"from": f"organic/bots/{name}/{s}/rules.json"} for s in SETS}}
    if a.champion_rules != "own":
        for s in SETS:
            rules_of(Path(a.champion_rules).resolve() / f"{s}-net", old["net_sha256"], a.trial, ROOT / f"organic/bots/{name}/champion/{s}")
        old["rules"] = {s: {"from": f"organic/bots/{name}/champion/{s}/rules.json"} for s in SETS}
    write(f"organic/bots/{name}-candidate.json", new)
    write(f"organic/bots/{name}-champion.json", old)
    n = SIZE[case]
    write(f"organic/matches/{name}-crown.json", {
        "_doc": f"Exp 397: the average of run 355's parts 17 to 19 against today's champion ({champ}), with search. Both have the payment planner on and each its own opening rules. "
                "Decks: the crown decks of both sets, which for MH3 are the 500 of 30 Dec. Size and looks from the report's power analysis; rule: as set on 24 Dec.",
        "new": f"organic/bots/{name}-candidate.json", "old": {s: f"organic/bots/{name}-champion.json" for s in SETS}, "mode": "search",
        "sets": {s: {"decks": "sealed", "pairs": n, "seed": SEEDS[s]} for s in SETS},
        "looks": [[n // 2, Z[0]], [n, Z[1]]], "rule": "average", "max_loss": 1.5, "max_slower": 1.1})
    print(f"{name}: {net[:12]} against {champ}, {n} pairs a set, looks after {n // 2} and {n}")


def jobs(a):
    name = "397-trial" if a.trial else "397"
    plan = f"organic/matches/{name}-crown.json"
    old = json.loads((ROOT / f"organic/bots/{name}-champion.json").read_text(encoding="utf-8"))
    cur = json.loads((ROOT / "organic/bots/current.json").read_text(encoding="utf-8"))
    bots = {cur[k]["bot"] for k in ("foundations", "mh3")}
    if len(bots) != 1 or sha(champion_file("")) != old["champion_sha256"]:
        raise SystemExit("organic/bots/current.json no longer names the champion that the plan was made for: run make again")
    r = subprocess.run([sys.executable, "organic/match_sets.py", "jobs", "--plan", plan, "--exp-id", "2026-12-30_397_next-crown-match", "--engine", a.engine,
                        "--submit", "--thread", a.thread, "--title", "The next crown match (397), held"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr)
    f = json.loads(r.stdout)
    for j in f["jobs"]:
        j |= {"approved": False, "target_bot": next(iter(bots)), "waits_for": {"text": "the coordinator's word that this match starts (report 397, launch steps)"}}
    write(a.out, f)
    print(f"{a.out}: {len(f['jobs'])} jobs, all held")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--net", required=True, help="path in the repository")
    m.add_argument("--rules", required=True)
    m.add_argument("--champion-rules", required=True)
    m.add_argument("--champion", default="")
    m.add_argument("--allow-weak", action="store_true")
    m.set_defaults(run=make)
    j = sub.add_parser("jobs")
    j.add_argument("--engine", required=True)
    j.add_argument("--thread", required=True)
    j.add_argument("--out", required=True)
    j.set_defaults(run=jobs)
    for x in (m, j):
        x.add_argument("--trial", action="store_true")
    got = ap.parse_args()
    got.run(got)
