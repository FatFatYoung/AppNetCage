# Third-Party Notices

AppNetCage incorporates or is built with the following open-source software.
Full license texts are available at the linked sources.

## Python

- Component: CPython interpreter and standard library
- License: Python Software Foundation License (PSF)
- Source: https://www.python.org/
- Notes: redistributed inside `AppNetCage.exe` when built with PyInstaller.

## pywin32

- Component: `win32com.client` (WScript.Shell COM automation), used to resolve
  Windows `.lnk` shortcuts to their real targets
- License: Python Software Foundation License (PSF)
- Source: https://github.com/mhammond/pywin32
- Notes: **optional** — imported defensively inside `resolve_shortcut()`. Without
  it the application still runs; only desktop-shortcut resolution degrades.
  Redistributed inside `AppNetCage.exe` when present at build time.

## PyInstaller

- Component: build tool and runtime bootloader of the standalone executable
- License: GNU General Public License v2, with a special exception that permits
  distributing the bootloader in compiled applications
- Source: https://pyinstaller.org/
- Notes: used at build time only; the bootloader is embedded in `AppNetCage.exe`.
