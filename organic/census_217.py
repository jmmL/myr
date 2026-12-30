"""Exp 217: set census. Which sets have enough fully playable 17Lands decks to train on?

  python organic/census_217.py [--sets BLB,DSK,TDM,DFT,MH3] [--out organic/runs/217-set-census]

Per set: downloads 17Lands' public PremierDraft game data (cached in draft-zero/data/17lands/, as FDN's was),
extracts every deck at every player win-rate (draft-zero/tools/extract_decks.py --min-winrate 0), and joins the
decks with setaudit's per-card status table for that set's evidence pool (OUT/audit/std-<set>.cards.tsv; for BLB
also the training pool fdnblb). Reports the decks, the share of deck slots whose card is supported, the decks whose
every card is supported (all players, and players at win-rate bucket >= 0.60 as FDN's training list), and the
unsupported cards ranked by slots lost and by decks they alone block. Gate for training on a set: 95% of slots and
5,000+ fully playable decks (wr >= 0.60). With --write-pool SET it also writes that set's fully playable wr >= 0.60
decks as gorge deck files + pool.tsv (draft-zero/data/gorge-<set>/; 10% held out by draft id) for exp 220/221.
One process per set (CORES). Light CPU; most of the wall time is the downloads.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DZ = ROOT / "draft-zero"
URLS = ["https://data.17landscapes.com/analysis_data/game_data/game_data_public.{s}.PremierDraft.csv.gz",  # 17Lands public datasets page, Dec 2026
        "https://17lands-public.s3.amazonaws.com/analysis_data/game_data/game_data_public.{s}.PremierDraft.csv.gz"]
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
SLOT_BAR, DECK_BAR, WR = 0.95, 5000, 0.60


def fetch(s: str) -> Path:
    path = DZ / "data/17lands" / f"game_data_public.{s}.PremierDraft.csv.gz"
    if path.exists() and path.stat().st_size > 1_000_000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    errs = []
    for u in URLS:
        url = u.format(s=s)
        try:
            print(f"[217] {s}: downloading {url}", file=sys.stderr, flush=True)
            r = subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", str(path) + ".part", url],
                               capture_output=True, text=True)  # urllib's default client is refused (403)
            if r.returncode != 0:
                req = urllib.request.Request(url, headers={"User-Agent": "curl/8.7.1"})
                with urllib.request.urlopen(req) as resp, open(str(path) + ".part", "wb") as f:
                    while chunk := resp.read(1 << 20):
                        f.write(chunk)
            with gzip.open(str(path) + ".part", "rt") as f:
                if "draft_id" not in f.readline():
                    raise RuntimeError("not 17Lands game data (no draft_id column)")
            os.replace(str(path) + ".part", path)
            return path
        except Exception as e:  # noqa: BLE001
            errs.append(f"{url}: {e}")
    raise RuntimeError(f"{s}: no download worked: {errs}")


def decks_of(s: str) -> list[dict]:
    out = DZ / "data/deckgen" / f"{s}_PremierDraft_wr0"
    if not (out / "decks.jsonl").exists():
        fetch(s)
        subprocess.run([sys.executable, str(DZ / "tools/extract_decks.py"), "--set", s, "--min-winrate", "0",
                        "--out", str(out)], check=True, stdout=subprocess.DEVNULL)
    return [json.loads(ln) for ln in open(out / "decks.jsonl")]


def statuses(tsv: Path) -> dict[str, str]:
    out = {}
    with open(tsv) as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if r["kind"] == "card":
                out[r["name"]] = r["status"]
    return out


def status(name: str, st: dict[str, str]) -> str:
    if name in st:
        return st[name]
    front = name.split(" // ")[0]
    if front in st:
        return st[front]
    if name in BASICS:
        return "supported"
    return "missing"


def census(s: str, pool: str, audit: Path) -> dict:
    st = statuses(audit / f"{pool}.cards.tsv")
    decks = decks_of(s)
    res = {"set": s, "pool": pool, "decks": len(decks)}
    for tag, keep in (("all", lambda d: True), ("wr60", lambda d: (d["user_game_win_rate_bucket"] or 0) >= WR)):
        ds = [d for d in decks if keep(d)]
        slots = sup = playable = 0
        lost, alone, why = Counter(), Counter(), {}
        for d in ds:
            bad = []
            for name, k in d["cards"].items():
                slots += k
                stt = status(name, st)
                if stt == "supported":
                    sup += k
                else:
                    lost[name] += k
                    why[name] = stt
                    bad.append(name)
            if not bad:
                playable += 1
            elif len(bad) == 1:
                alone[bad[0]] += 1
        res[tag] = {"decks": len(ds), "slot_share": round(sup / max(slots, 1), 4), "playable": playable,
                    "playable_share": round(playable / max(len(ds), 1), 4),
                    "unsupported": [{"card": c, "status": why[c], "slots": n, "slot_share": round(n / max(slots, 1), 4),
                                     "decks_blocked_alone": alone[c]} for c, n in lost.most_common(40)]}
    w = res["wr60"]
    res["gate"] = {"slot_share_ok": w["slot_share"] >= SLOT_BAR, "decks_ok": w["playable"] >= DECK_BAR}
    res["gate"]["pass"] = res["gate"]["slot_share_ok"] and res["gate"]["decks_ok"]
    return res


def write_pool(s: str, pool: str, audit: Path, out_dir: Path) -> dict:
    """The set's fully playable wr >= 0.60 decks as gorge deck files, named as FDN's (<SET>_top_<n>_<colours>)."""
    st = statuses(audit / f"{pool}.cards.tsv")
    decks = [d for d in decks_of(s) if (d["user_game_win_rate_bucket"] or 0) >= WR
             and all(status(n, st) == "supported" for n in d["cards"])]
    decks.sort(key=lambda d: (d["draft_time"], d["draft_id"], d["build_index"]))
    (out_dir / "decks").mkdir(parents=True, exist_ok=True)
    rows = ["deck\tsplit\tcolors\tmain_colors\tcards"]
    n = Counter()
    for i, d in enumerate(decks, 1):
        colors = d["main_colors"] + (f"+{d['splash_colors']}" if d["splash_colors"] else "")
        stem = f"{s}_top_{i:05d}_{(colors or 'C').replace('+', 'p')}"
        split = "eval" if int(hashlib.sha256(d["draft_id"].encode()).hexdigest(), 16) % 10 == 0 else "train"
        n[split] += 1
        cards = [{"name": c, "count": k} for c, k in sorted(d["cards"].items())]
        (out_dir / "decks" / f"{stem}.json").write_text(json.dumps({
            "name": stem, "format": "limited",
            "notes": f"17lands {s} PremierDraft deck {d['draft_id']}:{d['build_index']}, player win-rate bucket "
                     f"{d['user_game_win_rate_bucket']} (CC BY 4.0)", "cards": cards}, indent=0))
        rows.append(f"{stem}\t{split}\t{colors}\t{d['main_colors']}\t{sum(d['cards'].values())}")
    (out_dir / "pool.tsv").write_text("\n".join(rows) + "\n")
    return {"set": s, "pool": pool, "out": str(out_dir), "decks": len(decks), **n}


def _extract(s):
    decks_of(s)
    return s


def _one(a):
    return census(*a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="BLB,DSK,TDM,DFT,MH3")
    ap.add_argument("--out", default="organic/runs/217-set-census")
    ap.add_argument("--write-pool", default="BLB", help="sets whose playable decks to write as a gorge pool ('' none)")
    ap.add_argument("--pool-map", default="", help="SET=POOL,... (MH3 pipeline: MH3=fdnblbmh3): judge and write that "
                    "set's decks with POOL's setaudit table (OUT/audit/POOL.cards.tsv) instead of the default")
    o = ap.parse_args()
    pmap = dict(x.split("=", 1) for x in o.pool_map.split(",") if x)
    out = ROOT / o.out
    audit = out / "audit"
    jobs = [(s, pmap.get(s) or ("mh3" if s == "MH3" else f"std-{s.lower()}"), audit) for s in o.sets.split(",") if s]
    if "BLB" in o.sets.split(",") and "BLB" not in pmap:
        jobs.append(("BLB", "fdnblb", audit))  # the training pool: what 220/221 can actually play
    n = max(1, min(len(jobs), int(float(os.environ.get("CORES", "4")))))
    with ProcessPoolExecutor(n) as ex:  # download + extract each set once (in parallel), then the joins
        list(ex.map(_extract, sorted({j[0] for j in jobs})))
        res = list(ex.map(_one, jobs))
    pools = []
    for s in [x for x in o.write_pool.split(",") if x]:
        pools.append(write_pool(s, pmap.get(s) or ("fdnblb" if s == "BLB" else f"std-{s.lower()}"), audit,
                                DZ / "data" / f"gorge-{s.lower()}"))
    summary = {"bar": {"slot_share": SLOT_BAR, "playable_decks_wr60": DECK_BAR}, "sets": res, "pools": pools}
    (out / "census.json").write_text(json.dumps(summary, indent=1))
    lines = ["| set | pool | decks (all) | slot share | playable (all) | decks wr>=0.60 | slot share | playable wr>=0.60 "
             "| share | gate |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in res:
        a, w = r["all"], r["wr60"]
        lines.append(f"| {r['set']} | {r['pool']} | {a['decks']:,} | {a['slot_share']:.3f} | {a['playable']:,} | "
                     f"{w['decks']:,} | {w['slot_share']:.3f} | {w['playable']:,} | {w['playable_share']:.2f} | "
                     f"{'pass' if r['gate']['pass'] else 'fail'} |")
    for r in res:
        lines += ["", f"{r['set']} ({r['pool']}): top unsupported cards, wr >= 0.60 (slots lost, decks it alone blocks)"]
        lines += [f"- {u['card']} ({u['status']}): {u['slots']:,} slots ({u['slot_share']:.1%}), "
                  f"{u['decks_blocked_alone']:,} decks" for u in r["wr60"]["unsupported"][:15]]
    (out / "census.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:2 + len(res)]), flush=True)
    for p in pools:
        print(json.dumps(p), flush=True)


if __name__ == "__main__":
    main()
