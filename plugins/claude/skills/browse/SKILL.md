---
name: browse
description: Access websites with the guarantee of accurate, up-to-date data
---

Alternative way to reach websites when the default `WebFetch` / `WebSearch`
don't work (site blocks them, returns incomplete content, JS-only pages, etc.).

Use the **`browse.sh`** runner shipped next to this file - a wrapper around
**agent-browser** (a native CLI that drives a browser for agents) that picks
the browser, masks it, and switches to a stronger mode by itself when a site
shows a bot check. Call it by its absolute path, `SKILL_DIR/browse.sh`. It
forwards every argument to agent-browser, so `browse.sh open`,
`browse.sh snapshot`, `browse.sh click @e2` behave exactly like the underlying
commands.

## File resolution

`SKILL_DIR` is the absolute path of the folder that contains this SKILL.md.

## Setup

Nothing to do: the first command installs everything (once per container, about
a minute). To install ahead of time, or to update all parts to their latest
versions:

```bash
"SKILL_DIR/browse.sh" setup          # install what is missing
"SKILL_DIR/browse.sh" setup update   # refresh agent-browser, Chrome, Clearcote
```

It installs Google Chrome, Xvfb and common fonts with `apt` (x86_64 and arm64).
The rest goes to one cache folder:

    $BROWSE_CACHE        default: ~/.cache/agentkit/browse
      agent-browser/     the agent-browser CLI
      clearcote/         the Clearcote browser
      seed, tz           fingerprint seed, timezone of the exit IP
      state/             the current mode of each session

On a machine that is rebuilt often, such as a container, set `BROWSE_CACHE` to
a folder that survives the rebuild. Chrome and the `apt` packages are installed
again after a rebuild either way.

## Usage

A background daemon starts on the first command and persists, so calls chain
and keep the session warm:

```bash
"SKILL_DIR/browse.sh" open example.com
"SKILL_DIR/browse.sh" snapshot -i  # interactive elements; refs like @e2
"SKILL_DIR/browse.sh" click @e2
"SKILL_DIR/browse.sh" type @e3 "hello"
"SKILL_DIR/browse.sh" screenshot out.png
"SKILL_DIR/browse.sh" close
```

- prefer `snapshot` over screenshots - it's text, token-cheap, and yields `@eN`
  refs to act on. `snapshot -i` lists only the interactive elements.
- add `--json` for machine-readable output (`snapshot --json`).
- SPAs render async: `wait 3000` or `wait <selector>` after `open`. Avoid
  `wait --load networkidle` on shops and news sites: their trackers never go
  quiet, so it times out after 25 s.
- read data without a screenshot: `get text|html|value|attr|title|url @e2`, or
  `eval '<js>'`.
- run parallel pages with isolated state: `--session <name>`. Each session
  keeps its own mode.

Command groups:

- nav: `open`, `close`, `back`, `forward`, `reload`, `tab`
- interact: `click`, `fill`, `type`, `press`, `hover`, `check`/`uncheck`,
  `select`
- read: `snapshot`, `screenshot`, `get`, `is`
- advanced: `eval <js>`, `wait`, `find`, `batch`

Full reference: `"SKILL_DIR/browse.sh" skills get core --full`.

### Page tips

- **Cookie banners get in the way.** Some leave the page text empty until
  accepted; others make `click` fail with `Element ... is covered by ...`. Look
  for an "Accept" / "Allow all" / "Αποδοχή" button in `snapshot -i` and click
  it first.
- **Search boxes with suggestions** (most shop SPAs) often ignore `fill`:
  `click @eN`, then `type @eN "query"`, `wait 1500`, `press Enter`.
- **Long lists** (search results, prices):
  `get text body | grep -i -A8 "<term>"` is cheaper than a full snapshot.
- **Load timeout.** A slow third-party script can time out `open`. If the
  runner prints `load did not finish, but the page is open`, just go on.
- **WebMCP tools.** Some sites publish tools for agents, and `open` then lists
  them with `agent-browser webmcp invoke ...` commands. Run those through
  `browse.sh` (same arguments) if one fits the task; ignoring them is fine.

## Modes

The runner has three modes, weakest to strongest. A session starts in `chrome`.

| Mode      | Browser                               | Use                                      |
| --------- | ------------------------------------- | ---------------------------------------- |
| `chrome`  | Google Chrome stable, headless        | default: newest engine, fast, most sites |
| `stealth` | Clearcote, headless                   | sites that block `chrome`                |
| `headed`  | Clearcote in a virtual display (Xvfb) | sites that block `stealth`               |

- **Automatic switch.** After `open`, the runner checks the page for a bot
  check (Cloudflare, DataDome, PerimeterX, Imperva, Akamai, Reddit). It waits a
  few seconds for a Cloudflare check to pass by itself. If the page stays
  blocked, it prints
  `blocked in 'chrome' mode (...); retrying in 'stealth' mode`, restarts the
  browser in the next mode and opens the page again.
- **The mode sticks** to the session until `close`, so the following commands
  run in the same browser. `close` resets the session to `chrome`.
- **Blocked everywhere.** `open` prints `BLOCKED in 'headed' mode` and exits
  with code 3. Stealth can't fix this - the cause is most likely the IP's
  reputation or a CAPTCHA that needs a person. Tell the user; don't retry in a
  loop.
- **Pick a mode yourself** with `-m` before the command:
  `browse.sh -m stealth open <url>`. Switching restarts the browser, so cookies
  and tabs of the session are lost. `browse.sh mode` prints the current mode.
- `BROWSE_AUTO=0` turns the automatic switch off.

Why `chrome` is the default and not `stealth`: Clearcote's free build is an
older Chromium (behind current stable) and still a pre-release, so it is the
step up, not the everyday browser.

## Masking

No JS patching: every mode shows one consistent real browser, which current bot
checks trust more than a disguise.

- `chrome`: a real Chrome on Linux. Only the `HeadlessChrome` word in the user
  agent is replaced, through a Chrome flag, so `navigator`, workers and the
  `Sec-CH-UA` headers agree; screen and window are 1920x1080;
  `navigator.webdriver` is false. Known leak it can't close: the CDP automation
  signal (`Runtime.enable`) that some vendors check.
- `stealth` / `headed`: Clearcote changes the fingerprint inside the C++ engine
  (no CDP leak, coherent GPU, screen, fonts), presenting Linux Chrome with a
  fixed per-install seed.
- all modes: the timezone matches the exit IP, emoji and common fonts are
  installed.

A bad IP (datacenter, or one that a site has seen too often) gets blocked in
every mode - the browser can't fix that.

## Limitations

- If a command hangs, the daemon is wedged -
  `"SKILL_DIR/browse.sh" close --all`, then retry.
- agent-browser warns on each `stealth` launch that the Chromium version is
  behind stable. That is expected; ignore it.

## Fallback (just in case)

A Playwright MCP variant is kept as a backstop, in case agent-browser itself
breaks. It runs the same Chrome as `chrome` mode, with the same masking:
[playwright-mcp/playwright-mcp.md](playwright-mcp/playwright-mcp.md).
