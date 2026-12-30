#!/usr/bin/env python3
"""Last step of build.sh: split the program into parts, add the page script, stamp the offline cache's version."""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves this folder out
from made import made, nets  # noqa: E402

PART = 2 * 1024 * 1024  # small enough that a broken download costs little


def part(out, name, data):
    h = hashlib.sha256(data).hexdigest()
    name = name.removesuffix(".bin") + f".{h[:12]}.bin"  # a new content is a new name: old and new cannot mix
    (out / name).write_bytes(data)
    return {"f": name, "n": len(data), "h": h}


wasm, js, out, base, engine = Path(sys.argv[1]).read_bytes(), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5])

parts = []
for i in range(0, len(wasm), PART):
    parts.append(part(out, f"engine.{i // PART}.bin", wasm[i : i + PART]))
(out / "engine.json").write_text(json.dumps({"parts": parts, "size": len(wasm)}))
for f in ("app.css", "worker.js", "load.js", "memfs.js", "corebench.js"):
    shutil.copy(js / f, out / f)
# One file, so that a page kept from an earlier version cannot get the one without the other.
# What played goes into each game of the history.
about = {**made(), "nets": nets()}
(out / "app.js").write_text(f"self.battlesphereMade = {json.dumps(about)};\n" + "".join((js / f).read_text() for f in ("facts.js", "history.js", "app.js")))
# The licences of what is inside.
shutil.copy(engine / "LICENSE", out / "LICENSE-gorge.txt")
shutil.copy(engine / "NOTICE", out / "NOTICE-gorge.txt")
# The card definitions are compiled from Forge's scripts (GPL-3.0): say so, and where those are.
shutil.copy(js.parent / "LICENSE-GPL-3.0.txt", out / "LICENSE-cards-GPL-3.0.txt")
lock = json.loads((engine / ".cards" / "cards.lock").read_text())
(out / "NOTICE-cards.txt").write_text(
    "The card definitions in data/common are compiled from Forge's card scripts, licensed GPL-3.0\n"
    f"(LICENSE-cards-GPL-3.0.txt). Source: {lock['repo']} at commit {lock['commit']},\n"
    f"folders {', '.join(lock['fetched_paths'])}.\n\n"
    "Decks and opponents' likely cards derive from 17Lands public data (https://www.17lands.com), CC BY 4.0.\n"
    "Unofficial fan content, not approved or endorsed by Wizards of the Coast.\n"
)

index = (out / "index.html").read_text()
head = f"""<link rel="stylesheet" href="{base}app.css" />
    <meta name="apple-mobile-web-app-capable" content="yes" />
    <meta name="mobile-web-app-capable" content="yes" />
    <script src="{base}app.js"></script>
    """
index = index.replace("<title>gorge</title>", "<title>Battlesphere</title>")
# The page script loads the game screen's script itself, once the server in the worker is up.
tag = re.search(r'<script type="module"[^>]*src="([^"]+)"[^>]*></script>', index)
screen = tag.group(1)[len(base) :]
index = index.replace(tag.group(0), f'<meta name="webapp-screen" content="{screen}" />\n    ' + head)
(out / "index.html").write_text(index)

# What this build is made of, for play/battlesphere.sh status.
(out / "version.json").write_text(json.dumps(made()) + "\n")

version = hashlib.sha256()
for p in sorted(out.rglob("*")):
    if p.is_file() and p.name != "sw.js":
        version.update(p.read_bytes())
(out / "sw.js").write_text((js / "sw.js").read_text().replace("__VERSION__", version.hexdigest()[:12]))
print(f"built {out}: {sum(p.stat().st_size for p in out.rglob('*') if p.is_file()) / 1e6:.0f} MB")
