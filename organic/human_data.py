"""Acquire the pinned, CC BY 4.0 17Lands replay mirror for FDN and MH3.

The original CSV endpoints returned HTTP 403 on 2026-12-21. TrevorJS's
normalized public Parquet mirror preserves the Arena identifiers and turn rows.
Premier Draft is the initial pilot; the full corpus also includes Traditional
Draft, Sealed and Traditional Sealed for each set.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import time
import urllib.request

REVISION = "766a56bbdb5ebe1ed4c0d3441df694c81ec9f774"
SOURCE = "https://huggingface.co/datasets/TrevorJS/17lands-corpus/resolve/" + REVISION
SIZES = {
    "FDN": {"replay_turns": 467624349, "replay_games": 26096981, "replay_hands": 16349906},
    "MH3": {"replay_turns": 430139872, "replay_games": 24891431, "replay_hands": 15843800},
}
EXTRA_SIZES = {
    "FDN": {
        "TradDraft": {"replay_turns": 71434878, "replay_games": 4413851, "replay_hands": 3042983},
        "Sealed": {"replay_turns": 23927946, "replay_games": 1457463, "replay_hands": 845098},
        "TradSealed": {"replay_turns": 3031027, "replay_games": 190499, "replay_hands": 114483},
    },
    "MH3": {
        "TradDraft": {"replay_turns": 64703466, "replay_games": 4254632, "replay_hands": 2904133},
        "Sealed": {"replay_turns": 20500515, "replay_games": 1350090, "replay_hands": 767672},
        "TradSealed": {"replay_turns": 3035730, "replay_games": 203180, "replay_hands": 118900},
    },
}


def download(relative: str, target: Path, size: int) -> dict:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.stat().st_size != size:
        partial = target.with_suffix(".partial")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(f"{SOURCE}/{relative}", timeout=60) as response, partial.open("wb") as out:
                    shutil.copyfileobj(response, out, length=1 << 20)
                if partial.stat().st_size != size:
                    raise IOError(f"Expected {size} bytes, got {partial.stat().st_size}")
                partial.replace(target)
                break
            except (OSError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    result = {"source": f"{SOURCE}/{relative}", "bytes": size, "sha256": digest, "path": str(target)}
    print(json.dumps(result), flush=True)
    return result


def acquire(out: Path, full=False):
    requests = [("ref/cards.parquet", out / "cards.parquet", 9066932)]
    for expansion, tables in SIZES.items():
        events = {"PremierDraft": tables}
        if full:
            events.update(EXTRA_SIZES[expansion])
        for event, sizes in events.items():
            directory = out / expansion if event == "PremierDraft" else out / expansion / event
            for table, size in sizes.items():
                relative = f"{table}/expansion={expansion}/event={event}/data.parquet"
                requests.append((relative, directory / f"{table}.parquet", size))
    if full:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            files = list(pool.map(lambda request: download(*request), requests))
    else:
        files = [download(*request) for request in requests]
    (out / "manifest.json").write_text(json.dumps({
        "attribution": "17Lands (CC BY 4.0), normalized by TrevorJS/17lands-corpus",
        "revision": REVISION, "files": files,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    acquire(args.out, args.full)


if __name__ == "__main__":
    main()
