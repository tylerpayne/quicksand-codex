#!/bin/zsh
# Keep the post-stop check outside both timers. Never stop another user's VM.
set -euo pipefail
cd "${0:A:h:h}"
processes=$(ps -axo pid=,comm=)
for pid in ${(f)"$(print -r -- "$processes" | awk '/qemu-system-/{print $1}')"}; do
  if [[ -n "$pid" ]]; then
    paths=$(lsof -nP -p "$pid" -Fn || true)
    if [[ "$paths" == *"n$PWD/.work/"* || "$paths" == *"n$PWD"$'\n'* ]]; then
      echo "QEMU $pid is still using the benchmark workspace. Stopping the series." >&2
      exit 2
    fi
  fi
done
