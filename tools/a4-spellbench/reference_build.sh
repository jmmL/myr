#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
ref=${1:-"$root/runs/a4-spellbench/reference"}
python="$root/draft-zero/.venv/bin/python"
java="$ref/jdk/bin"
inputs="$ref/model-inputs"

if [[ ! -f "$ref/model-build/BUILD.json" ]]; then
    nice -n 19 "$python" "$ref/combined-src/python/tools/xmage_model_build.py" \
        --engine "$ref/engine" --out "$ref/model-build" --javac "$java/javac" \
        --inputs "$inputs" --search-inputs "$inputs" --magezero-inputs "$inputs" \
        --magezero-search-inputs "$inputs" --draftzero-gnn-inputs "$inputs" \
        --compile-only --current-overlay
fi

database_source="$ref/engine/src/Mage/src/main/java/mage/cards/repository/DatabaseUtils.java"
grep -q 'res += ";AUTO_SERVER=TRUE";' "$database_source"
sed '/res += ";AUTO_SERVER=TRUE";/d' "$database_source" > "$ref/DatabaseUtils.java"
nice -n 19 "$java/javac" --release 8 -Xlint:-options -cp "$ref/engine/lib/*" \
    -d "$ref/local-classes" "$ref/DatabaseUtils.java"
nice -n 19 "$python" "$root/tools/a4-spellbench/reference_runtime.py" prepare --reference "$ref"
