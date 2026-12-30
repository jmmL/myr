#!/usr/bin/env bash
# Exp 294: frozen policy agreement and independent full-game continuations.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
OUT=$ROOT/organic/runs/294-human-vs-a8
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-4}; N=${N%.*}; [ "$N" -ge 1 ] || N=1
mkdir -p "$OUT"
A7=organic/runs/170-retrain-corrected/pick/final.pt
export_project() {
  "$PY" - "$1" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, 'organic')
from env import Env
from model import load
from export_go import export, parity
path = Path(sys.argv[1])
probe = Path('draft-zero/data/gorge/decks/FDN_top_00004_RG.json')
env = Env([probe, probe], batch=32, seed=29400)
model = load(path, env.spec, env.cards()).eval()
export(model, path.with_suffix('.orgw'))
parity(path.with_suffix('.parity.npz'), model, env)
env.close()
PY
}
case "${1:?build|prepare|agreement|FDN|MH3|summarize}" in
  build)
    BASE=501a5bdecc
    WT=$ROOT/wt-294
    if [ ! -d "$WT" ]; then git -C gorge-dz worktree add -b claude/294-fork-context "$WT" "$BASE"; fi
    if ! git -C "$WT" log -1 --format=%s | grep -q '294: log'; then
      git -C "$WT" apply "$ROOT/organic/patches/294-fork-context.patch"
      git -C "$WT" add organic/env.go organic/fork268.go organic/fork268_test.go
      git -C "$WT" -c user.name=mtg-rl -c user.email=mtg-rl@localhost commit -m '294: log visible context for disagreeing fork choices'
    fi
    [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
    cd "$WT"
    make dirac-tables
    go test -count=1 -timeout 30m -run 'TestFork268|TestFork294RawCandidate|TestForkConfigChecks' ./organic/ > "$OUT/build_tests.log" 2>&1
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/organic/liborganic-294.dylib.tmp" ./organic/cmd/liborganic
    mv "$ROOT/organic/liborganic-294.dylib.tmp" "$ROOT/organic/liborganic-294.dylib"
    git rev-parse HEAD > "$OUT/build_revision.txt"
    git push private claude/294-fork-context:refs/heads/gorge/claude/294-fork-context
    ;;
  prepare)
    export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-283.dylib}
    # Conversion uses only the frozen a7 model and zeros the player-counter
    # inputs a7 never observed. The MH3 extension also appends zero card IDs.
    ORGANIC_SET=fdn ORGANIC_PLCTR=0 "$PY" organic/convert_227.py "$A7" "$OUT/a7-fdn.pt" --plctr
    ORGANIC_SET=fdn ORGANIC_PLCTR=1 export_project "$OUT/a7-fdn.pt"
    ORGANIC_SET=fdn ORGANIC_PLCTR=0 "$PY" organic/pad_217.py "$A7" "$OUT/a7-joint-pad.pt" --from fdn --to fdnblbmh3
    ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=0 "$PY" organic/convert_227.py "$OUT/a7-joint-pad.pt" "$OUT/a7-joint.pt" --plctr
    ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 export_project "$OUT/a7-joint.pt"
    ;;
  agreement)
    "$PY" organic/compare_human_294.py agreement --games 600 --seed 29401
    ;;
  FDN|MH3)
    export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-294.dylib}
    SEED=29402; HOURS=1.4; [ "$1" = FDN ] || { SEED=29403; HOURS=2.4; }  # MH3 games are longer
    "$PY" organic/compare_human_294.py "$1" --games 64 --hours "$HOURS" --seed "$SEED" --cores "$N"
    ;;
  summarize)
    "$PY" organic/compare_human_294.py summarize
    "$PY" organic/compare_human_294.py report
    ;;
  *) exit 2 ;;
esac
