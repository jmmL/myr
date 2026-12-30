#!/bin/bash
# Exp 214 (redesigned 19 Dec to test 214 first): a8 at EQUAL TIME vs the crown, before any crowning.
# 225 showed a8 (a7 + 200's opening rules + 202's look-ahead imagined games, cap 64) beats the crown 0.536 at 500 pairs
# but spends ~4x the crown's time per searched move. 214 asks whether a8 still wins at EQUAL TIME.
# Library: gorge claude/214-a8-sel = the a8 bundle (56d190d654) + exp 209's selective look (c8d89a1626).
#   Screen (time_214.py; both seats the same search, same deals): a8's cheaper arms (209's selective look, lower caps)
#     stay >= 1.6x the crown, because the stop rule rarely reaches the cap. So equal time goes the other way: the crown
#     gets a8's time, its stop rule off at CROWN_CAP worlds (the cap whose time matches a8's; mix arm checks it).
#   Match: a8 exactly as in 225 (full look, cap 64, 200's opening rules) vs that crown, 1,500 held-out seat-swapped
#     pairs, seed 22140, one look at 750 (stop only on a 99% range clear of 0.50); keep if the 95% low end is above 0.50.
#   bash organic/run_214.sh screen   # timing screen -> $OUT/screen/pick.json (quiet machine)
#   bash organic/run_214.sh search   # Kaggle: PAIRS=lo-hi + [PAIR_START, PAIR_END), 2 procs x CORES/2
#   bash organic/run_214.sh interim  # look at ~750
#   bash organic/run_214.sh final    # 1,500: s/result.json
#   bash organic/run_214.sh macbuild # Mac: worktree wt-214 at gorge claude/214-a8-sel 6ab84eb0ea (+ PoMsHist timing),
#                                    #   organic/liborganic-214.dylib
#   bash organic/run_214.sh mactime  # Mac, exclusive: per-move wall time at deployment (one game at a time, all
#                                    #   cores): the crown as deployed (cap 144), a8 as tested (full look, cap 64),
#                                    #   a8 with 209's selective look (cap 64); mean/p50/p95/p99 vs the 1 s budget
set -euo pipefail
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-214.dylib}
export DECK_RESULTS=${DECK_RESULTS:-0}
OUT=${OUT:-organic/runs/214-a8-search-budget}
PY=${PY:-draft-zero/.venv/bin/python}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
OR=organic/runs/200-mulligan/open_fit/open_rule.json
BR=organic/runs/200-mulligan/bottom_fit/bottom_rule.json
PICK=organic/runs/202-lookahead-player/s1/pick.json
RULE=organic/runs/209-lookahead-anatomy/rule.json
SCREEN=$OUT/screen/pick.json
S=$OUT/s; mkdir -p $S
match() {  # a8 exactly as in 225 (full look, cap 64, 200's rules) vs the crown given a8's time per move:
  # the crown's search with its stop rule off (every move plays all CROWN_CAP worlds), CROWN_CAP from the timing screen.
  $PY organic/look_202.py search --pick $PICK --cap 64 --crown-cap ${CROWN_CAP:-51} --opp-stop-z 0 --pairs 1500 \
    --seed 22140 --extra "{\"open_rule\": [\"$OR\"], \"bottom_rule\": [\"$BR\"]}" "$@"
}
case "${1:?screen|search|interim|final|macbuild|mactime}" in
  macbuild)
    REV=6ab84eb0ea; ROOT=$PWD; WT=$ROOT/wt-214
    git -C gorge-dz cat-file -e $REV^{commit} 2>/dev/null || git -C gorge-dz fetch private gorge/claude/214-a8-sel
    [ -d "$WT" ] || git -C gorge-dz worktree add -b claude/214-a8-sel "$WT" $REV
    cd "$WT"; git log --oneline -1
    export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=${CORES:-2}
    go vet ./organic/
    go build -trimpath -buildvcs=false -buildmode=c-shared -o "$ROOT/organic/liborganic-214.dylib.tmp" ./organic/cmd/liborganic
    for k in PoMsHist playout_look_tau open_rule look_rule; do
      grep -q $k "$ROOT/organic/liborganic-214.dylib.tmp" || { echo "library lacks $k" >&2; exit 1; }
    done
    mv "$ROOT/organic/liborganic-214.dylib.tmp" "$ROOT/organic/liborganic-214.dylib"; rm -f "$ROOT"/organic/liborganic-214.dylib*.h
    mkdir -p "$ROOT/$OUT"; echo "{\"lib\": \"organic/liborganic-214.dylib\", \"gorge\": \"$(git rev-parse --short=10 HEAD)\"}" | tee "$ROOT/$OUT/build.json" ;;
  mactime)
    $PY organic/time_214.py --latency --pick $PICK --rule $RULE --pairs ${TIME_PAIRS:-2} --go-threads $N \
      --arms ${ARMS:-crown144,full64} --order x --out $OUT/mactime || true
    cat $OUT/mactime/pick.json ;;
  screen)
    # 1) a8's arms vs the crown (cap cuts barely cut a8's time: the stop rule rarely reaches the cap);
    # 2) the crown with its stop rule off at several caps, and a8 vs that crown as the match plays it.
    $PY organic/time_214.py --pick $PICK --rule $RULE --pairs ${SCREEN_PAIRS:-6} --go-threads ${GO_THREADS:-2} \
      --arms crown64,full64,sel64,sel48,sel32,sel24,full32,crown64 --order sel64,sel48,sel32,sel24,full32 \
      --out $OUT/screen || true
    $PY organic/time_214.py --pick $PICK --rule $RULE --pairs ${SCREEN_PAIRS:-6} --go-threads ${GO_THREADS:-2} \
      --arms crown64,crown64z0,crown48z0,mix64z048 --order x --out $OUT/screen2 || true ;;
  search)
    base=${PAIRS%%-*}
    lo=$(( base + ${PAIR_START:-0} )); hi=$(( base + ${PAIR_END:-${PAIRS##*-}} ))
    mid=$(( (lo + hi) / 2 )); H=$(( N / 2 > 0 ? N / 2 : 1 ))
    run() { CORES=$H match --hours ${HOURS:-5.5} --go-threads $H "$@"; }
    run --from $lo --to $mid --out $S/search_${lo}_${mid}.jsonl > $S/search_${lo}.log 2>&1 &
    p1=$!
    run --from $mid --to $hi --out $S/search_${mid}_${hi}.jsonl > $S/search_${mid}.log 2>&1 &
    p2=$!
    tail -f $S/search_${lo}.log $S/search_${mid}.log --pid $p2 2>/dev/null | grep --line-buffered PROGRESS || true
    wait $p1 || true; wait $p2 ;;
  interim)
    $PY organic/look_202.py read --look interim --kaggle-dir $OUT/kaggle --min-pairs ${MIN_PAIRS:-700} --out $S/interim.json ;;
  final)
    $PY organic/look_202.py read --look final --kaggle-dir $OUT/kaggle --min-pairs ${MIN_PAIRS:-1450} --out $S/result.json ;;
esac
