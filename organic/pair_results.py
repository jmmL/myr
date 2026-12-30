"""Read pair records from orgmatch and reduce them without losing draws or retries."""
import argparse
import json
import math
import re
import statistics
from collections import Counter


def summarize(records, manifest=None, expected_ids=None):
    pairs = {}
    for record in records:
        key = record["manifest"]
        if not isinstance(key, str) or re.fullmatch(r"[a-f0-9]{64}", key) is None:
            raise ValueError("invalid comparison manifest")
        if manifest is None:
            manifest = key
        if key != manifest:
            raise ValueError("different comparison manifests")
        pair_id = record["pair_id"]
        games = record["games"]
        if type(pair_id) is not int or pair_id < 0 or len(games) != 2:
            raise ValueError(f"invalid pair {pair_id}")
        for game in games:
            score = game["score_twice"]
            end = game["end_code"]
            if type(score) is not int or (end, score) not in {(1, 0), (1, 2), (2, 1), (3, 1)}:
                raise ValueError(f"invalid game outcome in pair {pair_id}")
        if pair_id in pairs and pairs[pair_id] != games:
            raise ValueError(f"conflicting records for pair {pair_id}")
        pairs[pair_id] = games

    expected = None if expected_ids is None else set(expected_ids)
    if expected is not None and pairs.keys() - expected:
        raise ValueError("results contain unexpected pair IDs")
    missing = None if expected is None else sorted(expected - pairs.keys())
    scores = [sum(g["score_twice"] for g in games) / 4 for games in pairs.values()]
    scores_count = Counter(scores)
    n = len(scores)
    mean = statistics.mean(scores) if n else None
    ci95 = 1.96 * statistics.stdev(scores) / math.sqrt(n) if n > 1 else None
    return {
        "manifest": manifest,
        "pairs": n,
        "score": mean,
        "ci95": ci95,
        "lower_ci95": mean - ci95 if ci95 is not None else None,
        "upper_ci95": mean + ci95 if ci95 is not None else None,
        "pentanomial": [scores_count[i / 4] for i in range(5)],
        "missing_pair_ids": missing,
        "complete": None if missing is None else not missing,
        "end_codes": dict(Counter(g["end_code"] for games in pairs.values() for g in games)),
    }


def read_records(paths):
    for path in paths:
        with open(path) as stream:
            for line_no, line in enumerate(stream, 1):
                if line.strip():
                    try:
                        yield json.loads(line)
                    except ValueError as exc:
                        raise ValueError(f"{path}:{line_no}: {exc}") from exc


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--manifest")
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--count", type=int)
    args = ap.parse_args()
    if args.first < 0 or (args.count is not None and args.count < 0):
        ap.error("pair ranges must be nonnegative")
    expected = None if args.count is None else range(args.first, args.first + args.count)
    try:
        print(json.dumps(summarize(read_records(args.files), args.manifest, expected), indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
