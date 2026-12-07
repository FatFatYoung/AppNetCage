# AppNetCage

**Per-app network blocker for Windows, managed from a local web UI.**

> 🌐 **Website**: [fatfatyoung.github.io/AppNetCage](https://fatfatyoung.github.io/AppNetCage/) — downloads, changelog, and the auto-update manifest ([latest.json](https://fatfatyoung.github.io/AppNetCage/latest.json)).

AppNetCage cuts individual programs off from the network. Pick an executable,
click Block, and Windows Firewall rules are created for it — inbound and
outbound — so that program can no longer talk to anything, while everything
else on the machine keeps working. Click Unblock to release it.

The management interface is a web page served by the tool itself on a random
loopback port (`http://127.0.0.1:<port>`). It never leaves the loopback
interface, needs no internet connection, and ships in two languages: English
and Simplified Chinese. Access is protected by a one-time token: the tool opens
your browser with the token attached, and every API call must carry it.

No drivers. No proxies. No background service. Just firewall rules and a
local page.

## Features

### Blocking

- One-click **block / unblock** per program (batch selection supported)
- Each blocked executable gets **two Windows Firewall rules** — one inbound, one outbound
- **Companion executables are covered**: if a program's directory contains sibling
  executables (launchers, updaters, helper processes), rules are created for each
  of them, not just the main binary
- **Idempotent**: blocking an already-blocked program is detected and skipped,
  with a clear message instead of duplicated rules
- **Unblocking deletes the rules** — nothing is left behind

### Program discovery

- Scans **installed programs** from the registry uninstall entries (name, install
  location, `DisplayIcon` path)
- Scans **desktop shortcuts** (`.lnk` files resolved to their real targets,
  including per-user, public and OneDrive desktops)
- Resolves the actual executable behind `DisplayIcon` and shortcut indirection
- Shows **program icons** in the UI (extracted and served as inline images)

### Web UI

- Served on a random loopback port — **loopback only**, never exposed to the network
- **Token-protected**: a one-time token is passed via the URL fragment (never
  sent in `Referer`, never logged) and exchanged for a session token; API calls
  without it are rejected with `401`
- Bilingual: **English / Simplified Chinese**, switchable in the page
- Two program views: **Desktop** (quick picks) and **All programs**
- Live status: which programs are currently caged
- Toast notifications report every rule created, skipped or failed
- Clean shutdown from the page (no orphan process left behind)

### Safety and lifecycle

- **Auto elevation**: the tool asks for Administrator on startup (firewall rules
  require it) and refuses to run without it
- **Firewall is checked first**: all three profiles (domain / private / public)
  are enabled before any rule is written, so blocking cannot silently do nothing
- **Auditable rule naming**: every rule is named
  `AppBlock_<YYYYMMDDTHHMMSS>_<program>~<out|in>~<exe>` — a sortable
  timestamp plus the program, the direction and the exact executable, so
  each rule is individually identifiable in
  `netsh advfirewall firewall show rule name=all` (`~` is the separator
  because netsh rejects `|` in rule names; duplicate executable names get a
  `#N` suffix). Legacy `AppBlock_<program>` rules from v1.0.0 are still
  recognized and manageable.
- **Rules outlive the tool**: firewall rules are **persistent** — closing the
  tool or rebooting does NOT lift a block. This is by design (a block that
  disappears when the tool exits would be useless). The UI warns you at shutdown
  how many rules stay active, keeps a running count of active rules on the
  **Cleanup Rules** button, and offers that panel to review and delete them
  (individually or all).
- **Watchdog exit**: closing the tab behaves like the **Close Tool** button —
  the page says goodbye on unload and the process exits a few seconds later
  (rules stay; an F5 reload cancels it and keeps working). If the browser
  crashes or vanishes without goodbye, the process terminates itself 60
  minutes after the last client connection instead of lingering forever.

## How it works

Blocking is implemented entirely with the built-in `netsh advfirewall` commands.

When you block a program named `Foo` whose executable is `C:\Foo\foo.exe`:

1. Windows Firewall is switched on for all profiles (if it was off).
2. Any stale rules for this program (any timestamp) are deleted first (clean slate).
3. For every executable found in the program's directory, two rules are added:

   ```
   netsh advfirewall firewall add rule name="AppBlock_20261202T153000_Foo~out~foo.exe" dir=out action=block program="C:\Foo\foo.exe" enable=yes profile=any
   netsh advfirewall firewall add rule name="AppBlock_20261202T153000_Foo~in~foo.exe"  dir=in  action=block program="C:\Foo\foo.exe" enable=yes profile=any
   ```

4. The UI reports exactly how many rules were created and which executables were
   covered.

Unblocking deletes every rule whose display name matches the program. The
"blocked" list in the UI is built by listing the firewall rules and collecting
the `AppBlock_` names, so it always reflects the real firewall state — even if you edited rules by hand.

Because rules bind to a **specific executable path**, a copy of the program run
from a different location is a different path and is not covered. Block the
program where it actually lives.

## Requirements

- Windows 10 or Windows 11 (Windows Firewall / `netsh advfirewall`)
- Administrator privileges (requested automatically)
- Python 3.9+ to run from source (not needed for the standalone exe)

## Getting started

### Run from source

```bat
python src\appnetcage.py
```

On startup the tool:

1. checks for Administrator rights (re-launches itself elevated if missing),
2. starts the local web server on an OS-assigned loopback port,
3. opens your default browser to `http://127.0.0.1:<port>/#token=<one-time-token>`.

### Build a standalone exe

```bat
pip install pyinstaller
build.bat
```

The result is `dist\AppNetCage.exe` — a single-file, windowed executable with an
UAC admin manifest and a version resource (1.2.0.0). `build.bat` is safe to run
repeatedly; it never deletes previous build output beyond what PyInstaller
itself replaces.

### First run

When the UAC prompt appears, accept it — without Administrator rights firewall
rules cannot be created. Then just use the page:

1. Open the **Desktop** or **All programs** tab.
2. Select one or more programs.
3. Click **Block**. Toasts show each rule as it is created.
4. Verify the lock badges on the caged cards; click **Unblock** to release anything.

## HTTP API reference

All endpoints are served on `http://127.0.0.1:<port>` and return JSON (`utf-8`).
Every `/api/*` call requires an `X-Token` header with the session token;
requests without it are answered `401`. The HTML page itself is unauthenticated
(it contains no data).

| Method | Path | Payload | Response | Notes |
|---|---|---|---|---|
| GET | `/` | — | HTML | The web UI (also `/index.html`) |
| POST | `/api/session` | `{"token": "<url-token>"}` | `{"session": "<session-token>"}` | One-time exchange: the URL token is burned after first use; a request carrying a valid `X-Token` re-confirms the session |
| GET | `/api/programs` | — | `{"all": {...}, "desktop": {...}, "blocked": [...]}` | Program scan with icons; `blocked` is read live from the firewall |
| GET | `/api/rules` | — | `{"rules": [{"rule_name", "program", "dir", "exe"}]}` | Raw `AppBlock_` firewall rules (for the Cleanup panel) |
| POST | `/api/block` | `{"names": ["Foo", ...]}` | `{"results", "events", "rules_ok", "rules_skip", "rules_fail"}` | Creates `AppBlock_` rules for each program |
| POST | `/api/unblock` | `{"names": ["Foo", ...]}` | `{"results", "events", "rules_ok", "rules_skip", "rules_fail"}` | Deletes the `AppBlock_` rules |
| POST | `/api/cleanup` | `{"rule_names": [...]}` or `{"all": true}` | `{"deleted", "count", "events", "rules_ok", "rules_fail", "still_blocked"}` | Deletes selected / all `AppBlock_` rules; `still_blocked` lists the programs that keep at least one rule afterwards |
| POST | `/api/shutdown` | — | `{"ok": true}` | Stops the tool after replying |
| POST | `/api/bye` | — | `{"ok": true}` | Page is unloading (tab closed): the tool exits shortly after, like `shutdown` |
| GET | `/api/update-check` | — | `{"ok", "state", "current", "latest", "notes", …}` | Update snapshot (`state`: idle/available/downloading/ready/installing/failed); kicks a background check on first use |
| POST | `/api/update-download` | — | snapshot or `{"ok": false, "error"}` | Download the release exe and verify it (size + PE + FileVersion + SHA-256) |
| POST | `/api/update-install` | — | snapshot | Hand the verified exe to an applier process: backup anchor, swap, health check, auto-rollback |
| POST | `/api/update-skip` | `{"version": …}` | `{"ok": true}` | Skip a version (per-version skip list) |

`events` is a stream of typed toast messages (`info` / `warn` / `err` / `ok`)
with i18n keys, so the UI can render each event in the active language.

## Configuration

There is no config file. Two constants at the top of `src/appnetcage.py` control
the essentials:

| Constant | Default | Meaning |
|---|---|---|
| `RULE_PREFIX` | `AppBlock_` | Prefix of every firewall rule the tool creates |
| `PORT` | `0` | Loopback port; `0` = OS-assigned random free port |

Change them before building if you need different values.

## Project structure

```
AppNetCage/
├── src/appnetcage.py   # application (firewall engine + embedded web UI)
├── appnetcage.spec     # PyInstaller spec (single-file, windowed, UAC admin)
├── version_info.txt    # Windows version resource for the exe
├── build.bat           # safe build script (never removes dist/build)
├── README.md
├── LICENSE             # MIT
├── .gitignore          # build/ dist/ are never committed
└── .gitattributes
```

## Troubleshooting

**The UAC prompt was declined.** The tool cannot create firewall rules without
Administrator rights and will not run. Start it again and accept the prompt.

**The browser did not open.** Restart the tool — it opens the browser with the
one-time access token attached. The page cannot be opened manually without that
token (by design).

**The page says "no valid session".** The one-time URL token was already
exchanged or is missing. Restart the tool to get a fresh one.

**The program still reaches the internet after blocking.** Check that you
blocked the executable that is actually running (the tool covers every exe in
the program's directory; executables elsewhere — plugins, runtimes, copies in
other folders — are separate paths). Also make sure the program was not
restarted before the rules were created.

**How do I see or clean up the rules?**

```bat
netsh advfirewall firewall show rule name=all
netsh advfirewall firewall delete rule name="<exact rule name from the listing>"
```

Or simply select the program and click **Unblock**.

**Where did the tool go?** By design closing the tab (or the Close Tool
button) stops the process a few seconds later, and after a browser crash the
watchdog stops it 60 minutes after the last client connection. Rules always
stay. It is not meant to run resident.

## Action log

Every block / unblock / cleanup action is appended to

```
%LOCALAPPDATA%\AppNetCage\appnetcage.log
```

with an ISO timestamp, action, program, rule name, result and the `netsh`
return code. **This log is for self-checking only — it is not tamper-proof**
(it lives in a user-writable directory). Do not treat it as an audit trail.

## Rule lifecycle (read this once)

1. Rules created by this tool are **persistent**: they survive tool exit and
   reboots. A blocked program stays blocked until you unblock it or delete the
   rules.
2. The tool never creates rules on its own — every `AppBlock_` rule exists
   because you (or someone with admin rights) blocked that program.
3. The UI keeps you honest about it: the **Cleanup Rules** button shows how
   many rules are active, the shutdown confirmation tells you how many will
   stay, and that panel lets you review and delete them.
4. To wipe everything by hand: `netsh advfirewall firewall show rule name=all`,
   then delete each `AppBlock_` rule.

## Project scope

This tool stays small on purpose. The rule for adding anything:

- **A feature is added only when it gets in the way during real use**
  ("tripped over it"), not because it was requested or suggested.
- **Bug fixes are not features** — bugs get fixed immediately.

Everything else goes to the backlog and stays there.

## Third-party software

AppNetCage stands on the following open-source software. Full notices —
components, licenses and how each is used — are in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md):

- **Python** and its standard library (PSF License)
- **pywin32** — optional; `.lnk` shortcut resolution via `WScript.Shell` (PSF License)
- **PyInstaller** — build-time tool and exe bootloader (GPL v2 with linking exception)

The web UI is self-contained: no CDN, no external fonts, no analytics, no
third-party JavaScript.

## Changelog

**v1.2.0 (Latest)**

- Auto Update (same design as html-FileNest): the web UI detects new releases
  (first check 30 s after start, then every 4 h; the page re-polls every 60 s)
  and shows a banner + dialog with the release notes. "Download & Install"
  streams the exe and verifies it (size + PE + FileVersion + SHA-256 strict
  when published), swaps the exe in place and restarts — a separate applier
  process keeps a backup anchor and rolls back automatically if the new
  version fails its health check. Failures never touch the firewall rules;
  offline is silently skipped. The version chip in the header is the manual
  check entry; "Skip This Version" keeps a per-version skip list.

**v1.1.0**

- Token-protected API: one-time URL fragment token exchanged for a session
  token; `/api/*` calls without `X-Token` are rejected with `401`
- Random OS-assigned loopback port (no more fixed-port conflicts)
- **Cleanup Rules** panel: review and delete `AppBlock_` rules (selected or all),
  with a running active-rules count on the button and an explicit shutdown
  warning
- Rule names now carry a sortable timestamp plus direction and executable:
  `AppBlock_<YYYYMMDDTHHMMSS>_<program>~<out|in>~<exe>`, so every rule is
  individually identifiable in the cleanup dialog (legacy `AppBlock_<program>`
  rules remain manageable)
- Persistent action log with `netsh` return codes at
  `%LOCALAPPDATA%\AppNetCage\appnetcage.log` (self-check only)
- Watchdog no longer kills in-flight requests (long blocks can no longer
  self-terminate the tool)
- Closing the browser tab now stops the tool like the **Close Tool** button
  (rules stay; reloading the page cancels the exit)
- The tool stays up while the page is open — a backgrounded browser tab no
  longer trips the watchdog exit
- Connection loss is announced by a persistent banner and reconnects
  automatically
- Cleanup reports per-rule detail in the activity log and refreshes the
  caged badges immediately
- Program icons are extracted at their real size (sharper at 256/48 px)

**v1.0.0**

Initial release.

## Author

**FatFatYoung** — [github.com/FatFatYoung](https://github.com/FatFatYoung)

Questions, bug reports and ideas are welcome in
[GitHub Issues](https://github.com/FatFatYoung/AppNetCage/issues).

## License

MIT — see [LICENSE](LICENSE).
