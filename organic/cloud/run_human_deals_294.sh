#!/usr/bin/env bash
# Exp 294, third attempt: one shard of the games not yet saved, each game in a process of its own.
# Same build steps as run_human_native_294.sh; that script's two format runs are replaced by the deal driver.
set -euo pipefail
cd "$(dirname "$0")/../.."
sed '/^bash organic\/run_294.sh FDN$/d; /^bash organic\/run_294.sh MH3$/d' organic/cloud/run_human_native_294.sh > organic/cloud/build_human_294.sh
! grep -qE 'run_294.sh (FDN|MH3)' organic/cloud/build_human_294.sh
bash organic/cloud/build_human_294.sh
export ORGANIC_GONET=go ORGANIC_LIB=$PWD/organic/liborganic-294.so
python3 organic/compare_human_294.py deals --shard "${PAIR_START:?}" --shards "${SHARDS:-3}" --hours "${START_HOURS:-5}"
