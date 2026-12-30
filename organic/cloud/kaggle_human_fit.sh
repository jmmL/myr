#!/usr/bin/env bash
# Offline learning on public human examples, one shared model across T4s.
set -euo pipefail
cd "$(dirname "$0")/../.."
RUN=organic/runs/283-human-play
CACHE=/tmp/mtg-human283-cache
PY="${PY:-python3}"
mkdir -p "$RUN/pretrained" "$CACHE"
# Kaggle has internet enabled only to fetch the public pinned Parquet corpus
# and a pinned DuckDB reader; the base box's engine is unused.
"$PY" -m pip install -q duckdb==1.4.4
N=${CORES:-4}; N=${N%.*}; [ "$N" -gt 1 ] || N=2
export PYTHONUNBUFFERED=1
set +e
"$PY" organic/human_full.py --data "$CACHE/data" --parts "$CACHE/parts" --work "$CACHE/buckets" \
  --cards-meta organic/human_cards_meta.pt --out "$RUN/pretrained" --workers "$((N-1))" \
  --buckets 64 --batch 4096 --hours "${FIT_HOURS:-6.8}" --data-parallel
rc=$?
set -e
if [ -f "$CACHE/data/manifest.json" ]; then cp "$CACHE/data/manifest.json" "$RUN/cloud_manifest.json"; fi
"$PY" - "$rc" "$RUN" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[2]);rc=int(sys.argv[1]);complete=(p/'pretrained/complete.json').exists()
(p/'kaggle_fit_status.json').write_text(json.dumps({'exit_code':rc,'complete':complete,'checkpoint':(p/'pretrained/resume.pt').exists()},indent=2))
print('HUMAN_FIT_STATUS',json.dumps({'exit_code':rc,'complete':complete}),flush=True)
PY
# Collect periodic/resume artifacts even for partial training. The Mac-side
# collection gate certifies complete corpus coverage before verification.
exit 0
