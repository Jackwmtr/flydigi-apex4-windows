# Licensing of this distribution

Everything in this repository is self-contained on purpose: clone it and it
works, without depending on anybody else's download still being up. That
decision has a licensing consequence, and this file is the consequence written
down rather than left implicit.

## The short version

| What | Licence | Where |
|---|---|---|
| This project's own source | MIT | `LICENSE` |
| `vendor/libVIIPER.dll` | **GPL-3.0-or-later** | `vendor/VIIPER-LICENSE.txt` |
| `vendor/USBip-0.9.8.1-x64.exe` | BSD-2-Clause | `vendor/usbip-win2-LICENSE.txt` |
| `vendor/ViGEmClient.dll` | MIT | ViGEmClient upstream |
| `apex4ds4/_ds5/trigger_map.py` | MIT | header of that file |

Because a GPL-3.0 library is distributed here alongside the rest, **the work as
distributed is governed by the GNU General Public License, version 3 or later.**
MIT is GPL-compatible, so there is no conflict — the MIT-licensed parts simply
carry their permissions into the combined whole.

The project's **own source files remain MIT** and may be taken and reused under
MIT on their own, away from `libVIIPER.dll`. Only the bundle needs the GPL.

## Corresponding source

`vendor/libVIIPER.dll` is an unmodified release binary of VIIPER:

- Project: <https://github.com/Alia5/VIIPER>
- Version: **v0.10.1**
- File: `viiper-libVIIPER-windows-amd64.zip`
- SHA-256 of the DLL: `A45D2361140112A8DEBF8A23E0A5E79759E8B17EC5C4964BC8918597EF654BC6`
- Copyright (C) 2025-2026 Peter Repukat
- Complete corresponding source for this version is published by its author at
  the URL above, under the matching tag.

Refresh it with `.\install.ps1 -FetchViiper`, which pulls the current release
and reports its hash. `.\install.ps1 -Check` verifies the hash of the copy in
`vendor\` against the one recorded above and says so if they differ.

## usbip-win2

`vendor/USBip-0.9.8.1-x64.exe` is an unmodified release installer of
[usbip-win2](https://github.com/vadimgrn/usbip-win2) by Vadym Hrynchyshyn,
**BSD-2-Clause** (`vendor/usbip-win2-LICENSE.txt`, retained as that licence
requires), redistributed here so that a clone installs with no network at all.

- Version: **v.0.9.8.1**
- SHA-256: `38CAD6D4432B52D5BB9409D9AD03B72FDFFC4ADA4CD3A48FBECA1A2752A8518A`
- Authenticode: valid, Cloudyne Systems (Scheibling Consulting AB) via the
  Open Source Codesigning Initiative. The kernel driver it installs is signed
  separately by `CN=Microsoft Windows Hardware Compatibility Publisher`.
- Corresponding source: the repository above, tag `v.0.9.8.1`.

`install.ps1 -InstallUsbIp` verifies that hash before running it and refuses
if it differs — a 25 MB binary that asks for administrator rights is worth
knowing the identity of.

**Keeping a kernel driver in a repository has a cost**, and it is worth stating
rather than discovering: a vendored copy goes on being installed long after
upstream has fixed something. If the pinned version is ever superseded for a
security reason, replace the file and update the hash here and in
`install.ps1`. `-InstallUsbIp` warns when the upstream release is newer than
the pinned one, and `-UsbIpInstaller <path>` runs a different copy without
touching the repository.

## ViGEmClient.dll

MIT, from the `vgamepad` PyPI package, SHA-256
`2BF0CB1D809039573C922737D298A1653D4DBC61408060FF45A9BCFDE82E97D2`. It is
**not Authenticode-signed**. It is user-mode, not a driver. It is only used by
the `ds4` backend.
