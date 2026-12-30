#!/bin/bash
# Exp 324: whole attacks and blocks against one pick at a time, on recorded positions (experiments/2026-12-24_324_whole-combat.md;
# organic/whole_324.py). The Kaggle half: MH3, and a separate part of Foundations.
#   pack    cloud: builds the Kaggle package from the tested engine and the two data boxes (ENGINE, CARDS, OLD, FDN, MH3, DEST)
#   box     Mac, light: checks the ready-made package in organic/runs/324-whole-combat/box and uploads it
#   play    Kaggle, 4 cores: SET=mh3|fdn GAMES=lo-hi, this shard's share by PAIR_START/PAIR_END. No score is printed.
# Scores are read once, by `whole_324.py read`, when every part is in.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=organic/runs/324-whole-combat
case "${1:-}" in
pack)
  T=$(mktemp -d /tmp/box324.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic/.cards" "$DEST/libs"
  cp "$ENGINE" "$T/liborganic.so"; strip --strip-debug "$T/liborganic.so"
  tar -xzf "$OLD" -C "$T" base/libs/libgfortran.so.5 base/libs/libopenblas.so.0
  cp "$T/base/libs/libgfortran.so.5" "$T/base/libs/libopenblas.so.0" "$T/liborganic.so" "$DEST/libs/"
  cp "$T/liborganic.so" "$DEST/libs/liborganic-torch.so"   # the runner loads a second library; never used here
  ( cd "$CARDS" && tar -cf - cards.lock ir-* kernel-tables tokenscripts ) | tar -C "$S/gorge-organic/.cards" -xf -
  for f in "$CARDS"/ir-*.gob.gz; do : > "$S/gorge-organic/.cards/$(basename "$f").lock"; done
  cp organic/*.py organic/run_324.sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  for B in "$FDN" "$MH3"; do tar -C "$B/mtg-rl" -chf - . | tar -C "$S" -xf -; done
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$REV"; echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=324"
    ( cd "$DEST/libs" && sha256sum liborganic.so ); } | tee "$S/BUILD_INFO"
  tar -czf "$DEST/box.tar.gz" -C "$T" mtg-rl
  ( cd "$DEST" && sha256sum box.tar.gz libs/* > SHA256SUMS ); ls -lh "$DEST" ;;
box)
  ( cd $OUT/box && shasum -a 256 -c SHA256SUMS )
  export TARBALL=$PWD/$OUT/box/box.tar.gz DS_SLUG=mtg-rl-box-324 DS_TITLE="mtg-rl box 324"
  bash organic/cloud/kaggle/push.sh dataset $OUT/box/libs
  D=$OUT DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
play)
  . organic/kaggle_tee.sh
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic.so} ORGANIC_GONET=vec
  case $ORGANIC_LIB in *.dylib) ORGANIC_LIB=${ORGANIC_LIB%.dylib}.so ;; esac
  export ORGANIC_LIB=$(realpath "$ORGANIC_LIB") GORGE_CARDS=${GORGE_CARDS:-$PWD/gorge-organic/.cards}
  SET=${SET:?set SET=mh3 or fdn}; GAMES=${GAMES:?set GAMES=lo-hi}; lo=${GAMES%%-*}; hi=${GAMES##*-}
  a=$(( lo + ${PAIR_START:-0} )); b=$(( lo + ${PAIR_END:-$(( hi - lo ))} )); [ "$b" -le "$hi" ] || b=$hi
  [ "$a" -lt "$b" ] || { echo "no games in $a-$b" >&2; exit 2; }
  export ORGANIC_SET=fdn
  if [ "$SET" = mh3 ]; then export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1; fi
  D=$OUT/$SET; mkdir -p "$D"; pids=()
  n=$(( b - a )); w=${WORKERS:-${CORES:-4}}     # one game at a time in each process: games in one process wait for the slowest of them
  for i in $(seq 0 $(( w - 1 ))); do
    f=$(( a + n * i / w )); t=$(( a + n * (i + 1) / w )); [ "$f" -lt "$t" ] || continue
    CORES=1 run_tagged "$SET-$f" "$D/g$(printf %05d "$f").log" python3 organic/whole_324.py run --set "$SET" --box . \
      --fdn-pool draft-zero/data/gorge/pool.tsv --out "$D/g$(printf %05d "$f")" --first "$f" --games "$t" --chunk "${CHUNK:-8}" \
      --seed "${SEED:-32401}" --parallel 1 --hours "${HOURS:-8.0}" & pids+=($!)
  done
  rc=0; for p in "${pids[@]}"; do wait "$p" || rc=$?; done; exit $rc ;;
*) echo "usage: run_324.sh pack|box|play" >&2; exit 2 ;;
esac
