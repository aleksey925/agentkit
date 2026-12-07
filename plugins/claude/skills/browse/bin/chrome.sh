#!/usr/bin/env bash
# launches Google Chrome (Chromium if Chrome is missing) as an honest Linux
# Chrome. pass it as the browser executable; it forwards every argument.
for name in google-chrome-stable chromium; do
  bin="$(command -v "$name")" && break
done
[ -n "$bin" ] || { echo "chrome.sh: no Chrome or Chromium; run browse.sh setup" >&2; exit 127; }

extra=(--disable-blink-features=AutomationControlled)
case " $* " in
  *" --headless"*)
    # the UA goes in as a flag, not over CDP: a CDP override drops Client Hints
    # (empty brands) and never reaches workers, which still say HeadlessChrome
    ver="$("$bin" --version | grep -oE '[0-9]+' | head -1)"
    extra+=("--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/$ver.0.0.0 Safari/537.36"
            "--window-size=1920,1080" "--screen-info={1920x1080}")
    ;;
esac

exec "$bin" "$@" "${extra[@]}"
