#!/bin/bash
set -eu
root=$(cd -- "$(dirname -- "$0")" && pwd)
release=$1
node_bin=$2
out=$3
kernel="$release/mtg-kernel-b10699af92d264783ad3d8ecb7188afb8c5f13ce"
"$node_bin" "$root/native-files.mjs" "$release" "$release/mtg-kernel-main/web/engine/engine.js"
cp "$root/openings.rs" "$kernel/mtg-kernel/examples/basilisk_openings.rs"
cd "$kernel"
env CARGO_TARGET_DIR="$release/target" RUSTUP_TOOLCHAIN=1.98.0 CARGO_INCREMENTAL=0 \
  cargo build --offline --jobs 1 --example basilisk_openings
"$release/target/debug/examples/basilisk_openings" "$release/native-source.json" > "$out"
