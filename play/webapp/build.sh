#!/usr/bin/env bash
# Build the web version of Battlesphere into $OUT (a folder of static files). Nothing here publishes anything.
#
#   ENGINE=<gorge tree> DATA=<folder> OUT=<dist> [BASE=/battlesphere/] ./play/webapp/build.sh
#
# ENGINE is the commit play/battlesphere.json names, with its cards (make fetch-cards compile-cards dirac-tables) and
# web/node_modules (npm ci). DATA holds the files battlesphere.json names, at the paths it gives (on the Mac: this repository).
# play/battlesphere.sh runs this with the checks around it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
: "${ENGINE:?}" "${DATA:?}" "${OUT:?}"
BASE="${BASE:-/battlesphere/}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
LIST="$HERE/../battlesphere.json"

mkdir -p "$OUT/data"
# Built from a copy beside a link to the engine, so that no path or user name of this machine goes into the program.
mkdir -p "$WORK/app"
cp -r "$HERE/go/." "$WORK/app/"
ln -s "$(cd "$ENGINE" && pwd)" "$WORK/engine"
cp -r "$HERE/../botlist" "$WORK/botlist"
sed -i.bak "s#=> ../../../gorge-organic#=> ../engine#; s#=> ../../botlist#=> ../botlist#" "$WORK/app/go.mod"
mkdir "$WORK/nosource"
python3 -I "$HERE/nosource.py" "$ENGINE" "$WORK/nosource" "$WORK/engine"
(cd "$WORK/app" && GOFLAGS=-mod=mod GOOS=js GOARCH=wasm CGO_ENABLED=0 go build -tags kern,exp310,exp297 -overlay "$WORK/nosource/overlay.json" -ldflags="-s -w" -trimpath -buildvcs=false -o "$WORK/engine.wasm" .)
# macOS ships Apple clang without wasm-ld; prefer Homebrew lld/llvm if present and fail clearly otherwise.
for d in /opt/homebrew/opt/lld/bin /opt/homebrew/opt/llvm/bin; do [ -d "$d" ] && PATH="$d:$PATH"; done
command -v wasm-ld >/dev/null 2>&1 || { echo "build.sh: wasm-ld not found (on macOS: brew install lld)" >&2; exit 1; }
clang --target=wasm32 -O3 -msimd128 -mbulk-memory -ffp-contract=off -fno-math-errno -nostdlib -Wl,--no-entry \
  -Wl,--import-memory -Wl,--export=__stack_pointer -I "$HERE/engine/include" -I "$ENGINE/organic" -o "$OUT/kern.wasm" "$HERE/engine/k.c"
cp "$(go env GOROOT)/lib/wasm/wasm_exec.js" "$OUT/"

if LC_ALL=C grep -aqE '^package (kgen|cards|state)$' "$WORK/engine.wasm"; then echo "build.sh: Go source inside the program" >&2; exit 1; fi

(cd "$ENGINE/web" && npx vite build --base="$BASE" --outDir "$WORK/ui" --emptyOutDir >/dev/null)
cp -r "$WORK/ui/." "$OUT/"

(cd "$WORK/app" && GOFLAGS=-mod=mod go build -tags exp310,exp297 -o "$WORK/fit" ./fit)
(cd "$ENGINE" && "$WORK/fit" "$LIST" "$DATA" "$WORK/fit.json")
python3 -I "$HERE/pack.py" --bots "$LIST" --root "$DATA" --cards "$ENGINE/.cards" --fit "$WORK/fit.json" --lobby "$HERE/../decks-aline" --out "$OUT/data"

python3 -I "$HERE/finish.py" "$WORK/engine.wasm" "$HERE/js" "$OUT" "$BASE" "$ENGINE"
