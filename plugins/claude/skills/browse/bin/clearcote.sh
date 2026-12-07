#!/usr/bin/env bash
# launches Clearcote (Chromium with fingerprint patches in C++) as a Linux
# Chrome with this install's fixed seed. forwards every argument.
home="${BROWSE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/browse-skill}"
bin="$home/clearcote/chrome"
[ -x "$bin" ] || { echo "clearcote.sh: Clearcote missing; run browse.sh setup" >&2; exit 127; }

exec "$bin" "$@" "--fingerprint=$(cat "$home/seed")" \
  --fingerprint-platform=linux --fingerprint-brand=Chrome
