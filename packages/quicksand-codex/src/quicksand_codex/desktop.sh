#!/bin/bash
# Launch an X11 session on the guest's private virtual display.
set -euo pipefail
export DISPLAY=:99
export XDG_RUNTIME_DIR=/run/quicksand-desktop
install -dm700 "$XDG_RUNTIME_DIR"
exec </dev/null >"$XDG_RUNTIME_DIR/session.log" 2>&1
Xvfb "$DISPLAY" -screen 0 1280x800x24 -nolisten tcp -noreset &
for i in {1..240}; do
  xdpyinfo >/dev/null 2>&1 && break
  sleep 0.01
done
xdpyinfo >/dev/null
eval "$(dbus-launch --sh-syntax)"
openbox &
xsetroot -solid '#183649'
# Give Openbox the root window before launching X clients. Racing the
# window manager can delay or prevent the first terminal from mapping.
for i in {1..240}; do
  xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id' && break
  sleep 0.01
done
xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id'
tint2 &
xterm -T 'Codex Terminal' -fa 'DejaVu Sans Mono' -fs 13 \
  -bg '#0b1923' -fg '#d9ecf1' -cr '#80ddc7' -geometry 88x25+65+65 \
  -e /bin/bash --noprofile --norc -i &
for i in {1..240}; do
  if xdotool search --onlyvisible --name '^Codex Terminal$' windowactivate --sync &&
    [[ $(xdotool getwindowfocus getwindowname) == 'Codex Terminal' ]]; then
    exit 0
  fi
  sleep 0.01
done
exit 1
