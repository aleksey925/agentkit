#!/usr/bin/env bash
# fallback entry point for the browse skill: Playwright MCP on the same Chrome
# and masking as browse.sh's chrome mode. used as the .mcp.json command, or:
#   playwright-mcp.sh setup    one-time: install Chrome (via browse.sh setup)
#   playwright-mcp.sh          run the MCP server on stdio (masked)
set +e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$DIR/.."
BROWSE_CACHE="${BROWSE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/agentkit/browse}"

if [ "$1" = "setup" ]; then
  exec "$SKILL_DIR/browse.sh" setup
fi

TZ="$(cat "$BROWSE_CACHE/tz" 2>/dev/null || echo UTC)"
export TZ

exec mise exec node@lts -- npx -y @playwright/mcp@latest \
  --headless --browser chromium --no-sandbox \
  --executable-path "$SKILL_DIR/bin/chrome.sh" \
  --viewport-size 1920x1080 \
  "$@"
