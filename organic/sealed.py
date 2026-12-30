"""Exp 280: the sealed crowning decks (experiments/2026-12-21_280_searched-anchors-sealed-decks.md).

500 of the pool's 3,150 held-out (eval) decks are set aside for crowning matches only (the head-to-head crown match and
the searched anchor match): never for screens, picks, fits or any other eval. The manifest
organic/runs/280-searched-anchors/crown_decks.tsv lists them (deck name per row) with a sha256 header line; it is built
once (`python organic/sealed.py build`) and never rebuilt.

Choice. The registered rule was "share < 30% of non-basic cards with any training deck". On this pool that is empty: an
eval deck's largest overlap with any of the 28,366 training decks (distinct non-basic names, share of the eval deck's)
is 41% at the lowest and 63% at the median (one FDN-only card pool of 281 non-basic cards). So the sealed set is the
most novel decks instead, stratified so it stays representative: per main-colour pair, the eval decks with the lowest
largest-overlap, in proportion to that pair's share of the eval split (ties by deck name). The achieved cut-off is
written to the manifest's header.

Callers. Every held-out deck reader calls drop() (the default: the sealed decks are left out) and the crowning tools
call only(). ORGANIC_SEALED=include restores the full 3,150 list (an older chain whose deals must stay as they were).

  python organic/sealed.py build [--n 500]   # once: write the manifest (refuses to overwrite)
  python organic/sealed.py check             # manifest present, hash ok, every deck still in the pool's eval split
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POOL_TSV = ROOT / "draft-zero/data/gorge/pool.tsv"
MANIFEST = ROOT / "organic/runs/280-searched-anchors/crown_decks.tsv"
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
_CACHE: dict = {}


def _names(path=None):
    path = Path(path or MANIFEST)
    if not path.exists():
        return frozenset()
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _CACHE:
        rows = [ln for ln in path.read_text().splitlines() if ln and not ln.startswith("#")]
        _CACHE[key] = frozenset(r.split("\t")[0] for r in rows[1:])  # rows[0] is the column header
    return _CACHE[key]


def sealed_names() -> frozenset:
    return _names()


def drop(decks):
    """Held-out deck paths without the sealed crowning decks (unless ORGANIC_SEALED=include or no manifest)."""
    if os.environ.get("ORGANIC_SEALED", "") == "include":
        return list(decks)
    s = _names()
    return [d for d in decks if Path(d).stem not in s] if s else list(decks)


def only(decks):
    """The sealed crowning decks among these paths (crowning matches only); refuses when the manifest is missing."""
    s = _names()
    if not s:
        raise SystemExit(f"no sealed deck manifest at {MANIFEST} (python organic/sealed.py build)")
    out = [d for d in decks if Path(d).stem in s]
    if len(out) != len(s):
        raise SystemExit(f"only {len(out)} of the {len(s)} sealed decks are in this deck list")
    return out


def _body_sha(lines):
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def build(n, pool=POOL_TSV, out=MANIFEST):
    import numpy as np
    out = Path(out)
    if out.exists():
        raise SystemExit(f"{out} exists: the sealed set is chosen once and never rebuilt")
    pool = Path(pool)
    rows = [ln.split("\t") for ln in pool.read_text().splitlines()[1:]]
    vocab: dict = {}

    def cards(name):
        c = json.loads((pool.parent / "decks" / f"{name}.json").read_text())["cards"]
        return sorted({vocab.setdefault(x["name"], len(vocab)) for x in c if x["name"] not in BASICS})

    ev = [(r[0], r[3], cards(r[0])) for r in rows if r[1] == "eval"]
    tr = [cards(r[0]) for r in rows if r[1] == "train"]
    T = np.zeros((len(tr), len(vocab)), np.float32)
    for i, c in enumerate(tr):
        T[i, c] = 1
    best = np.zeros(len(ev))
    for k, (_, _, c) in enumerate(ev):  # largest share of this deck's non-basic names found in one training deck
        best[k] = T[:, c].sum(1).max() / max(len(c), 1)
    groups: dict = {}
    for k, (name, mc, _) in enumerate(ev):
        groups.setdefault(mc, []).append(k)
    # largest-remainder quota per main-colour pair
    quota = {g: n * len(ix) / len(ev) for g, ix in groups.items()}
    take = {g: int(q) for g, q in quota.items()}
    for g in sorted(quota, key=lambda g: (-(quota[g] - take[g]), g))[: n - sum(take.values())]:
        take[g] += 1
    pick = []
    for g, ix in sorted(groups.items()):
        pick += sorted(ix, key=lambda k: (best[k], ev[k][0]))[: take[g]]
    pick.sort(key=lambda k: ev[k][0])
    body = ["deck\tmain_colors\tmax_overlap"] + [f"{ev[k][0]}\t{ev[k][1]}\t{best[k]:.4f}" for k in pick]
    eval_names = "\n".join(sorted(e[0] for e in ev))
    head = {"exp": "2026-12-21_280", "n": len(pick), "of_eval": len(ev), "train": len(tr),
            "overlap": "largest share of the deck's distinct non-basic names in one training deck",
            "max_overlap_sealed": round(float(best[pick].max()), 4),
            "median_overlap_sealed": round(float(np.median(best[pick])), 4),
            "median_overlap_eval": round(float(np.median(best)), 4), "min_overlap_eval": round(float(best.min()), 4),
            "pool_eval_sha256": hashlib.sha256(eval_names.encode()).hexdigest(), "body_sha256": _body_sha(body)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("# " + json.dumps(head) + "\n" + "\n".join(body) + "\n")
    print(json.dumps(head))
    return head


def check(pool=POOL_TSV, path=MANIFEST):
    path, pool = Path(path), Path(pool)
    if not path.exists():
        raise SystemExit(f"no manifest at {path}")
    lines = path.read_text().splitlines()
    head = json.loads(lines[0][2:])
    body = [ln for ln in lines[1:] if ln]
    if _body_sha(body) != head["body_sha256"]:
        raise SystemExit("sealed manifest body does not match its sha256: it was edited")
    ev = sorted(ln.split("\t")[0] for ln in pool.read_text().splitlines()[1:] if ln.split("\t")[1] == "eval")
    if hashlib.sha256("\n".join(ev).encode()).hexdigest() != head["pool_eval_sha256"]:
        raise SystemExit("the pool's eval split changed since the manifest was built")
    names = _names(path)
    if len(names) != head["n"] or not names <= set(ev):
        raise SystemExit("manifest decks are not all in the pool's eval split")
    print(json.dumps({"ok": True, **head}))
    return head


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["build", "check"])
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--pool", default=str(POOL_TSV))
    ap.add_argument("--out", default=str(MANIFEST))
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.n, a.pool, a.out)
    else:
        check(a.pool, a.out)


if __name__ == "__main__":
    sys.exit(main())
