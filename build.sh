#!/bin/bash
# Rebuild the single-version ARM image from public GHCR layers.
set -euo pipefail
cd -P -- "$(dirname "${BASH_SOURCE[0]}")"
for tool in node jq openssl bsdtar curl; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
manifest=codex-universal-arm64.json
sha() { openssl dgst -sha256 -r "$1" | cut -d' ' -f1; }
if [[ $(sha "$manifest") != 243822ac2ff9af81579d561383e55f7468825ee60d171b5ed98a5516592b349a ]]; then
  echo "Upstream manifest digest mismatch" >&2
  exit 1
fi
if [[ -f .work/image-summary.json && -f .work/image/index.json ]]; then
  node scripts/check-image.mjs
  exit
fi

mkdir -p .work/source
base='https://ghcr.io/v2/openai/codex-universal/blobs'
fetch_blob() {
  local dg=$1 size=$2 dst=$3 free token
  if [[ -f "$dst" && "$(sha "$dst")" == "${dg#sha256:}" ]]; then
    echo "Reusing verified $dst"
    return
  fi
  free=$(df -k . | awk 'END {print $4}')
  (( free*1024-size > 12*1024**3 )) || { echo 'Low disk space' >&2; return 1; }
  echo "Fetching $dst ($size bytes)"
  token=$(curl -fsS --max-time 20 'https://ghcr.io/token?service=ghcr.io&scope=repository:openai/codex-universal:pull' | jq -er .token)
  curl -fsSL --connect-timeout 10 --speed-limit 16384 --speed-time 30 --max-time 600 \
    --max-filesize "$size" -H "Authorization: Bearer $token" "$base/$dg" -o "$dst.part"
  if [[ "$(sha "$dst.part")" != "${dg#sha256:}" ]]; then
    echo "Digest mismatch at $dst" >&2
    return 1
  fi
  mv "$dst.part" "$dst"
}
fetch_blob "$(jq -er .config.digest "$manifest")" "$(jq -er .config.size "$manifest")" .work/arm64-config.json
for idx in {0..23}; do
  fetch_blob "$(jq -er ".layers[$idx].digest" "$manifest")" "$(jq -er ".layers[$idx].size" "$manifest")" ".work/source/$idx.gz"
done
node scripts/inventory.mjs
node scripts/build.mjs
node scripts/check-image.mjs
# Unchanged layers have a second hard link under .work/image.
for idx in {0..23}; do
  unlink ".work/source/$idx.gz"
done
