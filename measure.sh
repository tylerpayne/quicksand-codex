#!/bin/bash
# Warm both images, then measure fresh guests sequentially.
set -euo pipefail
cd -P -- "$(dirname "${BASH_SOURCE[0]}")"
./run.sh python - < scripts/probe.py
bash scripts/verify-stop.sh
RUN_DIR=$(mktemp -d "$PWD/.work/samples.XXXXXXXX")
export RUN_DIR
mkdir -p runs
echo "Recording samples in $RUN_DIR"
for arm in codex slim; do
  if [[ $arm == codex ]]; then
    export QUICKSAND_HOME="$PWD/.work/home"
    image=$(cat .work/reference)
  else
    export QUICKSAND_HOME="$PWD/.work/comparison"
    image='python:3.12-slim'
    uvx quick-sandbox@0.17.0 run --no-network "$image" python - < scripts/probe.py
    bash scripts/verify-stop.sh
  fi
  uvx --from 'quick-sandbox==0.17.0' python scripts/boot.py "$image" "$RUN_DIR/$arm.csv" --loglevel WARNING
  echo "Measured $arm at $(date -u +%T)"
done
node scripts/commands.mjs
node scripts/summarize.mjs "$RUN_DIR" --write
dest="runs/$(date -u +%Y%m%dT%H%M%SZ)-${RUN_DIR##*/}"
mv "$RUN_DIR" "$dest"
echo "Saved results in $dest"
