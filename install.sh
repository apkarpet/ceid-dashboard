#!/bin/sh
# Sets up ceid-dashboard from a clone at ~/Ceid/.ceid-bot (course folders live next to it, under ~/Ceid).
# Safe to run again: it never overwrites your config or data. Passwords are not asked for or stored here.
set -e
BOT=$(dirname "$(readlink -f "$0")")
BIN="$HOME/.local/bin"; SHARE="$HOME/.local/share"

[ -x "$BOT/venv/bin/python" ] || python3 -m venv "$BOT/venv"
"$BOT/venv/bin/pip" install --quiet -r "$BOT/requirements.txt"

[ -e "$BOT/config.json" ] || cp "$BOT/config.example.json" "$BOT/config.json"
[ -e "$BOT/dashboard/curated.json" ] || cp "$BOT/dashboard/curated.example.json" "$BOT/dashboard/curated.json"

mkdir -p "$BIN" "$SHARE/applications" "$SHARE/icons/hicolor/scalable/apps"
for c in ceid-dashboard ceid-update; do ln -sfn "$BOT/bin/$c" "$BIN/$c"; done
cp "$BOT/bin/ceid-dashboard.desktop" "$SHARE/applications/"
cp "$BOT/bin/ceid-dashboard.svg" "$SHARE/icons/hicolor/scalable/apps/"

if [ -d "$HOME/.config/omarchy/plugins" ]; then         # desktop widget, Omarchy only
  mkdir -p "$HOME/.config/omarchy/plugins/apkarpet.ceid-widget"
  cp "$BOT/widget/manifest.json" "$BOT/widget/Widget.qml" "$HOME/.config/omarchy/plugins/apkarpet.ceid-widget/"
fi

cat <<EOF
Installed. Next:
  1. Put your UpnetID and course folders in $BOT/config.json
  2. Store the password in the system keyring (it asks for it, nothing is written to disk):
       secret-tool store --label='UPatras' service ceid-eclass username <your UpnetID>
  3. Optional, live timetable: store your Google Calendar's secret iCal address:
       secret-tool store --label='CEID Google Calendar' service ceid-gcal username ical-url
  4. Run  ceid-update --dry-run  once to check the login, then  ceid-update  and  ceid-dashboard
EOF
