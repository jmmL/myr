#!/bin/bash
# Builds the XMage side of exp 329 on Linux from pinned public sources: the engine server that referees the games and
# XMage's own minimax bot (MAD, ComputerPlayer7 at skill 5). Same pins as exp 088, whose macOS copy was cleaned up.
#   build_runtime.sh OUT      about 6 minutes on 4 cores, 5 GB of memory; needs git, mvn, curl and python3
# OUT/runtime is what a match needs (JDK, jars, classes, card database, the Spellbench host): about 900 MB.
set -euo pipefail
O=$(mkdir -p "$1" && cd "$1" && pwd)
HOST=676ce9a1260d742d914bf62ff3e9c759d5cb231a       # Spellbench at the published fdn-panel-v1 run: host and decks
COMBINED=6d753a173c86401b167d71d424a9936ac3c4e4d0   # the source of the panel's MAD entry and its overlay
ENGINE=004913a4fd8e2455f8dfcbcd73a15c568a56bcc2     # the engine wrapper
JDK_URL=https://github.com/adoptium/temurin23-binaries/releases/download/jdk-23.0.1%2B11/OpenJDK23U-jdk_x64_linux_hotspot_23.0.1_11.tar.gz
JDK_SHA=2400267e4e9c0f6ae880a4d763af6caf18c673714bdee5debf8388b0b5d52886
if [ ! -x "$O/jdk/bin/javac" ]; then
  curl -sSfL --retry 3 -o "$O/jdk.tgz" "$JDK_URL"
  echo "$JDK_SHA  $O/jdk.tgz" | sha256sum -c -
  mkdir -p "$O/jdk"; tar -xzf "$O/jdk.tgz" -C "$O/jdk" --strip-components 1
fi
export JAVA_HOME=$O/jdk PATH=$O/jdk/bin:$PATH
[ -d "$O/spellbench.git" ] || git init -q --bare "$O/spellbench.git"
for c in host:$HOST combined:$COMBINED engine-src:$ENGINE; do
  [ -d "$O/${c%%:*}" ] && continue
  git -C "$O/spellbench.git" fetch -q --depth 1 https://github.com/jackmaiorino/spellbench "${c##*:}"
  git -C "$O/spellbench.git" worktree add --detach "$O/${c%%:*}" "${c##*:}"
done
[ -f "$O/engine/BUILD-MANIFEST.json" ] || MAVEN_OPTS=${MAVEN_OPTS:--Xmx5g} \
  bash "$O/engine-src/engines/xmage/scripts/build.sh" --out "$O/engine" --xmage-repo "$O/xmage-src"

R=$O/runtime; rm -rf "$R"; mkdir -p "$R/classes/core" "$R/classes/kit" "$R/classes/local"
X=$O/combined/engines/xmage
J=(javac --release 8 -encoding UTF-8 -nowarn -Xlint:-options)
find "$X/kit/core/src" -name '*.java' > "$O/core.txt"
find "$X/kit/xmage/src" "$X/overlay/src/main/java" -name '*.java' > "$O/kit.txt"
"${J[@]}" -d "$R/classes/core" @"$O/core.txt"
"${J[@]}" -cp "$R/classes/core:$O/engine/lib/*" -d "$R/classes/kit" @"$O/kit.txt"
cp -R "$X/kit/xmage/resources/." "$X/overlay/src/main/resources/." "$R/classes/kit/"
# the panel's build marks one card (Brineborn Cutthroat) as supported; the same function does it here
PYTHONPATH=$O/combined/python/tools:$O/combined/python python3 - "$R/classes/kit/spellbench/kit/xmage/register.json" <<'PY'
import pathlib, sys
from xmage_model_build import reviewed_model_register
p = pathlib.Path(sys.argv[1]); p.write_bytes(reviewed_model_register(p.read_bytes()))
PY
# each process opens its own copy of the card database, so H2's shared server mode is not wanted
D=$O/engine/src/Mage/src/main/java/mage/cards/repository/DatabaseUtils.java
grep -q 'res += ";AUTO_SERVER=TRUE";' "$D"
mkdir -p "$O/local"; sed '/res += ";AUTO_SERVER=TRUE";/d' "$D" > "$O/local/DatabaseUtils.java"
"${J[@]}" -cp "$O/engine/lib/*" -d "$R/classes/local" "$O/local/DatabaseUtils.java"
cp -R "$O/engine/lib" "$R/lib"; cp "$O/engine/BUILD-MANIFEST.json" "$R/"
mkdir -p "$R/host"; cp -R "$O/host/python" "$R/host/"; cp -R "$O/host/benchmarks/fdn-panel-v1/runs/2026-12-05" "$R/panel"
jlink --add-modules ALL-MODULE-PATH --strip-debug --no-header-files --no-man-pages --output "$R/jdk"
# the card database, made once by the engine itself
T=$(mktemp -d); ( cd "$T" && "$R/jdk/bin/java" -Xmx2g -cp "$R/classes/local:$R/classes/kit:$R/lib/*" \
  mage.player.spellbench.server.EngineServer < /dev/null > "$O/db.log" 2>&1 ) || { tail -5 "$O/db.log"; exit 1; }
mv "$T/db/cards.h2.mv.db" "$R/"; rm -rf "$T"
( cd "$R" && sha256sum cards.h2.mv.db BUILD-MANIFEST.json && find classes lib -type f | LC_ALL=C sort | xargs sha256sum | sha256sum ) > "$O/runtime.sha256"
du -sh "$R"; cat "$O/runtime.sha256"
