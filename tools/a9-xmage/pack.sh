#!/bin/bash
# Exp 329: the Kaggle package. BOX = an unpacked package of another match (organic/run_sets.sh pack) for the engine, the
# held-out decks, a9's files and the card data; XM = build_runtime.sh's output folder; AGENT = the adapter
# (organic/patches/329, for c1 also 367; go build ./organic/cmd/a4-spellbench), LIB = liborganic.so of a9's crown engine (gorge ded9a0cb8c). Writes OUT/box.tar.gz and OUT/libs. Uploads nothing.
set -euo pipefail
cd "$(dirname "$0")/../.."
BOX=$(cd "${BOX:?}" && pwd) XM=$(cd "${XM:?}" && pwd) AGENT=$(realpath "${AGENT:?}") LIB=$(realpath "${LIB:?}"); mkdir -p "${OUT:?}"; OUT=$(cd "$OUT" && pwd)
T=$(mktemp -d /tmp/pack329.XXXXXX); trap 'rm -rf "$T"' EXIT
S=$T/mtg-rl; B=$BOX/mtg-rl; mkdir -p "$S"/{organic/runs/305-crown-206,organic/runs/200-mulligan,organic/runs/280-searched-anchors,organic/cloud/kaggle,gorge-organic,draft-zero/data,tools,xmage} "$OUT/libs"
cp organic/*.py organic/run_329.sh "$S/organic/"
cp organic/cloud/*.sh "$S/organic/cloud/"
cp -r tools/a9-xmage "$S/tools/"
cp -r "$B/organic/runs/305-crown-206/final" "$S/organic/runs/305-crown-206/"
cp -r "$B/organic/runs/200-mulligan/bottom_fit" "$S/organic/runs/200-mulligan/"
cp -r organic/bots "$S/organic/"   # a later bot's own files (match.py --bot)
cp organic/runs/280-searched-anchors/crown_decks.tsv "$S/organic/runs/280-searched-anchors/"
cp -rL "$B/gorge-organic/.cards" "$S/gorge-organic/"
cp -rL "$B/draft-zero/data/gorge" "$S/draft-zero/data/"
cp "$AGENT" "$S/xmage/agent"
mkdir "$S/xmage/runtime"; cp -r "$XM/runtime"/{BUILD-MANIFEST.json,cards.h2.mv.db,classes,host,jdk,lib,panel} "$S/xmage/runtime/"
rm -f "$S/xmage/runtime/jdk/lib/server/"*.jsa   # made again on the machine that plays
# The adapter must start with this package's own card tables (it stops at once if they are another engine's).
echo '{"request_type": "hello", "protocol": "spellbench/v2", "request_id": "1"}' | ORGANIC_GONET=vec "$S/xmage/agent" \
  -weights "$S/${NET:-organic/runs/305-crown-206/final/net.orgw}" -deck "$S/draft-zero/data/gorge/decks/FDN_top_02581_UR.json" \
  -cards "$S/gorge-organic/.cards" | grep -q hello_ok
{ echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=${NAME:-329-rule-bots}"
  echo "engine_lib=$(sha256sum "$LIB" | cut -c1-16)"; echo "agent=$(sha256sum "$AGENT" | cut -c1-16)"; } | tee "$S/BUILD_INFO"
cp -L "$BOX"/libs/*.so* "$OUT/libs/"
cp "$LIB" "$OUT/libs/liborganic.so"; cp "$LIB" "$OUT/libs/liborganic-torch.so"   # the runner loads a second library, never used here
tar -C "$T" -cf - mtg-rl | gzip -3 > "$OUT/box.tar.gz"
ls -lh "$OUT/box.tar.gz"; sha256sum "$OUT/box.tar.gz"
