#!/bin/bash
# Exp 352: MH3's long engine tests again, on the finished engine (experiments/2026-12-26_352_mh3-engine-tests-final.md). No training, no network.
#   parts   the long random-game half of ./dirac/oracle, parts 060-239 of $OUT/parts.txt and 240 (the one test 351 lacked), CORES at
#           a time; then every failing test by itself, on the new engine and on the base. Run again after a stop: finished parts are not repeated.
# Engines, built beforehand: wt-352-mh3 (NEW) and wt-351-base (BASE), each with its own .cards and oracle.test.
set -uo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD
export OUT=$ROOT/organic/runs/352-mh3-engine-tests NEW=$ROOT/wt-352-mh3 BASE=$ROOT/wt-351-base GOMAXPROCS=2
N=${CORES:-10}; N=${N%.*}
[ "$(git -C "$NEW" rev-parse HEAD)" = 8a874722e75dc6eb89489eade9a90899ad266218 ] || { echo "wrong commit in $NEW" >&2; exit 2; }
[ "$(git -C "$BASE" rev-parse HEAD)" = be06982af203c233ae271aa6007039be0f90e3c2 ] || { echo "wrong commit in $BASE" >&2; exit 2; }
one() {   # one <tree> <pattern> <log>: exit code is the test binary's
  ( cd "$1/dirac/oracle" && GORGE_CARDS=$1/.cards "$1/oracle.test" -test.timeout 60m -test.v -test.run "$2" ) > "$3" 2>&1
}
part() {
  pat=$(sed -n "s/^$1 //p" "$OUT/parts.txt")
  one "$NEW" "$pat" "$OUT/logs/$1.part"; rc=$?
  mv "$OUT/logs/$1.part" "$OUT/logs/$1.log"; echo "$1 $rc" >> "$OUT/done.txt"
  echo "PROGRESS parts=$(wc -l < "$OUT/done.txt" | tr -d ' ')/181 last=$1 rc=$rc"
}
alone() {   # alone <new|base> <test>
  t=$NEW; [ "$1" = new ] || t=$BASE
  one "$t" "^$2\$" "$OUT/$1/$2.log"; echo "$2 $1 $?" >> "$OUT/alone.txt"
}
export -f one part alone
case "${1:-}" in
parts)
  mkdir -p "$OUT/logs" "$OUT/new" "$OUT/base"; touch "$OUT/done.txt"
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
  rm -f "$OUT/alone.txt"; touch "$OUT/alone.txt"
  grep -E '^Test' "$OUT/failed.txt" | sed 's/.*/new &\nbase &/' | tr '\n' '\0' | xargs -0 -P "$N" -I{} bash -c 'alone {}'
  echo "parts done: $(wc -l < "$OUT/done.txt") of 181, tests failing: $(grep -c . "$OUT/failed.txt")"; [ "$(cut -d' ' -f1 "$OUT/done.txt" | sort -u | wc -l)" -eq 181 ] ;;
*) echo "usage: run_352.sh parts" >&2; exit 2 ;;
esac
