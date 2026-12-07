#!/usr/bin/env bash
# entry point for the browse skill: agent-browser driving a masked browser.
#   browse.sh setup [update]             install what is missing (update: all)
#   browse.sh [-m MODE] <cmd> [args...]  any agent-browser command
#   browse.sh mode                       print the session's current mode
# modes, weakest to strongest: chrome (default), stealth, headed. `open` that
# lands on a bot-check page closes the browser and retries in the next mode.
set -uo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export BROWSE_CACHE="${BROWSE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/agentkit/browse}"
AB="$BROWSE_CACHE/agent-browser/node_modules/.bin/agent-browser"
MODES=(chrome stealth headed)

say() { echo "browse: $*" >&2; }

install_clearcote() {
  local arch="$1" url dir="$BROWSE_CACHE/clearcote" tmp
  url="$(curl -fsSL https://api.github.com/repos/clearcotelabs/clearcote-browser/releases |
    grep -o "https://[^\"]*-linux-$arch\.tar\.xz" | head -1)"
  [ -n "$url" ] || { say "no Clearcote build for linux-$arch"; return 1; }
  if [ -f "$dir/.source" ] && [ "$(cat "$dir/.source")" = "$url" ]; then
    return 0
  fi
  tmp="$(mktemp -d)"
  (cd "$tmp" && curl -fsSLO "$url" && curl -fsSLO "$url.sha256" &&
    sha256sum -c "$(basename "$url").sha256" >/dev/null) || {
    say "Clearcote download or checksum failed"; rm -rf "$tmp"; return 1; }
  rm -rf "$dir" && mkdir -p "$dir" && tar -xJf "$tmp/$(basename "$url")" -C "$dir" &&
    echo "$url" > "$dir/.source"
  rm -rf "$tmp"
}

setup() {
  local update="${1:-}" deb cc tmp
  case "$(uname -m)" in
    x86_64) deb=amd64 cc=x64 ;;
    aarch64 | arm64) deb=arm64 cc=arm64 ;;
    *) say "unsupported arch $(uname -m)"; return 1 ;;
  esac
  mkdir -p "$BROWSE_CACHE/state"

  # a fresh container has an empty apt index
  sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq &&
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates xz-utils xvfb \
      fonts-liberation fonts-noto-color-emoji >/dev/null || return 1

  if [ ! -x "$AB" ] || [ "$update" = update ]; then
    mise exec node@lts -- npm install --silent --prefix "$BROWSE_CACHE/agent-browser" \
      agent-browser@latest || return 1
  fi

  if ! command -v google-chrome-stable >/dev/null || [ "$update" = update ]; then
    tmp="$(mktemp -d)"
    curl -fsSLo "$tmp/chrome.deb" \
      "https://dl.google.com/linux/direct/google-chrome-stable_current_$deb.deb" &&
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$tmp/chrome.deb" >/dev/null
    rm -rf "$tmp"
    command -v google-chrome-stable >/dev/null || return 1
  fi

  # stealth is optional: chrome mode works without it
  install_clearcote "$cc" || say "stealth/headed modes will fall back to chrome"

  [ -s "$BROWSE_CACHE/seed" ] || od -An -tx8 -N8 /dev/urandom | tr -d ' \n' > "$BROWSE_CACHE/seed"
  # timezone of the exit IP: a UTC clock next to a non-UTC IP is a bot tell
  if [ ! -s "$BROWSE_CACHE/tz" ] || [ "$update" = update ]; then
    curl -fsS --max-time 5 https://ipinfo.io/timezone > "$BROWSE_CACHE/tz.new" 2>/dev/null &&
      grep -qE '^[A-Za-z_]+/[A-Za-z_/+-]+$' "$BROWSE_CACHE/tz.new" &&
      mv "$BROWSE_CACHE/tz.new" "$BROWSE_CACHE/tz"
    rm -f "$BROWSE_CACHE/tz.new"
    [ -s "$BROWSE_CACHE/tz" ] || echo UTC > "$BROWSE_CACHE/tz"
  fi
  say "ready: $("$AB" --version), $(google-chrome-stable --version | xargs), clearcote $(
    [ -f "$BROWSE_CACHE/clearcote/.source" ] && basename "$(cat "$BROWSE_CACHE/clearcote/.source")" .tar.xz ||
      echo missing), tz $(cat "$BROWSE_CACHE/tz")"
}

# sets the env agent-browser reads when its daemon starts
apply_mode() {
  unset AGENT_BROWSER_ARGS AGENT_BROWSER_HEADED AGENT_BROWSER_USER_AGENT AGENT_BROWSER_INIT_SCRIPTS
  TZ="$(cat "$BROWSE_CACHE/tz" 2>/dev/null || echo UTC)"
  export TZ
  case "$1" in
    chrome) export AGENT_BROWSER_EXECUTABLE_PATH="$SKILL_DIR/bin/chrome.sh" ;;
    stealth) export AGENT_BROWSER_EXECUTABLE_PATH="$SKILL_DIR/bin/clearcote.sh" ;;
    headed)
      export AGENT_BROWSER_EXECUTABLE_PATH="$SKILL_DIR/bin/clearcote.sh"
      export AGENT_BROWSER_HEADED=1
      ;;
  esac
}

next_mode() {
  local i
  for i in "${!MODES[@]}"; do
    [ "${MODES[$i]}" = "$1" ] && echo "${MODES[$((i + 1))]:-}" && return
  done
}

# prints why the current page looks like a bot check, or nothing. the result
# is tagged: agent-browser may append page notes (WebMCP) after it
block_reason() {
  "$AB" eval '"BR:" + (() => {
    const t = document.title || "";
    const h = document.documentElement ? document.documentElement.outerHTML.slice(0, 300000) : "";
    const x = document.body ? document.body.innerText.slice(0, 3000) : "";
    if (/just a moment|checking your browser|performing security verification/i.test(t + " " + x.slice(0, 300)))
      return "wait:Cloudflare challenge";
    if (/attention required|verify (that )?you are (a )?human|are you a robot|pardon our interruption|robot check|ddos-guard|prove your humanity/i.test(t))
      return "bot check: " + t;
    if (/^you.ve been blocked by network security/i.test(x)) return "Reddit";
    if (/captcha-delivery\.com/.test(h)) return "DataDome";
    if (/px-captcha/.test(h)) return "PerimeterX";
    if (/Incapsula incident ID/i.test(x)) return "Imperva";
    if (/^access denied/i.test(t) && /reference #|errors\.edgesuite/i.test(x + h)) return "Akamai";
    return "";
  })()' 2>/dev/null | grep -o '"BR:[^"]*"' | head -1 | sed -e 's/^"BR://' -e 's/"$//'
}

# a Cloudflare interstitial often clears itself in a few seconds
wait_unblocked() {
  local reason i
  for i in 1 2 3 4 5 6; do
    reason="$(block_reason)"
    case "$reason" in
      wait:*) sleep 2.5 ;;
      *) echo "$reason"; return ;;
    esac
  done
  echo "${reason#wait:}"
}

[ "${1:-}" = setup ] && { setup "${2:-}"; exit $?; }

if [ ! -x "$AB" ] || ! command -v google-chrome-stable >/dev/null; then
  say "first run: installing (one time per container)"
  setup || exit 1
fi

# -m is ours, so it is taken out; only before the command, where it can't be
# a text argument like `type @e3 -m`
session="${AGENT_BROWSER_SESSION:-default}"
cmd="" mode_arg=""
args=()
while [ $# -gt 0 ]; do
  if [ -z "$cmd" ]; then
    case "$1" in
      -m | --mode) mode_arg="${2:-}"; shift 2 || shift; continue ;;
      --session)
        session="${2:-default}"
        args+=("$1" "${2:-}"); shift 2 || shift; continue
        ;;
      -*) ;;
      *) cmd="$1" ;;
    esac
  fi
  args+=("$1")
  shift
done
set -- "${args[@]}"
export AGENT_BROWSER_SESSION="$session"
mkdir -p "$BROWSE_CACHE/state"
mode_file="$BROWSE_CACHE/state/$session.mode"
mode="$(cat "$mode_file" 2>/dev/null || echo chrome)"

if [ -n "$mode_arg" ]; then
  case " ${MODES[*]} " in
    *" $mode_arg "*) ;;
    *) say "unknown mode '$mode_arg' (use: ${MODES[*]})"; exit 2 ;;
  esac
  # the daemon keeps the browser it started with, so a new mode needs a relaunch
  [ "$mode_arg" != "$mode" ] && "$AB" close >/dev/null 2>&1
  mode="$mode_arg"
fi
if [ "$mode" != chrome ] && [ ! -x "$BROWSE_CACHE/clearcote/chrome" ]; then
  say "Clearcote is not installed, using chrome mode"
  mode=chrome
fi
echo "$mode" > "$mode_file"
apply_mode "$mode"

case "$cmd" in
  mode) echo "$mode"; exit 0 ;;
  close)
    "$AB" "$@"; rc=$?
    if [[ " $* " == *" --all "* ]]; then rm -f "$BROWSE_CACHE"/state/*.mode; else rm -f "$mode_file"; fi
    exit $rc
    ;;
  open | goto | navigate) ;;
  *) exec "$AB" "$@" ;;
esac

while :; do
  out="$("$AB" "$@" 2>&1)"
  rc=$?
  printf '%s\n' "$out"
  if [ $rc -ne 0 ]; then
    # one slow third-party script can time out the load event of a usable page
    [[ "$out" == *"waiting for load state"* ]] || exit $rc
    title="$("$AB" get title 2>/dev/null | head -1)"
    [ -z "$title" ] && exit $rc
    say "load did not finish, but the page is open: $title"
  fi
  [ "${BROWSE_AUTO:-1}" = 0 ] && exit 0
  reason="$(wait_unblocked)"
  [ -z "$reason" ] && exit 0
  next="$(next_mode "$mode")"
  if [ -z "$next" ]; then
    say "BLOCKED in '$mode' mode ($reason); no stronger mode left"
    exit 3
  fi
  if [ ! -x "$BROWSE_CACHE/clearcote/chrome" ]; then
    say "BLOCKED in '$mode' mode ($reason); stronger modes need Clearcote: run setup"
    exit 3
  fi
  say "blocked in '$mode' mode ($reason); retrying in '$next' mode"
  "$AB" close >/dev/null 2>&1
  mode="$next"
  echo "$mode" > "$mode_file"
  apply_mode "$mode"
done
