#!/bin/bash
# Exp 247: next crown candidate, the extended look inside a8's search (experiments/2026-12-20_247_reply-look-search.md,
# design as amended in section 1b). Library liborganic-247.dylib from gorge claude/247-reply-look = claude/245-unify
# (25a112843d) + organic/patches/268-fork-canon-quiet.patch (268's fork screen, 267, 269) + look247.go. Config keys
# (per model, off by default, so a8 plays as crowned): look_ext [m0, m1]; look_ext_rule (kind -> top-probability
# threshold, 209's form; here 209's fitted rule with attackers at 0.95); look_ext_reply (opponent replies looked
# through, default 2); look_ext_combat_cap (12) / look_ext_stack_cap (6) greedy moves to finish combat / the stack.
#   bash organic/run_247.sh build    # job 247-build (Mac, 4 cores, ~30 min): worktree wt-247, Go tests, the library
#   bash organic/run_247.sh raw      # job 247-raw (Mac, whole machine): diagnostic, a7 + 202's look (tau 0.03 k 4) +
#                                    #   the extension vs 202's player, held-out pairs (RAW_PAIRS 10,000 or the wall cap)
#   bash organic/run_247.sh fork     # job 247-fork (Mac, whole machine): a8 + the extension vs a8 through 268's
#                                    #   coupled-fork screen (all decision kinds, seed 24701)
#                                    #   (not run: decided 21 Dec, section 1c)
#   bash organic/run_247.sh timing   # job 247-timing (Mac, exclusive): per-move ms vs a8 on the same deals, one game at
#                                    #   a time at arena threads (5); reports whether p99 < 1 s
#   bash organic/run_247.sh match    # job 247-match (Mac, whole machine): the deciding match vs a8, 1,000 pairs on the
#                                    #   sealed crowning decks, one look at 500 (organic/match_247.py)
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; WT=$ROOT/wt-247; OUT=organic/runs/247-reply-look-search
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
REV=${REV:-claude/247-reply-look}
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-247.dylib}
export DECK_RESULTS=${DECK_RESULTS:-0}
mkdir -p "$OUT"

rule_json() {  # 209's fitted rule (fork_268.finish_rule) with attackers looked at below 0.95 (amendment 1b)
  $PY -c "
import json, sys
sys.path.insert(0, 'organic')
from fork_268 import finish_rule
r = dict(finish_rule()); r['attackers'] = 0.95
print(json.dumps(r, sort_keys=True))"
}
cand_json() {  # model 0 (the candidate) gets the extension; extra keys (JSON object) merged on top
  local none='{}'
  $PY -c "
import json, sys
c = {'look_ext': [True, False], 'look_ext_rule': json.loads(sys.argv[1])}
c.update(json.loads(sys.argv[2]))
print(json.dumps(c, sort_keys=True))" "$(rule_json)" "${1:-$none}"
}

case "${1:?build|raw|fork|timing|match}" in
  build)
    git -C gorge-dz fetch -q private gorge/$REV
    R=$(git -C gorge-dz rev-parse "private/gorge/$REV")
    [ -d "$WT" ] || git -C gorge-dz worktree add -B $REV "$WT" "$R"
    cd "$WT"
    [ -e .cards ] || ln -s ../gorge-up/.cards .cards
    git log --oneline -5
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
    make dirac-tables >/dev/null
    go vet ./organic/ ./dirac/
    go test -count=1 -timeout 75m -v -run 'TestLook247|TestLookHiddenSwap|TestFork|TestLookRuleAndLog|TestLookCache251' \
      ./organic/ > "$ROOT/$OUT/build_tests.log" 2>&1 || { tail -60 "$ROOT/$OUT/build_tests.log"; exit 1; }
    grep -E "^(--- |ok|FAIL)|247" "$ROOT/$OUT/build_tests.log" | head -40
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/organic/liborganic-247.dylib.tmp" ./organic/cmd/liborganic
    for k in look_ext_rule look_ext_reply fork_finish_look_rule playout_look_tau open_rule look_cache_mb; do
      LC_ALL=C grep -aq $k "$ROOT/organic/liborganic-247.dylib.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$ROOT/organic/liborganic-247.dylib.tmp" "$ROOT/organic/liborganic-247.dylib"; rm -f "$ROOT"/organic/liborganic-247*.h
    echo "{\"lib\": \"organic/liborganic-247.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\"}" | tee "$ROOT/$OUT/build.json" ;;
  raw)
    # model 0: 202's player + the extension; model 1: 202's player (a7 policy, look tau 0.03, 4 re-dealt worlds)
    C=$(cand_json '{"look_tau": [0.03, 0.03], "look_k": 4}')
    echo "[247] raw cand $C"
    CORES=$N $PY organic/fork_268.py raw --out $OUT --arm raw --cand "$C" --pairs ${RAW_PAIRS:-10000} --seed 24702 \
      --chunk 250 --parallel $(( 4 * N )) --hours ${HOURS:-1.35} ;;
  fork)
    C=$(cand_json)
    echo "[247] fork cand $C"
    CORES=$N $PY organic/fork_268.py run --out $OUT --arm ext --cand "$C" --games ${GAMES:-3000} --hours ${HOURS:-1.6} \
      --seed 24701 --parallel $N --go-threads 2 ;;
  timing)  # reported, never a stop (section 1c): the match runs either way
    $PY organic/match_247.py timing --out $OUT/timing --cand "$(cand_json)" --pairs ${TIME_PAIRS:-6} --seed 24709 \
      --go-threads ${GO_THREADS:-5} ;;
  match)   # resumable; reset the job to go on after a wall cap
    $PY organic/match_247.py match --out $OUT/match --cand "$(cand_json)" --pairs ${PAIRS:-1000} --look 500 \
      --seed 24710 --workers $N --go-threads 1 --hours ${HOURS:-7} ;;
esac
