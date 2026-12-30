#!/usr/bin/env bash
# Install the public DraftZero GNN and its local XMage/Spellbench runtime on this Mac.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
base="$root/runs/draftzero-gnn/setup"
py="$root/draft-zero/.venv/bin/python"
spellbench="51fb9825035dbfecba86cc441e269c3b54248d0a"
model="a8351e8b43572fe262a2ae93c5dac745ea3a2e7b"
xmage="fd40ad5c29a92cef824cf12ba6d0e4daa25db975"
java_home="$base/jdk/jdk-23.0.1+11/Contents/Home"
wget_url="https://github.com/adoptium/temurin23-binaries/releases/download/jdk-23.0.1%2B11/OpenJDK23U-jdk_aarch64_mac_hotspot_23.0.1_11.tar.gz"

mkdir -p "$base"
if [ ! -d "$base/spellbench/.git" ]; then
  git clone --no-checkout https://github.com/jackmaiorino/spellbench.git "$base/spellbench"
  git -C "$base/spellbench" checkout --detach "$spellbench"
fi
test "$(git -C "$base/spellbench" rev-parse HEAD)" = "$spellbench"

if [ ! -f "$base/model/model.safetensors" ]; then
  "$py" -c 'from huggingface_hub import snapshot_download; import sys; snapshot_download("danbrooks/draftzero-fdn-gnn", revision=sys.argv[1], local_dir=sys.argv[2])' "$model" "$base/model"
fi
(cd "$base/model" && shasum -a 256 -c SHA256SUMS)

if [ ! -x "$java_home/bin/java" ]; then
  mkdir -p "$base/jdk"
  platform="$(uname -s)/$(uname -m)"
  if [ "$platform" != Darwin/arm64 ]; then
    echo "The bundled setup selects an Apple Silicon macOS JDK (found $platform)." >&2
    exit 1
  fi
  curl -fL --retry 2 "$wget_url" -o "$base/jdk/temurin.tar.gz"
  printf '%s  %s\n' 9e69810a50c8183e01429243d0bb112e381a122c6e7be936b7c13c3cfe7b29a0     "$base/jdk/temurin.tar.gz" | shasum -a 256 -c
  tar -xf "$base/jdk/temurin.tar.gz" -C "$base/jdk"
fi

if [ ! -f "$base/ci-build/xmage-build/BUILD-MANIFEST.json" ]; then
  artifact=15811078838
  run="$(gh api "repos/jackmaiorino/spellbench/actions/artifacts/$artifact" --jq '.workflow_run.id')"
  gh run download "$run" -R jackmaiorino/spellbench \
    -n xmage-reviewed-build-5c10a435604070cb6381920ccb1d0acda7d4bc9e -D "$base/ci-build"
fi
printf '%s  %s\n' 49a6b34f712c8b77b482d6a5c4f1ce1d6e7a4469d4d093ee31f6f685f361d7f9 \
  "$base/ci-build/xmage-build/BUILD-MANIFEST.json" | shasum -a 256 -c

if [ ! -d "$base/python-deps/safetensors" ]; then
  UV_CACHE_DIR="$base/uv-cache" uv pip install --python "$py" --target "$base/python-deps" \
    'safetensors==0.6.2' 'jsonschema==4.26.0' 'psutil==7.2.2'
fi
export PYTHONPATH="$base/python-deps:$base/spellbench/python"
if [ ! -f "$base/java-inputs/CI-INPUTS.json" ]; then
  "$py" "$base/spellbench/python/tools/xmage_model_ci_inputs.py" --root "$base/java-inputs"
fi

if [ ! -f "$base/model-build/BUILD.json" ]; then
  export DZ_JAVAC="$java_home/bin/javac"
  cat > "$base/javac-one-core" <<'WRAPPER'
#!/bin/sh
exec "$DZ_JAVAC" -J-XX:ActiveProcessorCount=1 -J-XX:+UseSerialGC "$@"
WRAPPER
  chmod +x "$base/javac-one-core"
  inputs="$base/java-inputs"
  "$py" "$base/spellbench/python/tools/xmage_model_build.py" --compile-only --current-overlay \
    --inputs "$inputs" --search-inputs "$inputs" --magezero-inputs "$inputs" \
    --magezero-search-inputs "$inputs" --draftzero-gnn-inputs "$inputs" \
    --engine "$base/ci-build/xmage-build" --out "$base/model-build" --javac "$base/javac-one-core"
fi

if [ ! -f "$base/local-classes/mage/cards/repository/DatabaseUtils.class" ]; then
  mkdir -p "$base/local-classes" "$base/local-source"
  if ! git -C "$base/xmage-src" cat-file -e "$xmage^{commit}" 2>/dev/null; then
    git init -q "$base/xmage-src"
    git -C "$base/xmage-src" fetch --depth 1 https://github.com/magefree/mage.git "$xmage"
  fi
  git -C "$base/xmage-src" show "$xmage:Mage/src/main/java/mage/cards/repository/DatabaseUtils.java" |
    sed '/res += ";AUTO_SERVER=TRUE";/d' > "$base/local-source/DatabaseUtils.java"
  "$java_home/bin/javac" -J-XX:ActiveProcessorCount=1 --release 8 -Xlint:-options \
    -cp "$base/ci-build/xmage-build/lib/*" -d "$base/local-classes" "$base/local-source/DatabaseUtils.java"
fi

if [ ! -x "$base/dzgw-agent" ] || [ "$here/agent.go" -nt "$base/dzgw-agent" ]; then
  GOMAXPROCS=1 go -C "$here" build -p 1 -o "$base/dzgw-agent.tmp" .
  mv "$base/dzgw-agent.tmp" "$base/dzgw-agent"
fi
"$py" "$here/evaluate.py" prepare-database
"$py" "$here/evaluate.py" prepare-belief
OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 "$py" "$base/model/gnn_release.py" check "$base/model"
