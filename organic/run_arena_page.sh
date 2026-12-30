#!/bin/bash
# Before a Battlesphere restart with page changes on wt-arena-next: the page's type check and tests, its build into the server's
# webdist folder and a trial build of the program. Small (one core), touches no running server. Only started by the queue.
# Needs wt-arena-next/web/node_modules (a copy of wt-arena-ux's while the lock files are the same).
#   GORGED: the server tests to run
#   WT, NAME: another engine folder, and the results folder for it. THREADS: 2 by default (a host test needs two)
#   TESTS: which of the engine tests below, by name
#   ENGINE=1 (patches that touch dirac/ or engine/): the card tables first, then the engine's and the adapter's tests; DIRAC: which of dirac's
set -uo pipefail
cd "$(dirname "$0")/.."; ROOT=$PWD; WT=${WT:-$ROOT/wt-arena-next}; OUT=$ROOT/organic/runs/arena-next/${NAME:-page}; mkdir -p "$OUT"
export GOWORK=off GOFLAGS=-p=1 GOTOOLCHAIN=go1.27.4 GOMAXPROCS=${THREADS:-2} GOMEMLIMIT=900MiB
[ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || { echo "$WT has uncommitted changes" >&2; exit 1; }
cmp -s "$WT/web/package-lock.json" "$ROOT/wt-arena-ux/web/package-lock.json" || { echo "other page packages than wt-arena-ux: run npm ci first" >&2; exit 1; }
echo "engine $(git -C "$WT" log -1 --format='%h %s')"; rc=0; cd "$WT"
if [ -n "${ENGINE:-}" ]; then
  # tables made through a link would land in the shared cards/, whose checksum queued jobs name (25 Dec 2026)
  [ ! -L "$WT/.cards" ] || { echo "$WT/.cards is a link: give this folder its own card folder first" >&2; exit 1; }
  nice -n 15 make dirac-tables > "$OUT/tables.log" 2>&1 || { tail -8 "$OUT/tables.log"; exit 1; }; tail -2 "$OUT/tables.log"
  git diff --quiet || { echo "making the tables changed tracked files (card ids?)" >&2; git diff --stat; exit 1; }
  t() { case " ${TESTS:-decision dirac adapter organic view host} " in *" $1 "*) ;; *) return 0 ;; esac; log=$OUT/$1.log; nice -n 15 go test "./$2" -run "$3" -count=1 -timeout 40m -v > "$log" 2>&1 || rc=1
    echo "$2: $(grep -c '^--- PASS' "$log") passed, $(grep -c '^--- SKIP' "$log") skipped"; grep -E '^--- FAIL|^FAIL|^panic|undefined' "$log" | head -12; grep -q '^--- PASS' "$log" || rc=1; }
  t decision engine/decision .; t dirac dirac "${DIRAC:-DamageDivision|TestKeep|AutoTrample|OpenDivi}"; t adapter dirac/adapter .; t organic organic 'TestArena|Panic'
  t view engine/view .; t host server/host .; t game engine/game .; t aline organic/aline 'ServedGame'; t conformance testkit/conformance 'NativeWire|BotThrough'
fi
cd "$WT/web"
nice -n 15 npm test -- --maxWorkers=${THREADS:-1} > "$OUT/vitest.log" 2>&1 || rc=1
grep -E 'Test Files|Tests |FAIL|Unknown' "$OUT/vitest.log" | sed 's/\x1b\[[0-9;]*m//g' | head -20
nice -n 15 npm run build > "$OUT/build.log" 2>&1 || { rc=1; tail -8 "$OUT/build.log"; }
grep -oE 'assets/[^"]+' ../server/gorged/webdist/index.html
cd "$WT"; nice -n 15 go test ./server/gorged -run "${GORGED:-TestHumanKeepBest|TestNewGame}" -count=1 -timeout 15m 2>&1 | tail -3 || rc=1
cd "$ROOT"; BUILD_ONLY=1 LAN=0 PORT=8098 GORGE=$WT BIN=$OUT/playaline-trial MODFILE=$OUT/go.trial.mod nice -n 15 ./play/play-aline.sh > "$OUT/gobuild.log" 2>&1 \
  && echo "trial build ok" || { rc=1; tail -8 "$OUT/gobuild.log"; }
(cd play/aline && nice -n 15 go test -tags exp310,exp297 -modfile="$OUT/go.trial.mod" -count=1 -run 'C1' -v . 2>&1 | grep -E '^(--- |FAIL|panic)|undefined' | tee "$OUT/c1.log"); grep -q '^--- PASS: TestC1AsCrowned' "$OUT/c1.log" || rc=1   # c1's settings as in its match
rm -f "$OUT/playaline-trial"; [ $rc = 0 ] && echo PASS; exit $rc
