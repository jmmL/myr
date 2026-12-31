"""Offline c2 asset check, paired schedule and timing analysis."""
import argparse
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESOLVED = "organic/bots/resolved/c2.json"
PINS = {
    RESOLVED: "ce315f79677985ad2f38224b81b7c9edbade745614947c9c6af20d6258bfbbf3",
    "organic/bots/c2.json": "cb223f998e6d3361f20a4538c5cb66d272ee68a6c5e9f3133f70fff87be72ef9",
    "organic/imagined/fdn.tsv.gz": "a324d295b2c669ee57ee6673a97e0723948326213c9e8435481bd09f85ac5e4d",
    "organic/imagined/mh3.tsv.gz": "bb20ae105b86c9d16c2d31942d2dfadd9c2d6cf9a713f7df8195e613d8de9c5a",
}
WEIGHTS = {"fdn_search": .30, "mh3_search": .30, "fdn_raw": .15,
           "mh3_raw": .15, "inference": .10}
BLOCKS = 12
T95 = 2.201  # two-sided Student t, 11 degrees of freedom


def check(root):
    pins = PINS.copy()
    for config in json.loads((root / RESOLVED).read_text())["sets"].values():
        for asset in config["files"].values():
            pins[asset["path"]] = asset["sha256"]
    for code in ("fdn", "mh3"):
        prefix = f"organic/pools/bo1-dec27/{code}"
        pins[prefix + ".tsv.gz"] = json.loads((root / (prefix + ".report.json")).read_text())["sha256"]
    for name, expected in pins.items():
        path = root / name
        if not path.is_file() or not path.stat().st_size:
            yield f"missing or empty: {name}"
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            yield f"hash mismatch: {name}"


def schedule():
    names = list(WEIGHTS)
    rows = []
    for block in range(BLOCKS):
        offset = block % len(names)
        for name in names[offset:] + names[:offset]:
            order = ["base", "trial"] if block % 2 == 0 else ["trial", "base"]
            rows.append(dict(block=block, workload=name, seed=64102 + block, order=order))
    return rows


def score(rows):
    expected = schedule()
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise ValueError("expected one complete confirmation schedule")
    logs = {name: [] for name in WEIGHTS}
    for i, (row, spec) in enumerate(zip(rows, expected)):
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in spec.items()):
            raise ValueError(f"row {i}: schedule mismatch")
        for arm in spec["order"]:
            data = row.get(arm)
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError(f"row {i}: failed or missing {arm}")
            for field in ("elapsed_ns", "units"):
                value = data.get(field)
                if type(value) is not int or value <= 0:
                    raise ValueError(f"row {i}: invalid {arm} {field}")
            trace = data.get("trace")
            if not isinstance(trace, str) or not re.fullmatch("[0-9a-f]{64}", trace):
                raise ValueError(f"row {i}: invalid trace")
        a, b = row["base"], row["trial"]
        if a["units"] != b["units"] or a["trace"] != b["trace"]:
            raise ValueError(f"row {i}: work or trace mismatch")
        logs[spec["workload"]].append(math.log(a["elapsed_ns"] / b["elapsed_ns"]))

    # Keep correlations within a block. Five timings are not five replicates.
    blocks = [sum(w * logs[k][i] for k, w in WEIGHTS.items()) for i in range(BLOCKS)]
    mean = statistics.mean(blocks)
    margin = T95 * statistics.stdev(blocks) / math.sqrt(BLOCKS)
    speeds = {k: math.exp(statistics.mean(v)) for k, v in logs.items()}
    passed = mean >= math.log(1.01) and mean > margin and min(speeds.values()) >= 1 / 1.02
    return dict(speedup=math.exp(mean), ci95=[math.exp(mean - margin), math.exp(mean + margin)],
                workloads=speeds, timing_pass=passed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("schedule")
    commands.add_parser("score").add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "check":
            errors = list(check(ROOT))
            print("\n".join(errors) or "c2 file checks passed")
            return int(bool(errors))
        if args.command == "schedule":
            print(json.dumps(schedule(), indent=2))
            return 0
        result = score(json.loads(args.file.read_text()))
        print(json.dumps(result, indent=2))
        return int(not result["timing_pass"])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
