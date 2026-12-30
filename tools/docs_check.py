#!/usr/bin/env python3
"""Fail when a doc names other bots or another engine than organic/bots/current.json does.

    python3 tools/docs_check.py            list the disagreements (exit 1 if there are any)
    python3 tools/docs_check.py --write    rewrite the marked block in each doc from current.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCKS = ("README.md", "AGENTS.md", "CROWNED_BOT.md", "play/README.md")     # each carries the block
CLAIMS = BLOCKS + ("SETUP.md", "RESTORE.md", "experiments/README.md", "experiments/PROTOCOL.md", "experiments/COORDINATION.md")
START, END = "<!-- current-bots:start (written by tools/docs_check.py) -->", "<!-- current-bots:end -->"
# wording that names the Foundations bot in use
CLAIM = re.compile(r"(?i)(?:current (?:crown|champion)|crowned bot\*{0,2}|^## Current:)[ :]*`?([ac]\d+)\b", re.M)


def block(cur: dict) -> str:
    f, m = cur["foundations"], cur["mh3"]
    def shown(b):       # Battlesphere may play another bot
        return f"Battlesphere plays {b['battlesphere']['bot']}, `{b['play']}`" if "battlesphere" in b else f"`{b['play']}` in Battlesphere"
    rows = [f"- {label}: **{b['bot']}** (`{b['file']}`, exp {b['experiment']}, since {b['since']}; {shown(b)})"
            for label, b in (("Foundations", f), ("MH3", m))]
    return "\n".join([START, "**Bots in use:**", "", *rows, f"- Engine: {cur['engine']}", END])


def problems(root: Path = ROOT) -> list[str]:
    cur = json.loads((root / "organic/bots/current.json").read_text())
    out = []
    for side in ("foundations", "mh3"):
        if not (root / cur[side]["file"]).is_file():
            out.append(f"current.json names {cur[side]['file']}, which is missing")
    want = block(cur)
    for doc in BLOCKS:
        path = root / doc
        if not path.is_file() or want not in path.read_text():
            out.append(f"{doc}: its bots-in-use block is missing or differs from organic/bots/current.json")
    for doc in CLAIMS:
        path = root / doc
        for name in CLAIM.findall(path.read_text()) if path.is_file() else []:
            if name != cur["foundations"]["bot"]:
                out.append(f"{doc}: calls {name} the current bot; current.json says {cur['foundations']['bot']}")
    both = root / "play/battlesphere.json"
    if both.is_file():
        names = [b["name"] for b in json.loads(both.read_text())["bots"]]
        out += [f"play/battlesphere.json does not have {cur[side]['play']}" for side in ("foundations", "mh3") if cur[side]["play"] not in names]
    return out


def write(root: Path = ROOT) -> None:
    want = block(json.loads((root / "organic/bots/current.json").read_text()))
    for doc in BLOCKS:
        path = root / doc
        text = path.read_text()
        if START in text and END in text:
            text = text[:text.index(START)] + want + text[text.index(END) + len(END):]
        else:                                  # under the first heading
            head, _, rest = text.partition("\n")
            text = f"{head}\n\n{want}\n{rest}"
        path.write_text(text)


if __name__ == "__main__":
    if "--write" in sys.argv:
        write()
    found = problems()
    print("\n".join(found) or "docs agree with organic/bots/current.json")
    sys.exit(1 if found else 0)
