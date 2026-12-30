#!/bin/bash
# Exp 228: MH3 joins the training pipeline. Gorge = the MH3 engine branch (organic-local 1a92c139f0) +
# organic/patches/mh3-union.patch (exp 217 union pool + setaudit + cards_compat chain, exp 227 card inputs + panic
# recovery, pool fdnblbmh3 = fdnblb + MH3 appended). Only run by the queue.
#   build      worktree wt-228, make dirac-tables, ids prefix checks, 4 Go tests, bin/setaudit, organic/liborganic-228.dylib
#   audit      setaudit on fdnblbmh3 (+ fdnblb) -> OUT/audit
#   census     MH3 17Lands decks judged on fdnblbmh3 (gate 95% slots, 5,000 playable) -> OUT/census.*, deck pool
#              draft-zero/data/gorge-mh3/ (10% eval by draft-id hash)
#   deckcheck  MH3 decks the engine refuses alone are dropped; 20,000 random pairs measured -> deckcheck.json
#   pad        219 A: fdn -> fdnblbmh3 (A-fbm) and A-fdnblb -> fdnblbmh3 then card_x+plctr (A-x-fbm); Go exports
#   smoke      A on fdn vs A-fbm on fdnblbmh3 (FDN identity) + 40 BLB games; then 40 MH3 games of A-x-fbm
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
OUT=$ROOT/organic/runs/228-mh3-pool
BASE=a89a6bfda0   # MH3 engine tip 20 Dec ~06:20 (ev6 + 8f60d2ce2f pairing refusal); engine thread: 95.6%, 7,428 decks
WT=$ROOT/wt-228d   # wt-228 / b / c: earlier bases 0d8c75f7d0 / 893f00696c / 1a92c139f0
LIB=organic/liborganic-228.dylib
PY=${PY:-draft-zero/.venv/bin/python}
A=organic/runs/219-id-dropout/A/final.pt
AFB=organic/runs/217-set-census/A-fdnblb/final.pt
mkdir -p "$OUT"
N=${CORES:-4}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
case "${1:-}" in
build)
  if [ ! -d "$WT" ]; then git -C gorge-dz worktree add -b claude/mh3-union-d "$WT" $BASE; fi
  cd "$WT"
  if ! git log --oneline -1 | grep -q "exp 228"; then
    git apply --index "$ROOT/organic/patches/mh3-union.patch"
    git commit -q -m "organic: exp 228 MH3 pipeline on the MH3 engine branch: exp 217 union pool (fdnblb, setaudit, cards_compat chain), exp 227 card inputs and panic recovery, pool fdnblbmh3 (fdnblb + MH3 appended)

"
  fi
  [ -e .cards ] || ln -s ../gorge-up/.cards .cards
  export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N
  make dirac-tables
  for p in fdnblb fdnblbmh3; do
    if ! git diff --quiet -- dirac/cardset/pools/$p/ids.tsv; then
      git add dirac/cardset/pools/$p/ids.tsv
      git commit -q -m "organic: exp 228 $p ids.tsv as kgen assigned it (earlier ids unchanged)

"
      CHANGED=1
    fi
  done
  [ -z "${CHANGED:-}" ] || make dirac-tables   # the key embeds the committed ids
  head -n "$(wc -l < dirac/cardset/pools/fdn/ids.tsv)" dirac/cardset/pools/fdnblb/ids.tsv | cmp -s - dirac/cardset/pools/fdn/ids.tsv \
    || { echo "fdnblb ids.tsv does not start with fdn's" >&2; exit 1; }
  head -n "$(wc -l < dirac/cardset/pools/fdnblb/ids.tsv)" dirac/cardset/pools/fdnblbmh3/ids.tsv | cmp -s - dirac/cardset/pools/fdnblb/ids.tsv \
    || { echo "fdnblbmh3 ids.tsv does not start with fdnblb's" >&2; exit 1; }
  go vet ./organic/ ./organic/cmd/liborganic ./organic/cmd/setaudit
  go test -run 'TestUnionPoolKeepsFDN|TestCardsXStableAcrossPools|TestMH3PoolKeepsFDNBLB|TestStepRecoversEnginePanic' -count=1 -v \
    -timeout 20m ./organic/ > "$OUT/test.log" 2>&1 || { head -80 "$OUT/test.log"; exit 1; }
  grep -E "_test.go|^--- |^ok|FAIL" "$OUT/test.log" | tail -10
  mkdir -p "$OUT/bin"
  go build -trimpath -buildvcs=false -o "$OUT/bin/setaudit" ./organic/cmd/setaudit
  go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/$LIB.tmp" ./organic/cmd/liborganic
  mv "$ROOT/$LIB.tmp" "$ROOT/$LIB"; rm -f "$ROOT/$LIB.h" "$ROOT/$LIB.tmp.h"
  echo "{\"lib\": \"$LIB\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\", \"base\": \"$BASE\"}" | tee "$OUT/build.json"
  for i in 1 2 3 4; do git push private claude/mh3-union-d:refs/heads/gorge/claude/mh3-union-d && break || sleep $((i*10)); done
  ;;
audit)
  export GORGE_CARDS=$WT/.cards GOMAXPROCS=1
  mkdir -p "$OUT/audit"
  for p in fdnblbmh3 fdnblb; do
    "$OUT/bin/setaudit" -pool $p -ref fdn -out "$OUT/audit" > "$OUT/audit/$p.log" 2>&1 || { cat "$OUT/audit/$p.log"; exit 1; }
    python3 -c "import json; d=json.load(open('$OUT/audit/$p.audit.json')); print('$p', d['cards'], d['counts'], 'dup_groups', d['dup_groups'])"
  done
  ;;
census)
  CORES=$N $PY organic/census_217.py --sets MH3 --out organic/runs/228-mh3-pool --write-pool MH3 --pool-map MH3=fdnblbmh3
  ;;
deckcheck)
  ORGANIC_LIB=$LIB ORGANIC_SET=fdnblbmh3 GORGE_CARDS=$WT/.cards CORES=1 \
    $PY organic/deckcheck_220.py draft-zero/data/gorge-mh3/pool.tsv --cross 20000 --apply
  ;;
pad)
  export ORGANIC_LIB=$LIB GORGE_CARDS=$WT/.cards CORES=$N
  $PY organic/pad_217.py "$A" "$OUT/A-fbm/final.pt" --from fdn --to fdnblbmh3
  ORGANIC_SET=fdnblbmh3 $PY organic/export_go.py "$OUT/A-fbm/final.pt"
  $PY organic/pad_217.py "$AFB" "$OUT/A-fb-pad/final.pt" --from fdnblb --to fdnblbmh3
  ORGANIC_SET=fdnblbmh3 $PY organic/convert_227.py "$OUT/A-fb-pad/final.pt" "$OUT/A-x-fbm/final.pt" --card-x --plctr
  ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 $PY organic/export_go.py "$OUT/A-x-fbm/final.pt"
  ;;
smoke)
  export ORGANIC_LIB=$LIB GORGE_CARDS=$WT/.cards CORES=1
  $PY organic/smoke_217.py "$A" "$OUT/A-fbm/final.pt" --set fdnblbmh3 --pairs 64 --blb-games 40 --out "$OUT/smoke_fdn.json"
  MH=draft-zero/data/gorge-mh3
  ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 $PY - "$OUT/A-x-fbm/final.pt" "$MH/pool.tsv" "$OUT/smoke_mh3.json" <<'PYEOF'
import json, sys
from pathlib import Path
import numpy as np, torch
sys.path.insert(0, "organic")
from env import OPP_SELF, Env
from model import load, to_tensors
net, pool, out = sys.argv[1:4]
rows = [l.split("\t") for l in Path(pool).read_text().splitlines()[1:]]
decks = [Path(pool).parent / "decks" / f"{r[0]}.json" for r in rows if r[1] == "eval"][:64]
env = Env(decks, batch=40, seed=22801, opp=OPP_SELF)
m = load(net, env.spec, env.cards()).eval()
gen = torch.Generator().manual_seed(22801)
obs, acts, ended, turns, energy, steps = env.reset(), np.zeros(40, np.int32), 0, 0, 0, 0
with torch.inference_mode():
    while ended < 40 and steps < 20000:
        idx = np.nonzero(obs["active"])[0]
        acts[:] = 0
        if len(idx):
            lg, _ = m(to_tensors(obs, idx, "cpu"))
            acts[idx] = torch.multinomial(torch.softmax(lg.float(), -1), 1, generator=gen).squeeze(1).numpy()
            energy += int((obs["glo_f"][idx, 16:22] != 0).any(1).sum())
        obs = env.step(acts)
        steps += 1
        e = obs["end_game"] >= 0
        ended += int(e.sum())
        turns += int(obs["end_turns"][e].sum())
st = env.stats()
env.close()
res = {"games": ended, "mean_turns": round(turns / max(ended, 1), 2), "decisions_with_counters": energy,
       "panics": st.get("Panics") if isinstance(st, dict) else None, "decks": len(decks)}
Path(out).write_text(json.dumps(res, indent=1))
print("[228] MH3 games", json.dumps(res), flush=True)
assert ended >= 40, "MH3 games did not end"
PYEOF
  ;;
*) echo "usage: run_228.sh build|audit|census|deckcheck|pad|smoke" >&2; exit 2 ;;
esac
