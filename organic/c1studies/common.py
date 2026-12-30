"""Shared settings, deterministic draft partition, and paired inference."""
import csv
import gzip
import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SETS = ("fdn", "mh3")
CROWN = ROOT / "organic/bots/c1.json"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def partition(row):
    if row["split"] == "held":
        return "old" if row["old_eval"] == "1" else "new"
    if row["split"] != "train" or row["old_eval"] != "0":
        raise ValueError("invalid draft split")
    k = int(hashlib.sha256(("c1.284." + row["draft"]).encode()).hexdigest()[:8], 16) % 10
    return ["dev", "screen", "test"][k] if k < 3 else "train"


def pool(s):
    if s not in SETS:
        raise ValueError(s)
    return Path(os.environ["C1_POOLS"]).resolve() / s / "pool.tsv"


def prepare(lists):
    """Draw at most one list per draft. Never use a held draft for beliefs."""
    for s in SETS:
        dest = pool(s)
        (dest.parent / "decks").mkdir(parents=True, exist_ok=True)
        src = Path(lists) / (s + ".tsv.gz")
        if sha(src) != read(Path(lists) / (s + ".report.json"))["sha256"]:
            raise ValueError("wrong deck list")
        seen, names = {}, set()
        by_part = {k:[] for k in ("dev","screen","test","train","old","new")}
        lines = ["deck\tsplit\tcolors\tmain_colors\tcards"]
        with gzip.open(src, "rt") as fp:
            for row in csv.DictReader(fp, delimiter="\t"):
                part, draft, name = partition(row), row["draft"], row["deck"]
                if not draft or not re.fullmatch(r'[\w.-]+', name) or name in names:
                    raise ValueError("invalid deck identity")
                names.add(name)
                if draft in seen:
                    if seen[draft] != part:
                        raise ValueError("draft crosses splits")
                    continue
                seen[draft] = part
                by_part[part].append(name)
                cards = [dict(name=c, count=int(n)) for n,c in
                         (x.split(" ", 1) for x in row["cards"].split("|"))]
                if sum(x["count"] for x in cards) < 40:
                    raise ValueError("short deck")
                path = dest.parent / "decks" / (name + ".json")
                path.write_text(json.dumps(dict(name=name, format="limited", cards=cards,
                    draft=draft, population=part if part in ("old","new") else "train")))
                if part == "train":
                    lines.append("\t".join([name, "train", row["colors"], row["main_colors"], row["size"]]))
        dest.write_text("\n".join(lines) + "\n")
        for part in ("dev","screen","test","train","old","new"):
            (dest.parent / (part+".txt")).write_text("\n".join(by_part[part])+"\n")


def decks(s, split):
    split = {"development":"dev"}.get(split,split)
    if split not in ("train","dev","screen","test","old","new"):
        raise ValueError(split)
    p = pool(s).parent
    return [str(p / "decks" / (n+".json")) for n in (p / (split+".txt")).read_text().splitlines() if n]


def deck_info(path):
    d = read(path)
    return {k:d[k] for k in ("draft","population")}


def config(s, second=False):
    """c1 on both seats, optionally substitute preceding player on seat zero."""
    c = read(CROWN)
    if sha(ROOT / c["net"]) != c["net_sha256"]:
        raise ValueError("wrong c1 weights")
    before = read(ROOT / "organic/bots" / ("a10.json" if s=="fdn" else "mh3-k2.json"))
    bots = (before if second else c, c)
    rules = [b["rules"][s] for b in bots]
    rules = [read(ROOT/r["from"]) if "from" in r else r for r in rules]
    worlds = c["worlds"][s]
    ex = dict(search=True, deal_rng=True, go_net=[str(ROOT/b["net"]) for b in bots],
              playout=worlds, opp_playout=worlds, playout_rows=128, playout_tau=.0067,
              playout_stop_z=2., playout_stop_eq=.005, playout_stop_step=8, playout_turns=2,
              playout_depth=40, playout_cap=16, playout_look_tau=[.03,.03], playout_look_k=1,
              playout_cache_mb=4, go_threads=1, playout_batch=True, look_cache_mb=4, opp_belief=28366)
    for key in ("open_rule","bottom_rule"):
        ex[key]=[str(ROOT/r[key]) if r.get(key) else "" for r in rules]
    for k in ("playout_tau","playout_stop_z","playout_stop_eq"):
        ex["opp_"+k]=ex[k]
    if s=="fdn":
        ex["opp_belief_pool"]=str(pool("fdn"))
    else:
        ex.update(opp_belief_pools=[str(pool("mh3")),str(pool("fdn"))],
                  panic_stop_frac=.02, stall_skip=True, unbiased_deal=True,
                  opp_unbiased_deal=True, seen_worlds=True, opp_seen_worlds=True)
    ex.update(c["search_settings"][s])
    if "C1_NETS" in os.environ:
        nets=Path(os.environ["C1_NETS"])
        ex["go_net"]=[str(nets/(k+".orgw")) for k in (("a10" if s=="fdn" else "k2") if second else "c1","c1")]
    if second:
        ex["keep_hand"][0]=False
        ex["all_options"]=False
        if s=="mh3":
            ex["look_ext"][0]=False
            ex["playout_drop_z"][0]=0
    return ex


def interval(deltas, seed):
    """One independent observation per draft group, stratified by set."""
    rng = np.random.default_rng(seed)
    means, samples = [], np.zeros(10000)
    for s in SETS:
        a = np.asarray(deltas[s], dtype=float)
        if a.ndim != 1 or len(a)<2 or not np.isfinite(a).all():
            raise ValueError(f"missing/invalid paired observations for {s}")
        means.append(float(a.mean()))
        for i in range(0,len(samples),100):
            samples[i:i+100] += rng.choice(a,(100,len(a))).mean(axis=1)/2
    lo, hi = np.quantile(samples,[.025,.975])
    return dict(mean=float(np.mean(means)), low=float(lo), high=float(hi), **dict(zip(SETS,means)))
