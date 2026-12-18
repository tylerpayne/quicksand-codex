#!/bin/bash
# Set up a deliberately broken program and position two windows inside the VM.
set -euo pipefail
export DISPLAY=:99 GSETTINGS_BACKEND=keyfile
cat >/tmp/total.py <<'PY'
"""Check the total for a customer order."""

def total(prices):
    return len(prices)


prices = [19, 8, 15]
print(f"Items   {len(prices)}")
print(f"Total   £{total(prices)}")
PY
chown ubuntu:ubuntu /tmp/total.py
xhost +si:localuser:ubuntu
xdotool search --onlyvisible --name '^Codex Terminal$' windowsize 504 448 windowmove 732 154
runuser -u ubuntu -- /bin/bash -eu -c '
  view=org.xfce.mousepad.preferences.view
  gsettings set "$view" show-line-numbers true
  gsettings set "$view" use-default-monospace-font false
  gsettings set "$view" font-name "DejaVu Sans Mono 14"
  gsettings set "$view" color-scheme classic
  exec mousepad --disable-server /tmp/total.py
' </dev/null >/tmp/editor.log 2>&1 &
for i in {1..100}; do
  if xdotool search --onlyvisible --name "total.py - Mousepad" \
      windowsize 656 544 windowmove 40 102 windowactivate --sync; then
    exit 0
  fi
  sleep 0.05
done
exit 1
