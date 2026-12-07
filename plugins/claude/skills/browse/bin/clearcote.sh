#!/usr/bin/env bash
# launches Clearcote (Chromium with fingerprint patches in C++) as a Linux
# Chrome with this install's fixed seed. forwards every argument.
cache="${BROWSE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/agentkit/browse}"
bin="$cache/clearcote/chrome"
[ -x "$bin" ] || { echo "clearcote.sh: Clearcote missing; run browse.sh setup" >&2; exit 127; }

exec "$bin" "$@" "--fingerprint=$(cat "$cache/seed")" \
  --fingerprint-platform=linux --fingerprint-brand=Chrome
