#!/bin/bash
# Exp 297 (experiments/2026-12-22_297_bundle-candidate.md): the bundle's engine on the Mac, and its timing.
# liborganic-297.dylib = gorge claude/305-seat-time ded9a0cb8c (today's engine) + organic/patches/297-engine: the slow-move
# record, 247's look, 279's playout_fair_share, 247's look under stall_skip, review fixes, and 310's speed switches
# (cache_key128, playout_drop_z), 309's look at unsure choices only. All off by default.
#   bash organic/run_297.sh build   # job 297-build: worktree wt-297, Go tests, the library
#   bash organic/run_297.sh same    # job 297-same: a8 (Foundations) and J2 (MH3) play the same games on 305's library and on 297's;
#                                   # then a8 again with 310's cache_key128 (a gate) and with
#                                   # playout_drop_z too (reported: it may change a move)
#   bash organic/run_297.sh time    # job 297-time: the bundle against BASE (default a8), both timed in the same games.
#                                   # WORLDS=n: fewer imagined worlds for the bundle; CAP=n: at most n moves to finish
#                                   # an imagined combat (now 4); ASKS=n: no new round after n network asks (now 10000). Own folder each
# The deciding match (organic/play_297.py), in this order:
#   bash organic/run_297.sh decks    # job 297-decks: Mac, light: 500 unseen decks from 17Lands' game file, each played once
#   bash organic/run_297.sh freeze   # job 297-freeze: needs the timing (at most 1.10x the base); BASE and WORLDS/CAP/ASKS as it had
#   bash organic/run_297.sh box      # job 297-box: Mac, light: the Kaggle package = engine297 + what the plan names
#   bash organic/run_297.sh play     # Kaggle CPU: pairs PAIR_START-PAIR_END of the block PAIRS=lo-hi, one pair a core
#   bash organic/run_297.sh read     # LOOK=2000|4000|6000: exits 1 when the match is over at that look
# Only ever started by the queue.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD; OUT=organic/runs/297-bundle-candidate; WT=$ROOT/wt-297; PY=${PY:-draft-zero/.venv/bin/python}
BASE_REV=ded9a0cb8c; TREE=cc55c0ec087f2b7b5795a74b89dd0fcd297a0749   # the tree the Linux tests ran on
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
OLD=$ROOT/organic/liborganic-305.dylib; NEW=$ROOT/organic/liborganic-297.dylib
J2=organic/runs/239-mh3-joint/J2/final.orgw
export DECK_RESULTS=${DECK_RESULTS:-0}
FAST310='"cache_key128": true, "playout_drop_z": [2, 2]'
mkdir -p "$OUT"
TIMED=$OUT/time${BASE:+-$(printf %s "$BASE" | tr -c 'A-Za-z0-9\n' _)}${WORLDS:+-w$WORLDS}${CAP:+-cap$CAP}${ASKS:+-asks$ASKS}
case "${1:?build|same|time|decks|freeze|box|play|read}" in
build)
  git -C gorge-dz fetch -q private gorge/claude/305-seat-time
  if [ ! -d "$WT" ]; then git -C gorge-dz worktree add --detach "$WT" $BASE_REV; fi
  [ -e "$WT/.cards" ] || ln -s ../gorge-up/.cards "$WT/.cards"
  cd "$WT"
  if [ "$(git write-tree)" != $TREE ]; then
    git checkout -q --detach $BASE_REV
    git apply --index "$ROOT"/organic/patches/297-engine/0*.patch
  fi
  [ "$(git write-tree)" = $TREE ] || { echo "$WT is not the tested tree" >&2; exit 1; }
  export CGO_ENABLED=1 GOFLAGS= GOMAXPROCS=$N GOTOOLCHAIN=go1.27.4
  make dirac-tables
  git diff --quiet -- dirac/cardset/pools || { echo "card ids moved: networks would misread cards" >&2; exit 1; }
  go vet ./organic/ ./organic/cmd/liborganic
  L=$ROOT/$OUT/build_tests.log
  T='TestSlowLog297|TestLook247|TestPlayoutFairShare279|TestStallSkipSearch298|TestStopsCounted298|TestFillStopped298|TestPlayoutWorkers|TestPlayoutBatch252|TestProf254|TestCanonCombat|TestSeenCardsStayInWorlds|TestWorldsHidden248|TestCacheKey128|TestCache310Full|TestDropRule310|TestLookCache251|TestPlayoutCache142|TestLookBatch252|TestPlayoutEarlyStop|TestLookUnsure309|TestExtCache297'
  ORGW=$ROOT/organic/runs/069-speed/a3.orgw BELIEF_POOL=$ROOT/organic/runs/248-mh3-search-readiness/smoke-b/belief/mh3/pool.tsv \
    MH3_POOL=$ROOT/draft-zero/data/gorge-mh3/pool.tsv go test -count=1 -timeout 90m -v -run "$T" ./organic/ > "$L" 2>&1 \
    || { grep -v PANIC_REPLAY "$L" | tail -60 | cut -c1-400; exit 1; }
  grep -E "^ *--- |^(ok|FAIL)" "$L"
  for t in TestSlowLog297 TestLook247HiddenSwap TestLook247OffUnchanged TestPlayoutFairShare279 TestStallSkipSearch298 TestWorldsHidden248 \
    TestCacheKey128 TestCacheKey128Inputs TestCache310Full TestDropRule310 TestLookUnsure309Same TestLookUnsure309On TestExtCache297; do
    grep -q -e "^--- PASS: $t " "$L" || { echo "$t did not pass" >&2; exit 1; }
  done
  go build -trimpath -buildvcs=false -buildmode=c-shared -o "$NEW.tmp" ./organic/cmd/liborganic
  for k in slow_log look_ext playout_fair_share stall_skip gonetCMode PoSeatMsHist cache_key128 playout_drop_z playout_look_unsure; do
    LC_ALL=C grep -aq $k "$NEW.tmp" || { echo "library lacks $k" >&2; exit 1; }
  done
  mv "$NEW.tmp" "$NEW"; rm -f "$ROOT"/organic/liborganic-297*.h
  [ -e "$ROOT/organic/liborganic-310.dylib" ] || ln -s liborganic-297.dylib "$ROOT/organic/liborganic-310.dylib"   # for 310-bench
  echo "{\"lib\": \"organic/liborganic-297.dylib\", \"gorge\": \"$BASE_REV + patches/297-engine\", \"tree\": \"$TREE\", \"sha256\": \"$(shasum -a 256 "$NEW" | cut -d' ' -f1)\"}" | tee "$ROOT/$OUT/build.json" ;;
same)   # the exact loop kernel: no result depends on how rows are batched
  export ORGANIC_GONET=cloop ORGANIC_SPEED=0
  D=$OUT/same; P=${PAIRS:-20}; M=${MH3_PAIRS:-30}
  # MH3 with the crowned bot's settings, in three processes (one alone doesn't fill the cores)
  mh3() { ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 $PY organic/search_248.py match --parallel "$N" --go-threads 1 --net $J2 --pairs "$M" \
    --chunk 5 --hours 2 --seed 29707 --extra '{"unbiased_deal": true, "seen_worlds": true, "stall_skip": true}' "$@"; }
  # a run that was cut off goes on from its finished pairs, if both libraries, the scripts and the sizes are the same
  S=$(shasum -a 256 "$OLD" "$NEW" "$J2" organic/match_297.py organic/search_248.py | cut -c1-64; echo "$P $M")
  [ "$(cat "$D/stamp" 2>/dev/null)" = "$S" ] || rm -rf "$D"
  mkdir -p "$D"; echo "$S" > "$D/stamp"; rm -f "$D"/*/*.tmp
  for t in ref new; do
    [ $t = ref ] && export ORGANIC_LIB=$OLD || export ORGANIC_LIB=$NEW
    $PY organic/match_297.py trace --out "$D" --tag $t --to "$P" --workers "$N"
    pids=() rc=0
    for ((i = 0; i < 3; i++)); do mh3 --stripe $i/3 --out "$D/mh3-$t" 2> "$D/mh3_$t.$i.err" & pids+=($!); done
    for p in "${pids[@]}"; do wait "$p" || rc=1; done
    [ $rc = 0 ] || { tail -n 5 "$D/mh3_$t".*.err >&2; exit 1; }
  done
  rc=0
  $PY organic/match_297.py same --out "$D" --tag ref,new --to "$P" | tee "$D/fdn.txt" || rc=1
  $PY organic/match_297.py same-mh3 --out "$D" --tag mh3-ref,mh3-new --to "$M" | tee "$D/mh3.txt" || rc=1
  [ $rc = 0 ] || exit $rc
  $PY organic/match_297.py trace --out "$D" --tag key --to "$P" --workers "$N" --extra '{"cache_key128": true}'
  $PY organic/match_297.py same --out "$D" --tag ref,key --to "$P" | tee "$D/key.txt"   # may change nothing: a gate
  $PY organic/match_297.py trace --out "$D" --tag fast --to "$P" --workers "$N" --extra "{$FAST310}"
  $PY organic/match_297.py same --moves --out "$D" --tag ref,fast --to "$P" | tee "$D/fast.txt" || echo "310's switches changed a move (allowed for playout_drop_z: read it)" ;;
time)
  export ORGANIC_LIB=$NEW ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
  X="${WORLDS:+\"playout\": $WORLDS}"; [ -z "${CAP:-}" ] || X="${X:+$X, }\"look_ext_combat_cap\": $CAP"
  [ -z "${ASKS:-}" ] || X="${X:+$X, }\"playout_max_asks\": [$ASKS, 0]"
  $PY organic/match_297.py time --out "$TIMED" --base "${BASE:-}" --extra "{$X}" --to "${PAIRS:-100}" --workers "$N" --hours "${HOURS:-2.5}" ;;
decks)
  export ORGANIC_LIB=$NEW ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
  [ -s "$OUT/decks.jsonl" ] || $PY organic/play_297.py decks
  $PY organic/play_297.py check ;;
freeze)
  export ORGANIC_LIB=$NEW
  $PY organic/play_297.py freeze --base "${BASE:-}" --time "$TIMED" ;;
box)
  export ORGANIC_LIB=$NEW
  E=$OUT/box/engine297
  ( cd "$OUT/box" && shasum -a 256 -c engine297.sha256 )
  grep -q $TREE "$E.rev" || { echo "engine297.rev doesn't name the tested tree" >&2; exit 1; }
  T=$(mktemp -d /tmp/box297.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$T/libs"
  $PY organic/play_297.py files | grep -v '^\[cores\]' > "$T/files"   # also checks plan.json against the network, decks and code
  tar -xzf "$E.tgz" -C "$T"
  mv "$T"/base/libs/* "$T/libs/"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"   # the runner loads a second library; never used here
  cp organic/*.py organic/run_297.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh "$S/organic/cloud/"
  { cat "$T/files"; echo organic/runs/280-searched-anchors/crown_decks.tsv; echo organic/runs/209-lookahead-anatomy/rule.json; } | while read -r f; do
    mkdir -p "$S/$(dirname "$f")"; cp -L "$f" "$S/$f"
  done
  P=draft-zero/data/gorge   # the whole pool: training decks for the imagined opponents, open held-out decks for the smoke
  mkdir -p "$S/$P/decks"; cp -L $P/pool.tsv "$S/$P/"
  awk -F'\t' 'NR > 1 {print $1 ".json"}' $P/pool.tsv > "$T/decks.txt"
  tar -C "$P/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$P/decks" -xf -
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$(head -c 200 "$E.rev")"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=297"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  if [ -n "${KEEP_BOX:-}" ]; then mv "$T/box.tar.gz" "$KEEP_BOX"; exit; fi   # a test: no upload
  rm -rf "$S" "$T/base"; ls -lh "$T/box.tar.gz"
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-297 DS_TITLE="mtg-rl box 297"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$OUT DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
play)
  if [ "$(uname)" = Darwin ]; then
    export ORGANIC_LIB=$NEW ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1
  else
    export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec
    case $ORGANIC_LIB in *.dylib) ORGANIC_LIB=${ORGANIC_LIB%.dylib}.so ;; esac
  fi
  PAIRS=${PAIRS:?set PAIRS=lo-hi}; lo=${PAIRS%%-*}; hi=${PAIRS##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  rc=0
  $PY organic/play_297.py play --tag "${TAG:-match}" --from $a --to $b --workers "$N" --hours "${HOURS:-9.0}" || rc=$?
  [ $rc = 0 ] || [ $rc = 3 ] || exit $rc ;;   # 3: out of time; the pairs played count
read) ORGANIC_LIB=$NEW $PY organic/play_297.py read --look "${LOOK:-6000}" ;;
*) echo "unknown mode $1" >&2; exit 2 ;;
esac
