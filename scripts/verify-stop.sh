#!/bin/bash
# Keep the post-stop check outside both timers. Never stop another user's VM.
set -euo pipefail
cd -P -- "$(dirname "${BASH_SOURCE[0]}")/.."
pids=$(ps -axo pid=,comm= | awk '/qemu-system-/ { print $1 }')
while IFS= read -r pid; do
  [[ -n "$pid" ]] || continue
  if ! paths=$(lsof -nP -p "$pid" -Fn); then
    echo "Could not inspect QEMU $pid. Stopping the series." >&2
    exit 2
  fi
  if [[ "$paths" == *"n$PWD/.work/"* || "$paths"$'\n' == *"n$PWD"$'\n'* ]]; then
    echo "QEMU $pid is still using the benchmark workspace. Stopping the series." >&2
    exit 2
  fi
done <<< "$pids"
