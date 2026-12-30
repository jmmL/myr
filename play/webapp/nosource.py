#!/usr/bin/env python3
"""The program without its own Go source. The engine embeds the source of its card compiler and card tables (20 MB) only to
hash it, so that a program knows which card files are its own. The web app is one program with one set of files, and
is published: here the two hashes are worked out while building, and a -overlay for go build leaves the source out.

  nosource.py ENGINE WORK LINK    writes WORK/overlay.json; LINK is the path the build knows the engine by
"""
import json
import re
import subprocess
import sys
from pathlib import Path

engine, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
link = Path(sys.argv[3])
probe = work / "hashes_test.go"
probe.write_text('package cards_test\n\nimport (\n\t"fmt"\n\t"testing"\n\n\t"github.com/adams-shaun/gorge"\n'
                 '\t"github.com/adams-shaun/gorge/engine/cards"\n)\n\nfunc TestHashes(*testing.T) {\n'
                 '\tfmt.Println("HASHES", gorge.TableSourceHash(), cards.CompilerFingerprint)\n}\n')
(work / "probe.json").write_text(json.dumps({"Replace": {str(engine / "engine/cards/zz_hashes_test.go"): str(probe)}}))
said = subprocess.run(["go", "test", "-overlay", str(work / "probe.json"), "-count=1", "-run", "^TestHashes$", "-v", "./engine/cards"],
                      cwd=engine, check=True, capture_output=True, text=True).stdout
table, compiler = re.search(r"^HASHES ([0-9a-f]{64}) ([0-9a-f]{32})$", said, re.M).groups()


def edit(text, old, new):
    if text.count(old) != 1:
        sys.exit(f"nosource.py: expected once in the engine: {old!r}")
    return text.replace(old, new)


src = (engine / "tablesrc.go").read_text()
src = edit(src, "//go:embed dirac/kgen/*.go dirac/kop/*.go dirac/cardset/*.go dirac/cardset/pools", "//go:embed dirac/cardset/pools")
src, n = re.subn(r"^//go:embed engine/cards/\*\.go .*\n", "", src, flags=re.M)
if n != 1:
    sys.exit("nosource.py: the engine's own source is embedded in another way now")
src = edit(src, "func TableSourceHash() string { return sourceHash() }", f'func TableSourceHash() string {{ return "{table}" }}')
(work / "tablesrc.go").write_text(src)
(work / "fingerprint.go").write_text(
    "package cards\n\n// CompilerFingerprint is worked out while building the web app (play/webapp/nosource.py).\n"
    f'var CompilerFingerprint = "{compiler}"\n\n// CacheVersion is this build\'s IR cache schema version.\nfunc CacheVersion() int {{ return cacheVersion }}\n')
(work / "fingerprint_sources.go").write_text("package cards\n")
cards = link / "engine/cards"
(work / "overlay.json").write_text(json.dumps({"Replace": {
    str(link / "tablesrc.go"): str(work / "tablesrc.go"),
    str(cards / "fingerprint.go"): str(work / "fingerprint.go"),
    str(cards / "fingerprint_sources.go"): str(work / "fingerprint_sources.go"),
}}))
