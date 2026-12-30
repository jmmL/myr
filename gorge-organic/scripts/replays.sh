#!/usr/bin/env bash
# replays.sh quick|full [procs]: replay the recorded games of dirac/oracle through both engines.
#
# full runs every test named *Repro* and the TestRefusedEntriesStillDiverge shards: some 7,100 games. quick leaves
# out the few that take 4 s and more, which are 2% of the games and more than half of the time. Each run is
# dealt to <procs> (default 4) processes by measured cost (dirac/oracle/testdata/replay-seconds.txt), heaviest first,
# each test to the process with the least so far. A test the file does not list weighs 0.2 s, and is never skipped.
#
# A quick run leaves the slow games unplayed, so an engine change is adopted on a full one.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/.."
mode=${1:-}
procs=${2:-4}
case $mode in quick | full) ;; *) echo "usage: replays.sh quick|full [procs]" >&2; exit 2 ;; esac
seconds=dirac/oracle/testdata/replay-seconds.txt

start=$SECONDS
make dirac-tables >/dev/null
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
go test -c -o "$tmp/oracle.test" ./dirac/oracle
( cd dirac/oracle && "$tmp/oracle.test" -test.list 'Repro|^TestRefusedEntriesStillDiverge[0-9]' ) | grep '^Test' >"$tmp/tests"

# "<proc> <test>"; quick drops a slow test and does not count a slow subtest
awk -v mode="$mode" '
	FILENAME == ARGV[1] {
		if ($0 ~ /^#/) next
		if ($3 == "slow" && mode == "quick") { if ($1 !~ /\//) drop[$1] = 1; next }
		split($1, a, "/"); w[a[1]] += $2; next
	}
	!($1 in drop) { printf "%.1f %s\n", (($1 in w) ? w[$1] : 0.2), $1 }
' "$seconds" "$tmp/tests" | sort -k1,1gr -k2,2 |
	awk -v n="$procs" '{ b = 0; for (k = 1; k < n; k++) if (l[k] < l[b]) b = k; l[b] += $1; print b, $2 }' >"$tmp/dealt"

skip=
if [ "$mode" = quick ]; then
	skip=$(awk '!/^#/ && $3 == "slow" && $1 ~ /\// { split($1, a, "/"); printf "%s^%s$/^%s$", (n++ ? "|" : ""), a[1], a[2] }' "$seconds")
fi
pids=()
for ((p = 0; p < procs; p++)); do
	rx=$(awk -v p="$p" '$1 == p { print $2 }' "$tmp/dealt" | paste -sd'|')
	[ -n "$rx" ] || continue
	args=(-test.v -test.timeout 60m -test.run "^($rx)\$")
	[ -z "$skip" ] || args+=(-test.skip "$skip")
	( cd dirac/oracle && exec "$tmp/oracle.test" "${args[@]}" ) >"$tmp/log.$p" 2>&1 &
	pids+=($!)
done
rc=0
for pid in "${pids[@]}"; do wait "$pid" || rc=1; done

if [ "$rc" -ne 0 ]; then
	log=$(mktemp /tmp/replays.XXXXXX)
	cat "$tmp"/log.* >"$log"
	grep -hE '^[[:space:]]*--- FAIL|^panic:' "$log" || true
	echo "replays.sh: FAIL, whole log in $log"
fi
# Every dealt test prints its own PASS: a skip must not read as green.
missing=$(awk '{ print $2 }' "$tmp/dealt" | sort | comm -23 - <(sed -n 's/^--- PASS: \([^ ]*\) (.*/\1/p' "$tmp"/log.* | sort -u))
[ -z "$missing" ] || { rc=1; echo "replays.sh: no PASS from:"; echo "$missing" | sed 's/^/  /'; }
echo "replays.sh $mode: $(wc -l <"$tmp/dealt") of $(wc -l <"$tmp/tests") tests, $(cat "$tmp"/log.* | grep -cE '^[[:space:]]*--- PASS: ') passes with subtests, $((SECONDS - start)) s"
exit "$rc"
