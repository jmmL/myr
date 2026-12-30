#!/bin/bash
# Exp 325's Mac profile: where processor time goes in MH3 self-play and searched play, with Go's profiler, today's
# library (305: the only one the Mac holds, so without 310's search speed-ups) and the MH3 bot's network (301's K2). Through the queue, alone on the Mac, about 10 minutes. No GPU timeline:
# the learner is not traced here. No memory bandwidth measurement.
#   bash organic/run_325_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/325-mac
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-10}; N=${N%.*}
K2=organic/runs/301-mh3-joint-more/K2/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
export CORES=$N ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
mkdir -p "$OUT"
cp "$K2" "$OUT/k2.pt"
ORGANIC_LIB=organic/liborganic-305.dylib $PY - "$OUT/k2.pt" <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, "organic")
from env import Env
from export_go import export
from model import load
pool = Path("draft-zero/data/gorge/pool.tsv")
deck = pool.parent / "decks" / (pool.read_text().splitlines()[1].split("\t")[0] + ".json")
env = Env([deck, deck], batch=1)
export(load(sys.argv[1], env.spec, env.cards()).eval(), Path(sys.argv[1]).with_suffix(".orgw"))
PYEOF
rm -rf "$OUT/selfplay-pprof" "$OUT/search-pprof"; mkdir -p "$OUT/selfplay-pprof" "$OUT/search-pprof"
# self-play first: it is the shorter and stands alone if the search part fails
ORGANIC_LIB=organic/liborganic-305.dylib ORGANIC_LEANROW=1 $PY organic/bench_325.py "$OUT/k2.orgw" "$OUT/selfplay.json" $MH3 $FDN \
  --rounds 1500 --warm 30 --pprof "$PWD/$OUT/selfplay-pprof"
ORGANIC_LIB=organic/liborganic-305.dylib NO_SPEEDUPS=1 $PY organic/search_325.py mh3 "$OUT/k2.orgw" "$OUT/search.json" --games "$N" --secs 180 --warm 60 \
  --pprof "$PWD/$OUT/search-pprof"
rm -rf "$OUT/belief" "$OUT/k2.pt"
