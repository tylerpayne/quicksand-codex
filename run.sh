#!/bin/bash
# Import once from a temporary loopback registry. Reuse the disk on later runs.
set -euo pipefail
cd -P -- "$(dirname "${BASH_SOURCE[0]}")"
export QUICKSAND_HOME="$PWD/.work/home"
if [[ ! -s .work/image/index.json || ! -s .work/image-summary.json ]]; then
  echo "Build the ARM64 image first with ./build.sh" >&2
  exit 1
fi
if [[ ! -s .work/first.json || ! -s .work/reference || ! -d "$QUICKSAND_HOME/cache/oci/images/v2" ]]; then
  node scripts/launch.mjs </dev/null >&2
  bash scripts/verify-stop.sh
fi
if (( $# == 0 )); then
  set -- /opt/entrypoint.sh -c 'python --version && node --version && rustc --version && go version'
fi
exec uvx quick-sandbox@0.17.0 run --no-network --pull never "$(cat .work/reference)" "$@"
