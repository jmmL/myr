#!/bin/bash
# Exp 351: MH3's long engine tests on the Mac (experiments/2026-12-26_351_mh3-engine-tests.md). No training, no network.
#   parts   the long random-game half of ./dirac/oracle, parts 060-239 of $OUT/parts.txt, CORES at a time; then every failing
#           test by itself on the base. Run again after a stop: finished parts are not repeated.
#   games   dirac against gorge on fresh std-mh3 decks, both menus, PAIRS each, SEED
# Engines, built beforehand: wt-351-mh3 (NEW) and wt-351-base (BASE), each with its own .cards, oracle.test and kfuzz.
set -uo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD
export OUT=$ROOT/organic/runs/351-mh3-engine-tests NEW=$ROOT/wt-351-mh3 BASE=$ROOT/wt-351-base GOMAXPROCS=2
N=${CORES:-10}; N=${N%.*}
[ "$(git -C "$NEW" rev-parse HEAD)" = c2f4f3a58b79f50406c306cd8399461566c51b06 ] || { echo "wrong commit in $NEW" >&2; exit 2; }
[ "$(git -C "$BASE" rev-parse HEAD)" = be06982af203c233ae271aa6007039be0f90e3c2 ] || { echo "wrong commit in $BASE" >&2; exit 2; }
one() {   # one <tree> <pattern> <log>: exit code is the test binary's
  ( cd "$1/dirac/oracle" && GORGE_CARDS=$1/.cards "$1/oracle.test" -test.timeout 60m -test.v -test.run "$2" ) > "$3" 2>&1
}
part() {
  pat=$(sed -n "s/^$1 //p" "$OUT/parts.txt")
  one "$NEW" "$pat" "$OUT/logs/$1.part"; rc=$?
  mv "$OUT/logs/$1.part" "$OUT/logs/$1.log"; echo "$1 $rc" >> "$OUT/done.txt"
  echo "PROGRESS parts=$(wc -l < "$OUT/done.txt" | tr -d ' ')/180 last=$1 rc=$rc"
}
base() { one "$BASE" "^$1\$" "$OUT/base/$1.log"; echo "$1 $?" >> "$OUT/base.txt"; }
export -f one part base
case "${1:-}" in
parts)
  mkdir -p "$OUT/logs" "$OUT/base"; touch "$OUT/done.txt"
  cut -d' ' -f1 "$OUT/parts.txt" | grep -vxFf <(cut -d' ' -f1 "$OUT/done.txt") | xargs -P "$N" -I{} bash -c 'part {}'
  # a part that ended badly without a failed test (crash, time limit) has the test it was in as its culprit
  python3 - "$OUT" <<'PY' > "$OUT/failed.txt"
import pathlib, re, sys
out, bad = pathlib.Path(sys.argv[1]), set()
for l in (out / "done.txt").read_text().split("\n"):
    if l and l.split()[1] != "0":
        t = (out / "logs" / f"{l.split()[0]}.log").read_text(errors="replace")
        f = set(re.findall(r"^--- FAIL: (Test\w+)", t, re.M))
        bad |= f or set(re.findall(r"^=== RUN   (Test\w+)$", t, re.M)) - set(re.findall(r"^--- \w+: (Test\w+)", t, re.M)) or {f"NO_TEST_NAMED_part_{l.split()[0]}"}
print("\n".join(sorted(bad)))
PY
  rm -f "$OUT/base.txt"; touch "$OUT/base.txt"
  grep -E '^Test' "$OUT/failed.txt" | xargs -P "$N" -I{} bash -c 'base {}'
  echo "parts done: $(wc -l < "$OUT/done.txt") of 180, tests failing: $(grep -c . "$OUT/failed.txt")"; [ "$(cut -d' ' -f1 "$OUT/done.txt" | sort -u | wc -l)" -eq 180 ] ;;
games)
  SEED=${SEED:?}; PAIRS=${PAIRS:-5000}; mkdir -p "$OUT/games"; export GOMAXPROCS=5; pids=()
  for m in full autopay; do
    ( cd "$NEW" && GORGE_CARDS=$NEW/.cards ./kfuzz -synth std-mh3 -pairs "$PAIRS" -surface $m -seed "$SEED" -mulligans 1 -absolute -keep-going \
        -shrink 0 -workers $(( N / 2 )) -out "$OUT/games/repro-$m" -v ) > "$OUT/games/$m.log" 2>&1 & pids+=($!)
  done
  for p in "${pids[@]}"; do wait "$p"; echo "exit $?"; done
  # every failing game again, on the new engine and on the base
  for f in "$OUT"/games/repro-*/*.repro.json; do
    [ -e "$f" ] || continue
    ( cd "$NEW" && GORGE_CARDS=$NEW/.cards ./kfuzz -synth std-mh3 -repro "$f" ) > "${f%.json}.new.log" 2>&1; a=$?
    ( cd "$BASE" && GORGE_CARDS=$BASE/.cards ./kfuzz -synth std-mh3 -repro "$f" ) > "${f%.json}.base.log" 2>&1; echo "$(basename "$f") new=$a base=$?"
  done | tee "$OUT/games/replays.txt"
  grep -hE '^absolute:' "$OUT"/games/full.log "$OUT"/games/autopay.log | tee "$OUT/games/verdicts.txt"; [ "$(wc -l < "$OUT/games/verdicts.txt")" -eq 2 ] ;;
*) echo "usage: run_351.sh parts|games" >&2; exit 2 ;;
esac
