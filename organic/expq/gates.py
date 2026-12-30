"""Post-job gates and result aggregation (exp 137; pair_jsonl and strict aggregation from Codex's 3c5f2b8).

Shared, frozen in phase 1 except by agreement: gate outcomes decide what live jobs do next.
"""
from __future__ import annotations

import glob
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

from .store import ROOT, resolve_path

OPS = {
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}


def _get_dotted(obj: Any, key: str) -> Any:
    cur = obj
    for part in key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(f"Missing key '{key}' (stopped at '{part}')")
    return cur


def aggregate_playout_jsonl(pattern: str, root: Path = ROOT, strict: bool = False,
                            first_pair: int | None = None, pair_count: int | None = None) -> dict[str, Any]:
    """Aggregate one or more playout_eval.py JSONL files (glob pattern) into the result: see seed_evidence."""
    pat = str(resolve_path(pattern, root))
    files = sorted(glob.glob(pat))
    if not files:
        raise FileNotFoundError(f"No files matched pattern: {pat}")
    out = seed_evidence(files, strict=strict, first_pair=first_pair, pair_count=pair_count)
    out["pattern"] = pat
    return out


def _spans(ids: list[int]) -> list[list[int]]:
    """Sorted pair numbers -> [[start, end_exclusive], ...] runs."""
    out: list[list[int]] = []
    for i in ids:
        if out and out[-1][1] == i:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return out


def seed_evidence(files: list[str], strict: bool = False, first_pair: int | None = None,
                  pair_count: int | None = None) -> dict[str, Any]:
    """The one path from a seed's match files (playout_eval.py rows) to the result (exp 196). Every gate and write-up
    uses it (queue gates through jsonl_agg; by hand: python3 -m organic.expq.gates 'GLOB' [--first N --count M]).

    Pair records are keyed by pair number: a row covers pairs [pairs_from, pairs_from + pairs) with its
    [sweep, split, loss] counts. Returns score, 95% range and sweep/split/loss over the distinct ranges, plus the
    evidence checks: duplicate ranges (the same range twice with the same counts: counted once), conflicting ranges
    (the same range with different counts: the last row is kept), overlapping ranges (partly shared pairs: counted
    twice, so the score is not trustworthy), gaps (pair numbers missing inside the covered span, or inside
    [first_pair, first_pair + pair_count) when given), pairs outside the expected range, and more than one seed or
    comparison among the files. "problems" lists them in words; "ok" is True when there are none.

    strict=False keeps the counts every queued job was written against (a repeated range keeps its last row).
    strict=True (Codex's 3c5f2b8; opt in per gate) raises on the first problem instead of reporting it."""
    seen_ranges: dict[tuple[int, int], tuple[int, int, int]] = {}
    pair_lists: dict[tuple[int, int], list[float]] = {}  # exp 245: per-pair scores where rows carry them
    range_files: dict[tuple[int, int], list[str]] = {}
    duplicates: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    fallback_scores: list[tuple[float, int]] = []
    identities: dict[tuple, str] = {}
    settings: dict[tuple, str] = {}
    seeds: set = set()
    builds: set = set()
    identity_keys = ("seed", "run", "ckpt", "go", "vs", "opp_ckpt", "opp_go", "belief_pool",
                     "playout", "opp_playout", "turns", "opp_turns", "depth", "opp_depth",
                     "tau", "opp_tau", "stop_z", "opp_stop_z", "stop_eq", "opp_stop_eq")
    for fp in files:
        for ln in Path(fp).read_text().splitlines():
            ln = ln.strip()
            if not ln:
                continue
            row = json.loads(ln)
            if "args" in row and isinstance(row["args"], dict):
                match = tuple(row["args"].get(k) for k in identity_keys)
                if strict and identities and match not in identities:
                    raise ValueError(f"Incompatible legacy comparison in {fp}")
                identities.setdefault(match, fp)
                # settings that change the comparison; file paths differ between the Mac and cloud boxes for the same
                # model, so they are reported (paths) but don't count as a different comparison
                settings.setdefault(tuple(v for v in match if not (isinstance(v, str) and "/" in v)), fp)
                seeds.add(row["args"].get("seed"))
            if isinstance(row.get("build"), dict):
                b = row["build"]
                builds.add((b.get("gorge_commit"), b.get("lib_sha"), b.get("decks_sha")))
            if "sweep_split_loss" in row:
                sl = row["sweep_split_loss"]
                key = (int(row.get("pairs_from", len(seen_ranges))), int(row.get("pairs", sum(sl))))
                counts = (int(sl[0]), int(sl[1]), int(sl[2]))
                ps = row.get("pair_scores")  # exp 245: the exact per-pair scores (draw pairs 0.25 / 0.75 included)
                if isinstance(ps, list) and len(ps) == key[1]:
                    pair_lists[key] = [float(x) for x in ps]
                if strict:
                    if min(counts) < 0 or sum(counts) != key[1] or key[1] < 1:
                        raise ValueError(f"Invalid legacy pair counts in {fp}")
                    exact = (sum(pair_lists[key]) / key[1]) if key in pair_lists else \
                        (counts[0] + 0.5 * counts[1]) / key[1]
                    if "score" in row and not math.isclose(float(row["score"]), exact, abs_tol=1e-6):
                        raise ValueError(f"Legacy row cannot reconstruct the exact paired score in {fp}")
                    if key in seen_ranges and seen_ranges[key] != counts:
                        raise ValueError(f"Conflicting legacy pair range {key} in {fp}")
                if key in seen_ranges:
                    entry = {"from": key[0], "pairs": key[1], "files": [range_files[key][-1], fp]}
                    if seen_ranges[key] == counts:
                        duplicates.append(entry)
                    else:
                        entry["counts"] = [list(seen_ranges[key]), list(counts)]
                        conflicts.append(entry)
                seen_ranges[key] = counts
                range_files.setdefault(key, []).append(fp)
            elif "score" in row:
                fallback_scores.append((float(row["score"]), int(row.get("pairs", 1))))

    if not seen_ranges:
        if fallback_scores:
            tot_p = sum(p for _, p in fallback_scores)
            mean = sum(s * p for s, p in fallback_scores) / max(tot_p, 1)
            return {"files": len(files), "pairs": tot_p, "score": mean, "ok": False,
                    "problems": ["rows carry no pair ranges (sweep_split_loss), so coverage cannot be checked"]}
        raise ValueError(f"No scorable JSON rows found in {files[:3]}{'...' if len(files) > 3 else ''}")

    # coverage by pair number
    cover: dict[int, int] = {}
    for start, count in seen_ranges:
        for i in range(start, start + count):
            cover[i] = cover.get(i, 0) + 1
    overlapped = sorted(i for i, c in cover.items() if c > 1)
    overlaps = []
    ranges = sorted(seen_ranges)
    for a in range(len(ranges)):
        for b in range(a + 1, len(ranges)):
            (s1, c1), (s2, c2) = ranges[a], ranges[b]
            if s2 >= s1 + c1:
                break
            overlaps.append({"a": [s1, s1 + c1], "b": [s2, s2 + c2],
                             "files": [range_files[ranges[a]][-1], range_files[ranges[b]][-1]]})
    if strict and overlaps:
        raise ValueError("Overlapping legacy pair ranges")
    lo_id, hi_id = min(cover), max(cover) + 1
    if first_pair is not None and pair_count is not None:
        lo_id, hi_id = int(first_pair), int(first_pair) + int(pair_count)
    missing = [i for i in range(lo_id, hi_id) if i not in cover]
    outside = sorted(i for i in cover if i < lo_id or i >= hi_id)

    sw = sum(v[0] for v in seen_ranges.values())
    sp = sum(v[1] for v in seen_ranges.values())
    lo = sum(v[2] for v in seen_ranges.values())
    n = sw + sp + lo
    if n == 0:
        raise ValueError(f"Zero pairs aggregated from {len(files)} files")
    exact = all(k in pair_lists for k in seen_ranges)  # exp 245: every range carries its per-pair scores
    if exact:
        allp = [x for k in seen_ranges for x in pair_lists[k]]
        mean = sum(allp) / n
        var = sum((x - mean) ** 2 for x in allp) / (n - 1) if n > 1 else 0.0
    else:
        mean = (sw + 0.5 * sp) / n
        var = (sw * (1.0 - mean) ** 2 + sp * (0.5 - mean) ** 2 + lo * mean ** 2) / (n - 1) if n > 1 else 0.0
    ci95 = 1.96 * math.sqrt(var / n) if n > 1 else 0.0

    problems = []
    if conflicts:
        problems.append(f"{len(conflicts)} pair ranges appear twice with different results (last kept)")
    if overlaps:
        problems.append(f"{len(overlaps)} overlapping pair ranges: {len(overlapped)} pairs counted more than once")
    if missing:
        where = "expected range" if pair_count is not None else "covered span"
        problems.append(f"{len(missing)} pairs missing in the {where} [{lo_id}, {hi_id}): "
                        + ", ".join(f"{a}-{b - 1}" for a, b in _spans(missing)[:8]))
    if outside:
        problems.append(f"{len(outside)} pairs outside the expected range [{lo_id}, {hi_id})")
    if len(seeds) > 1:
        problems.append(f"files mix seeds {sorted(seeds, key=str)}")
    if len(settings) > 1:
        problems.append(f"files mix {len(settings)} different comparisons (search or match settings differ)")
    if len(builds) > 1:
        problems.append(f"rows come from {len(builds)} different builds")
    return {
        "files": len(files),
        "pairs": n,
        "sweep": sw,
        "split": sp,
        "loss": lo,
        "score": mean,
        "exact_pair_scores": exact,
        "ci95": ci95,
        "lower_ci95": mean - ci95,
        "upper_ci95": mean + ci95,
        "ranges": len(seen_ranges),
        "span": [lo_id, hi_id],
        "duplicate_ranges": duplicates,
        "conflicting_ranges": conflicts,
        "overlapping_ranges": overlaps,
        "missing_pairs": len(missing),
        "missing_spans": _spans(missing),
        "outside_pairs": len(outside),
        "seeds": sorted(seeds, key=str),
        "path_variants": len(identities),
        "builds": [list(b) for b in sorted(builds, key=str)],
        "problems": problems,
        "ok": not problems,
    }


def evaluate_gate(gate: dict[str, Any], log_path: Path | None, root: Path = ROOT) -> dict[str, Any]:
    """Evaluate a post-job screening gate. Returns {passed, observed, threshold, op, details}."""
    src = gate["source"]
    op_name = gate["op"]
    if op_name not in OPS:
        raise ValueError(f"Unsupported gate op '{op_name}'")
    threshold = float(gate["threshold"])
    metric = gate.get("metric", "score")
    details: dict[str, Any] = {}

    if src == "json":
        p = resolve_path(gate["path"], root)
        obj = json.loads(p.read_text())
        observed = float(_get_dotted(obj, metric))
    elif src == "jsonl_last":
        p = resolve_path(gate["path"], root)
        lines = [ln.strip() for ln in p.read_text().splitlines() if ln.strip()]
        if not lines:
            raise ValueError(f"Empty JSONL file: {p}")
        obj = json.loads(lines[-1])
        observed = float(_get_dotted(obj, metric))
    elif src == "pair_jsonl":
        _organic = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _organic not in sys.path:
            sys.path.insert(0, _organic)
        from pair_results import read_records, summarize

        files = sorted(glob.glob(str(resolve_path(gate["path"], root))))
        first = int(gate.get("first_pair", 0))
        count = int(gate["pair_count"])
        if count < 1 or first < 0:
            raise ValueError("invalid expected pair range")
        details = summarize(read_records(files), gate["manifest"], range(first, first + count))
        if not details["complete"]:
            return {"passed": False, "observed": details["score"], "threshold": threshold,
                    "op": op_name, "reason": "incomplete pair coverage", "details": details}
        observed = float(details[metric])
    elif src == "jsonl_agg":
        # Exp 196: fail closed. A gate names how much evidence it needs (min_pairs and/or first_pair + pair_count);
        # missing files, too few pairs, overlapping or conflicting ranges, mixed seeds or settings, and (with
        # pair_count) missing pairs all fail with the reason.
        def closed(reason: str, observed: float | None = None, details: Any = None) -> dict[str, Any]:
            return {"passed": False, "observed": observed, "threshold": threshold, "op": op_name,
                    "reason": reason, "details": details or {}}

        min_pairs = gate.get("min_pairs")
        pair_count = gate.get("pair_count")
        first_pair = int(gate.get("first_pair", 0)) if pair_count is not None else None
        if min_pairs is None and pair_count is None:
            return closed("gate names no min_pairs or pair_count, so any amount of evidence would pass")
        try:
            agg = aggregate_playout_jsonl(gate["path"], root, strict=bool(gate.get("strict", False)),
                                          first_pair=first_pair,
                                          pair_count=int(pair_count) if pair_count is not None else None)
        except FileNotFoundError as exc:
            return closed(f"no match files: {exc}")
        details = agg
        observed = float(agg[metric])
        need = int(min_pairs) if min_pairs is not None else int(pair_count)
        if agg.get("pairs", 0) < need:
            return closed(f"insufficient pairs ({agg.get('pairs', 0)} < {need})", observed, details)
        # missing pairs inside the covered span are reported, but only fail a gate that names its expected range
        # (pair_count); with min_pairs alone, the count above is the guard (Kaggle shards cut by their time cap)
        hard = [p for p in agg.get("problems", []) if pair_count is not None or " pairs missing in the " not in p]
        if hard:
            return closed("evidence problems: " + "; ".join(hard), observed, details)
    elif src == "stdout_regex":
        target = resolve_path(gate["path"], root) if gate.get("path") else log_path
        if target is None or not target.exists():
            raise FileNotFoundError(f"Gate log file missing: {target}")
        text = target.read_text()
        matches = re.findall(gate["pattern"], text)
        if not matches:
            raise ValueError(f"Regex '{gate['pattern']}' did not match in {target}")
        last = matches[-1]
        observed = float(last[0] if isinstance(last, tuple) else last)
    else:
        raise ValueError(f"Unsupported gate source '{src}'")

    passed = bool(OPS[op_name](observed, threshold))
    return {
        "passed": passed,
        "observed": round(observed, 6),
        "threshold": threshold,
        "op": op_name,
        "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    """python3 -m organic.expq.gates 'organic/runs/<exp>/**/X_*_s<seed>.jsonl' [--first N --count M] [--strict]"""
    import argparse

    ap = argparse.ArgumentParser(description="One seed's match files -> score, 95% range and evidence checks (exp 196)")
    ap.add_argument("pattern", nargs="+", help="glob(s) or files of one seed's playout_eval.py rows")
    ap.add_argument("--first", type=int, default=None)
    ap.add_argument("--count", type=int, default=None)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--full", action="store_true", help="print every duplicate/overlap entry")
    a = ap.parse_args(argv)
    files = sorted({f for p in a.pattern for f in glob.glob(str(resolve_path(p, ROOT)), recursive=True)})
    if not files:
        print(f"no files match {a.pattern}", file=sys.stderr)
        return 2
    ev = seed_evidence(files, strict=a.strict, first_pair=a.first if a.count is not None else None,
                       pair_count=a.count)
    if not a.full:
        for k in ("duplicate_ranges", "conflicting_ranges", "overlapping_ranges"):
            ev[k] = len(ev.get(k, []))
        ev["missing_spans"] = ev.get("missing_spans", [])[:20]
    print(json.dumps(ev, indent=1))
    return 0 if ev.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
