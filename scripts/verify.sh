#!/bin/bash
# Run explicitly inside the guest via bash -s. Fail if a tool is missing.
set -eu
source /etc/os-release
printf '%s %s\n' "$PRETTY_NAME" "$(uname -m)"
cat /proc/sys/kernel/random/boot_id
df -B1 /
dpkg-query -W | wc -l
report() {
  local name=$1 out
  if out=$("$@" 2>&1); then
    printf '%-16s %s\n' "$name" "$(printf '%s\n' "$out" | awk 'NF{print;exit}')"
  else
    printf 'FAILED %s\n%s\n' "$*" "$out"
    failed=1
  fi
}
failed=0
for name in python pip uv poetry pytest ruff mypy black node npm pnpm yarn tsc eslint prettier bun rustc cargo rustfmt ruby php composer java javac mvn swift git rg jq make gcc cmake ninja clang sqlite3 protoc; do
  report "$name" --version
done
report go version
report elixir --version
report erl -version
report gradle --version
report git lfs version
command -v bazelisk
exit "$failed"
