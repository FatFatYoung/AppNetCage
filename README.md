# AppNetCage

**Per-app network blocker for Windows, managed from a local web UI.**

AppNetCage cuts individual programs off from the network. Pick an executable,
click Block, and Windows Firewall rules are created for it — inbound and
outbound — so that program can no longer talk to anything, while everything
else on the machine keeps working. Click Unblock to release it.

The management interface is a web page served by the tool itself on
`http://127.0.0.1:18765`. It never leaves the loopback interface, needs no
internet connection, and ships in two languages: English and Simplified
Chinese.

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

- Served on `http://127.0.0.1:18765` — **loopback only**, never exposed to the network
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
- **Auditable rule naming**: every rule is named `AppBlock_<program>`, so you can
  always see what the tool did — `netsh advfirewall firewall show rule name=all`
- **Watchdog exit**: the process terminates itself 15 seconds after the last UI
  request instead of lingering forever in the background

## How it works

Blocking is implemented entirely with the built-in `netsh advfirewall` commands.

When you block a program named `Foo` whose executable is `C:\Foo\foo.exe`:

1. Windows Firewall is switched on for all profiles (if it was off).
2. Any stale rules named `AppBlock_Foo` are deleted first (clean slate).
3. For every executable found in the program's directory, two rules are added:

   ```
   netsh advfirewall firewall add rule name="AppBlock_Foo" dir=out action=block program="C:\Foo\foo.exe" enable=yes profile=any
   netsh advfirewall firewall add rule name="AppBlock_Foo" dir=in  action=block program="C:\Foo\foo.exe" enable=yes profile=any
   ```

4. The UI reports exactly how many rules were created and which executables were
   covered.

Unblocking deletes every rule named `AppBlock_Foo`. The "blocked" list in the UI
is built by listing the firewall rules and collecting the `AppBlock_` names, so
it always reflects the real firewall state — even if you edited rules by hand.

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
2. starts the local web server on port `18765`,
3. opens your default browser to `http://127.0.0.1:18765`.

### Build a standalone exe

```bat
pip install pyinstaller
build.bat
```

The result is `dist\AppNetCage.exe` — a single-file, windowed executable with an
UAC admin manifest and a version resource (1.0.0.0). `build.bat` is safe to run
repeatedly; it never deletes previous build output beyond what PyInstaller
itself replaces.

### First run

When the UAC prompt appears, accept it — without Administrator rights firewall
rules cannot be created. Then just use the page:

1. Open the **Desktop** or **All programs** tab.
2. Select one or more programs.
3. Click **Block**. Toasts show each rule as it is created.
4. Verify on the **Blocked** tab; click **Unblock** to release anything.

## HTTP API reference

All endpoints are served on `http://127.0.0.1:18765` and return JSON (`utf-8`).

| Method | Path | Payload | Response | Notes |
|---|---|---|---|---|
| GET | `/` | — | HTML | The web UI (also `/index.html`) |
| GET | `/api/programs` | — | `{"all": {...}, "desktop": {...}, "blocked": [...]}` | Program scan with icons; `blocked` is read live from the firewall |
| POST | `/api/block` | `{"names": ["Foo", ...]}` | `{"results", "events", "rules_ok", "rules_skip", "rules_fail"}` | Creates `AppBlock_` rules for each program |
| POST | `/api/unblock` | `{"names": ["Foo", ...]}` | `{"results", "events", "rules_ok", "rules_skip", "rules_fail"}` | Deletes the `AppBlock_` rules |
| POST | `/api/shutdown` | — | `{"ok": true}` | Stops the tool after replying |

`events` is a stream of typed toast messages (`info` / `warn` / `err` / `ok`)
with i18n keys, so the UI can render each event in the active language.

## Configuration

There is no config file. Two constants at the top of `src/appnetcage.py` control
the essentials:

| Constant | Default | Meaning |
|---|---|---|
| `RULE_PREFIX` | `AppBlock_` | Prefix of every firewall rule the tool creates |
| `PORT` | `18765` | Loopback port of the web UI |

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

**Port 18765 is already in use.** Another instance (or another program) holds
the port. Close it, or edit `PORT` in `src/appnetcage.py` and rebuild.

**The browser did not open.** Open `http://127.0.0.1:18765` manually in any
browser on the same machine.

**The program still reaches the internet after blocking.** Check that you
blocked the executable that is actually running (the tool covers every exe in
the program's directory; executables elsewhere — plugins, runtimes, copies in
other folders — are separate paths). Also make sure the program was not
restarted before the rules were created.

**How do I see or clean up the rules?**

```bat
netsh advfirewall firewall show rule name=all
netsh advfirewall firewall delete rule name="AppBlock_Foo"
```

Or simply use the **Blocked** tab and click **Unblock**.

**Where did the tool go?** By design it exits 15 seconds after the last page
interaction (watchdog), and the page offers an explicit shutdown as well. It is
not meant to run resident.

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

**v1.0.0 (Latest)**

Initial release.

## Author

**FatFatYoung** — [github.com/FatFatYoung](https://github.com/FatFatYoung)

Questions, bug reports and ideas are welcome in
[GitHub Issues](https://github.com/FatFatYoung/AppNetCage/issues).

## License

MIT — see [LICENSE](LICENSE).
