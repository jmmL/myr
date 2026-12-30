"""Reads organic/formats.json, the one list of the sets we play.

  python organic/formats.py pools      the folders of the sets' deck pools (run_sets.sh packs them)
"""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_ALL = json.loads((ROOT / "organic/formats.json").read_text())
ORGANIC_SET = _ALL["organic_set"]
FORMATS: dict[str, dict] = _ALL["sets"]
SETS = tuple(FORMATS)


def by_code(code: str) -> dict:
    """{} for a set that isn't listed (BLB, while its cards are being added)."""
    return next((f for f in FORMATS.values() if f["code"] == code), {})


def pool(s: str) -> Path:
    return ROOT / FORMATS[s]["pool"]


def train_pool(s: str) -> Path:
    """The pool table a trainer takes this set's decks from: its rows with the split "train" (train_a4.py --pools)."""
    return pool(s)


def pool_decks(s: str, split: str = "eval") -> list[Path]:
    p = pool(s)
    rows = [ln.split("\t") for ln in p.read_text().splitlines()[1:]]
    return [p.parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == split]


def table(path: Path) -> list[dict]:
    """A tab-separated table with a header line; lines that start with # are left out."""
    text = "".join(ln for ln in Path(path).read_text().splitlines(keepends=True) if not ln.startswith("#"))
    return list(csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))


if __name__ == "__main__":
    if sys.argv[1:] != ["pools"]:
        raise SystemExit(__doc__)
    print("\n".join(str(Path(FORMATS[s]["pool"]).parent) for s in SETS))
