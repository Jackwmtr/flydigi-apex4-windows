# SPDX-License-Identifier: MIT
<#
.SYNOPSIS
    Install, check or remove the Flydigi Apex 4 relay on Windows.

.DESCRIPTION
    The Windows counterpart to the Linux project's install.sh, and it keeps that
    script's most useful habit: -Check diagnoses which link in the chain is
    broken rather than reporting "it does not work".

    What it needs, and why. There are two output backends and they need
    different things; only one of them has to work.

      Python 3.8+     the relay itself. No packages: ctypes only.

      ds5 backend -- a real DualSense Edge, and the better one:
      libVIIPER.dll   shipped in vendor\, user-mode, nothing to install. It is
                      GPL-3.0, which governs this distribution as a whole --
                      see NOTICE.md.
      usbip-win2      the kernel driver that attaches VIIPER's virtual device
                      to this machine. WHQL-signed by Microsoft, so it needs
                      no test signing. Its installer ships in vendor\ as well,
                      so -InstallUsbIp needs no network; it still has to run
                      elevated and the machine still has to reboot.

      ds4 backend -- a DualShock 4, the fallback with no extra kernel driver:
      ViGEmBus        the driver that creates the virtual DualShock 4.
      ViGEmClient.dll shipped in vendor\, user-mode, nothing to install.

      HidHide         OPTIONAL, both backends. Hides the physical pad so games
                      do not see it twice. Without it every game gets both.

.EXAMPLE
    .\install.ps1 -Check
    .\install.ps1 -FetchViiper
    .\install.ps1 -InstallUsbIp
    .\install.ps1 -Autostart
    .\install.ps1 -InstallHidHide
    .\install.ps1 -Hide
    .\install.ps1 -Unhide
    .\install.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Autostart,
    [switch]$InstallHidHide,
    [switch]$InstallUsbIp,
    [switch]$FetchViiper,
    [string]$UsbIpInstaller,
    # -Hide puts the pad's every interface on HidHide's list and allow-lists
    # the interpreter that runs the relay; -Unhide takes them off again. Both
    # re-launch themselves elevated, because HidHide's lists are machine-wide.
    [switch]$Hide,
    [switch]$Unhide,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$TaskName = 'Flydigi Apex 4 relay'
$VIGEM_RELEASES = 'https://github.com/nefarius/ViGEmBus/releases'
$HIDHIDE_API = 'https://api.github.com/repos/nefarius/HidHide/releases/latest'
$USBIP_API = 'https://api.github.com/repos/vadimgrn/usbip-win2/releases/latest'
$VIIPER_API = 'https://api.github.com/repos/Alia5/VIIPER/releases/latest'

# The Apex 4 on its 2.4 GHz dongle, and the HID device interface class.
$PAD_VID = '04B4'
$PAD_PID = '2412'
$HID_GUID = '{4d1e55b2-f16f-11cf-88cb-001111000030}'

# The vendored libVIIPER.dll, pinned. -Check compares what is in vendor\
# against this, so a copy swapped by hand or half-written by a failed fetch is
# noticed rather than loaded. See NOTICE.md.
$VIIPER_VERSION = 'v0.10.1'
$VIIPER_SHA256 = 'A45D2361140112A8DEBF8A23E0A5E79759E8B17EC5C4964BC8918597EF654BC6'

# The usbip-win2 installer ships in vendor\ too, so a clone installs with no
# network at all. The hash is checked before it is run: a 25 MB binary that
# asks for administrator rights is worth knowing the identity of, and a
# half-finished git-lfs or zip extraction would otherwise run as a truncated
# installer. -UsbIpInstaller overrides it; a download is the last resort.
$USBIP_VERSION = 'v.0.9.8.1'
$USBIP_VENDORED = 'USBip-0.9.8.1-x64.exe'
$USBIP_SHA256 = '38CAD6D4432B52D5BB9409D9AD03B72FDFFC4ADA4CD3A48FBECA1A2752A8518A'

function Write-Good { param($m) Write-Host "  OK    $m" -ForegroundColor Green }
function Write-Bad  { param($m) Write-Host "  FAIL  $m" -ForegroundColor Red }
function Write-Warn { param($m) Write-Host "  warn  $m" -ForegroundColor Yellow }

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal $id).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-PythonCommand {
    foreach ($candidate in @('py', 'python', 'python3')) {
        $found = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $found) { continue }
        $args = if ($candidate -eq 'py') { @('-3', '-V') } else { @('-V') }
        try {
            $version = & $found.Source @args 2>&1 | Select-Object -First 1
        } catch { continue }
        if ($version -match 'Python (\d+)\.(\d+)') {
            $major = [int]$Matches[1]; $minor = [int]$Matches[2]
            if ($major -gt 3 -or ($major -eq 3 -and $minor -ge 8)) {
                return [pscustomobject]@{
                    Exe     = $found.Source
                    Prefix  = if ($candidate -eq 'py') { @('-3') } else { @() }
                    Version = "$version"
                }
            }
        }
    }
    return $null
}

function Get-PythonInterpreter {
    <#
      The path HidHide has to allow, which is NOT necessarily the one used to
      start the relay. `py.exe` is a launcher: it starts a separate python.exe
      and that is the process which opens the pad. Allow-listing py.exe hides
      the pad from the relay as well, and then there is no controller at all
      -- so ask Python itself where it lives.
    #>
    $python = Get-PythonCommand
    if (-not $python) { return $null }
    $pyArgs = @($python.Prefix) + @('-c', 'import sys; print(sys.executable)')
    try {
        $real = & $python.Exe @pyArgs 2>$null | Select-Object -First 1
    } catch { return $python.Exe }
    if ($real -and (Test-Path $real)) { return $real }
    return $python.Exe
}

function Test-Driver {
    param($Name)
    $svc = Get-CimInstance Win32_SystemDriver -Filter "Name='$Name'" -ErrorAction SilentlyContinue
    if (-not $svc) { return $null }
    return $svc
}

function Test-HidHideEffective {
    <#
      Is the physical pad actually hidden from ordinary applications?

      Asking HidHide is no good: --cloak-state answers --cloak-on whether or
      not anything is being hidden. So this opens the pad's collections the
      way a game would. PowerShell is not on HidHide's allow-list, so a handle
      that opens means games can open it too.

      EVERY interface, not just the gamepad one. Hiding MI_00 alone was tried
      here and measured to be useless: Steam went on reading the pad through
      its VENDOR collection, which is the same one the relay reads. A check
      that only looks at MI_00 reports success while a game still sees two
      controllers -- which is the failure this whole script exists to catch.

      Returns 'hidden', 'open', or 'absent'.
    #>
    $pads = @(Get-PnpDevice -Class HIDClass, Mouse, Keyboard -Status OK -ErrorAction SilentlyContinue |
        Where-Object { $_.InstanceId -match "^HID\\VID_$PAD_VID&PID_$PAD_PID" })
    if (-not $pads) { return 'absent' }

    Add-Type -Namespace Apex4 -Name Hid -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, SetLastError = true)]
public static extern System.IntPtr CreateFileW(string name, uint access, uint share,
    System.IntPtr sec, uint disposition, uint flags, System.IntPtr template);
[System.Runtime.InteropServices.DllImport("kernel32.dll")]
public static extern bool CloseHandle(System.IntPtr handle);
'@ -ErrorAction SilentlyContinue

    # MEASURED: HidHide cannot hide a node whose setup class is Mouse or
    # Keyboard. It registers as an UpperFilter on HIDClass, so its filter is
    # simply not in those stacks -- the pad's MI_01 was added to the hide list
    # here and went on opening for everyone. Those nodes are counted apart, or
    # this check would fail for ever and be learned to be ignored.
    $script:HidHideOpen = @()
    $script:HidHideBeyond = @()
    foreach ($pad in $pads) {
        # Instance path -> interface path: lower case, backslashes to hashes,
        # and the HID interface class on the end.
        # HID\VID_04B4&PID_2412&MI_00\8&abc&0&0 becomes
        # \\?\hid#vid_04b4&pid_2412&mi_00#8&abc&0&0#{4d1e55b2-...}.
        $link = '\\?\' + ($pad.InstanceId.ToLower() -replace '\\', '#') + "#$HID_GUID"
        # Read-only, shared: enough to prove access, and it cannot disturb a
        # game or the relay that may have the device open at the same time.
        $handle = [Apex4.Hid]::CreateFileW($link, 0, 3, [IntPtr]::Zero, 3, 0, [IntPtr]::Zero)
        if ($handle -ne [IntPtr]::new(-1)) {
            [void][Apex4.Hid]::CloseHandle($handle)
            if ($pad.Class -eq 'HIDClass') { $script:HidHideOpen += $pad.InstanceId }
            else { $script:HidHideBeyond += "$($pad.InstanceId)  [class $($pad.Class)]" }
        }
    }
    if ($script:HidHideOpen.Count) { return 'open' }
    return 'hidden'
}

function Invoke-Diagnose {
    Write-Host "`nFlydigi Apex 4 relay -- checking the chain`n"
    $problems = 0

    Write-Host "Python"
    $python = Get-PythonCommand
    if ($python) { Write-Good "$($python.Version) at $($python.Exe)" }
    else {
        Write-Bad "no Python 3.8 or newer on PATH"
        Write-Host "        Get it from https://www.python.org/downloads/ and"
        Write-Host "        tick 'Add python.exe to PATH' in the installer."
        $problems++
    }

    # Each backend is reported on its own. Only one has to work, so a missing
    # piece on one side is a warning, and only losing BOTH is a failure.
    Write-Host "`nds5 backend -- DualSense Edge via VIIPER"
    $ds5 = $true
    $libviiper = Join-Path $Root 'vendor\libVIIPER.dll'
    if (Test-Path $libviiper) {
        $hash = (Get-FileHash $libviiper -Algorithm SHA256).Hash
        if ($hash -eq $VIIPER_SHA256) {
            Write-Good "libVIIPER.dll present in vendor\ ($VIIPER_VERSION, hash matches)"
        } else {
            Write-Warn "libVIIPER.dll in vendor\ is NOT the pinned $VIIPER_VERSION build"
            Write-Host "        expected $VIIPER_SHA256"
            Write-Host "        found    $hash"
            Write-Host "        Fine if you updated it on purpose; otherwise:"
            Write-Host "        .\install.ps1 -FetchViiper"
        }
    } else {
        Write-Warn "libVIIPER.dll missing from vendor\"
        Write-Host "        It ships with this repository, so something removed it."
        Write-Host "        Restore it:  .\install.ps1 -FetchViiper"
        $ds5 = $false
    }

    $ude = Test-Driver 'usbip2_ude'
    if ($ude -and $ude.State -eq 'Running') {
        Write-Good "usbip-win2 driver running ($($ude.Name))"
        $sys = $ude.PathName
        if ($sys -and (Test-Path $sys)) {
            $sig = Get-AuthenticodeSignature $sys
            Write-Host "        signed by: $($sig.SignerCertificate.Subject -replace '^CN=([^,]+).*','$1') [$($sig.Status)]"
        }
    } elseif ($ude) {
        Write-Warn "usbip-win2 installed but $($ude.State) -- a reboot is usually what it wants"
        $ds5 = $false
    } else {
        Write-Warn "usbip-win2 not installed"
        $vendored = Join-Path $Root "vendor\$USBIP_VENDORED"
        if (Test-Path $vendored) {
            Write-Host "        The installer is already in vendor\, so this needs no network."
        }
        Write-Host "        Install it:  .\install.ps1 -InstallUsbIp   (then reboot)"
        $ds5 = $false
    }

    Write-Host "`nds4 backend -- DualShock 4 via ViGEmBus"
    $ds4 = $true
    $dll = Join-Path $Root 'vendor\ViGEmClient.dll'
    if (Test-Path $dll) { Write-Good "ViGEmClient.dll present in vendor\" }
    else { Write-Warn "missing: $dll"; $ds4 = $false }

    $vigem = Test-Driver 'ViGEmBus'
    if ($vigem -and $vigem.State -eq 'Running') { Write-Good "ViGEmBus running" }
    elseif ($vigem) { Write-Warn "ViGEmBus installed but $($vigem.State)"; $ds4 = $false }
    else {
        Write-Warn "ViGEmBus not installed"
        Write-Host "        Install it from $VIGEM_RELEASES"
        $ds4 = $false
    }

    if (-not $ds5 -and -not $ds4) {
        Write-Bad "neither backend is usable -- there is nowhere to create a virtual pad"
        $problems++
    } elseif (-not $ds5) {
        Write-Host "  note  only the ds4 backend is available. Set `"backend`": `"ds4`"" -ForegroundColor Yellow
        Write-Host "        in the config, or pass --backend ds4."
    }

    Write-Host "`nHidHide (optional)"
    $hidhide = Test-Driver 'HidHide'
    if ($hidhide) {
        Write-Good "installed; the physical pad can be hidden"
        # Do not ask HidHide whether it is working -- it will say yes while
        # doing nothing. Measured here instead, by trying to open the pad's
        # gamepad collection from THIS process, which is not allow-listed:
        # that is exactly what a game does. Seen on this machine: cloak-on,
        # inv-off, the filter in HIDClass UpperFilters, the device in
        # --dev-list, and the pad still wide open, because the list held a
        # symbolic link where the driver matches a device instance path.
        $verdict = Test-HidHideEffective
        switch ($verdict) {
            'hidden'  { Write-Good "verified: every interface of the pad is closed to other apps" }
            'open'    {
                Write-Warn "the physical pad is STILL OPENABLE by other apps:"
                foreach ($id in $script:HidHideOpen) { Write-Host "          $id" }
                Write-Host "        Games will see both pads and bind to whichever comes"
                Write-Host "        first. A vendor collection (MI_02/MI_03) counts: Steam"
                Write-Host "        reads the pad through one, measured here."
                Write-Host "        Fix it with:  .\install.ps1 -Hide"
                Write-Host "        If it was only just configured, the filter is not in"
                Write-Host "        the stack until the machine restarts."
                $problems++
            }
            'absent'  { Write-Host "  note  no physical pad present to test hiding against" }
        }
        if ($script:HidHideBeyond.Count) {
            Write-Host "  note  HidHide cannot cover these, whatever its list says:"
            foreach ($id in $script:HidHideBeyond) { Write-Host "          $id" }
            Write-Host "        Its filter sits on HIDClass and is not in a Mouse or"
            Write-Host "        Keyboard stack -- measured, not assumed. They carry no"
            Write-Host "        gamepad buttons, so this is only worth acting on if the"
            Write-Host "        pad starts moving the cursor by itself. Then disable the"
            Write-Host "        node outright:  pnputil /disable-device `"<instance id>`""
        }
    }
    else { Write-Warn "not installed -- games will see BOTH controllers" }

    Write-Host "`nAnything hiding the pad from us"
    $rewasd = Get-CimInstance Win32_SystemDriver -ErrorAction SilentlyContinue |
        Where-Object { $_.State -eq 'Running' -and $_.PathName -match 'xjn\w+\.sys' }
    if ($rewasd) {
        Write-Warn "a reWASD-style filter driver is loaded ($($rewasd.Name))."
        Write-Host "        If a reWASD profile is APPLIED to the Apex 4 it hides"
        Write-Host "        the pad's own interfaces -- including the vendor one"
        Write-Host "        the gyroscope lives in. Un-apply the profile."
    } else { Write-Good "no reWASD-style filter is active" }

    Write-Host "`nThe pad itself, end to end"
    if ($python) {
        # Splatting needs a bare @variable: @($python.Prefix) would pass the
        # whole array as ONE argument and the script would never see --check.
        $pyArgs = @($python.Prefix) + @((Join-Path $Root 'apex4-ds4.py'), '--check')
        # Out-Host, not a bare call: anything a command writes to stdout inside
        # a function becomes part of that function's RETURN VALUE instead of
        # reaching the console, and the diagnosis would vanish silently.
        & $python.Exe @pyArgs | Out-Host
        if ($LASTEXITCODE -ne 0) { $problems++ }
    } else { Write-Bad "skipped: no Python" }

    Write-Host ""
    if ($problems) { Write-Host "$problems problem(s) above." -ForegroundColor Red }
    else { Write-Host "Ready. Run: py -3 apex4-ds4.py" -ForegroundColor Green }
    return $problems
}

function Get-Viiper {
    # libVIIPER.dll SHIPS in vendor\, so this is a refresh, not a requirement:
    # it exists to move to a newer VIIPER, or to restore a copy that went
    # missing. Nothing here needs elevation -- it is a user-mode library that
    # only gets copied into vendor\. See NOTICE.md for why vendoring a GPL-3.0
    # binary is fine and what it means for the licence of the whole.
    $dest = Join-Path $Root 'vendor'
    New-Item -ItemType Directory -Force $dest | Out-Null

    Write-Host "Fetching the latest libVIIPER release..."
    $headers = @{ 'User-Agent' = 'flydigi-apex4-windows-installer' }
    $release = Invoke-RestMethod $VIIPER_API -Headers $headers
    $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
    $asset = $release.assets |
        Where-Object { $_.name -like "*libVIIPER-windows-$arch.zip" } |
        Select-Object -First 1
    if (-not $asset) {
        throw "no windows-$arch libVIIPER archive in release $($release.tag_name)"
    }

    $zip = Join-Path $env:TEMP $asset.name
    Write-Host "  $($release.tag_name)  $($asset.name)"
    $previous = $ProgressPreference; $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
    } finally { $ProgressPreference = $previous }

    # Expand into its own empty folder, then take only the files wanted: an
    # archive from the internet does not get to choose where it writes.
    $staging = Join-Path $env:TEMP ("libviiper-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force $staging | Out-Null
    try {
        Expand-Archive -Path $zip -DestinationPath $staging -Force
        $dll = Get-ChildItem -Recurse $staging -Filter 'libVIIPER.dll' |
            Select-Object -First 1
        if (-not $dll) { throw "libVIIPER.dll is not in $($asset.name)" }
        Copy-Item $dll.FullName (Join-Path $dest 'libVIIPER.dll') -Force
        $lic = Get-ChildItem -Recurse $staging -Filter 'licenses.txt' |
            Select-Object -First 1
        if ($lic) {
            Copy-Item $lic.FullName (Join-Path $dest 'libVIIPER-licenses.txt') -Force
        }
    } finally {
        Remove-Item -Recurse -Force $staging -ErrorAction SilentlyContinue
        Remove-Item -Force $zip -ErrorAction SilentlyContinue
    }

    $hash = (Get-FileHash (Join-Path $dest 'libVIIPER.dll') -Algorithm SHA256).Hash
    Write-Good "vendor\libVIIPER.dll is in place ($($release.tag_name))"
    Write-Host "        sha256: $hash"
    if ($release.tag_name -ne $VIIPER_VERSION) {
        Write-Warn "that is newer than the pinned $VIIPER_VERSION. If it works,"
        Write-Host "        update `$VIIPER_VERSION and `$VIIPER_SHA256 in this"
        Write-Host "        script and the hash in NOTICE.md."
    }
    Write-Host "        VIIPER is GPL-3.0; see vendor\VIIPER-LICENSE.txt and NOTICE.md"
}

function Install-UsbIp {
    if (-not (Test-Admin)) {
        throw "installing a driver needs an elevated PowerShell. Right-click " +
              "PowerShell, 'Run as administrator', then run this again."
    }
    $existing = Test-Driver 'usbip2_ude'
    if ($existing) {
        Write-Host "usbip-win2 is already installed (state: $($existing.State))."
        return
    }

    Write-Host @"
About to install usbip-win2, a KERNEL driver, from
  https://github.com/vadimgrn/usbip-win2

What to expect:
  * all USB 3.0 hubs restart during the install, so USB devices drop for a
    second or two -- a wired keyboard and mouse come back on their own;
  * a reboot is required afterwards;
  * the driver is WHQL-signed by Microsoft, so test signing stays OFF and
    Secure Boot is not touched.

A restore point is created first.
"@
    try {
        Enable-ComputerRestore -Drive "$env:SystemDrive\" -ErrorAction Stop
        Checkpoint-Computer -Description 'Before usbip-win2' `
            -RestorePointType 'APPLICATION_INSTALL' -ErrorAction Stop
        Write-Good "restore point created"
    } catch {
        Write-Warn "could not create a restore point: $($_.Exception.Message)"
    }

    $vendored = Join-Path $Root "vendor\$USBIP_VENDORED"
    if ($UsbIpInstaller) {
        # An installer kept elsewhere: no network, no GitHub, no surprise
        # about which version turns up. Still signature-checked below.
        $target = (Resolve-Path $UsbIpInstaller).Path
        Write-Host "`nUsing the installer you named: $target"
    } elseif (Test-Path $vendored) {
        $target = $vendored
        $hash = (Get-FileHash $target -Algorithm SHA256).Hash
        Write-Host "`nUsing the copy in vendor\: $USBIP_VENDORED"
        if ($hash -ne $USBIP_SHA256) {
            throw "vendor\$USBIP_VENDORED does not match the pinned hash. " +
                  "Expected $USBIP_SHA256, found $hash. Refusing to run it; " +
                  "restore the file, or pass -UsbIpInstaller <path> for one " +
                  "you trust."
        }
        Write-Good "sha256 matches the pinned $USBIP_VERSION"
    } else {
        Write-Warn "vendor\$USBIP_VENDORED is missing; falling back to a download"
        Write-Host "`nFetching usbip-win2 $USBIP_VERSION..."
        $headers = @{ 'User-Agent' = 'flydigi-apex4-windows-installer' }
        try {
            $release = Invoke-RestMethod $USBIP_API -Headers $headers
        } catch {
            throw "could not reach GitHub ($($_.Exception.Message)). " +
                  "Download USBip $USBIP_VERSION by hand and pass it with " +
                  "-UsbIpInstaller <path>."
        }
        if ($release.tag_name -ne $USBIP_VERSION) {
            Write-Warn "upstream is now $($release.tag_name); this project was tested against $USBIP_VERSION"
        }
        $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'x64' }
        $asset = $release.assets |
            Where-Object { $_.name -like "*-$arch.exe" } | Select-Object -First 1
        if (-not $asset) {
            throw "no $arch installer in usbip-win2 release $($release.tag_name)"
        }

        $target = Join-Path $env:TEMP $asset.name
        Write-Host "  $($asset.name) ($([math]::Round($asset.size / 1MB, 1)) MB)"
        $previous = $ProgressPreference; $ProgressPreference = 'SilentlyContinue'
        try {
            Invoke-WebRequest $asset.browser_download_url -OutFile $target -UseBasicParsing
        } finally { $ProgressPreference = $previous }
    }

    # Same rule as for HidHide: an unsigned kernel-driver installer does not
    # get run, whatever it claims to be.
    $signature = Get-AuthenticodeSignature $target
    Write-Host "  signature: $($signature.Status) -- $($signature.SignerCertificate.Subject)"
    if ($signature.Status -ne 'Valid') {
        throw "the downloaded installer is not validly signed; refusing to run it"
    }

    Write-Host "`nRunning the installer..."
    Start-Process $target -Wait

    $now = Test-Driver 'usbip2_ude'
    if ($now) { Write-Good "installed (state: $($now.State))" }
    else { Write-Warn "the driver is not visible yet; it usually appears after the reboot" }
    Write-Host "`nREBOOT, then run:  .\install.ps1 -Check" -ForegroundColor Yellow
}

function Install-HidHide {
    if (-not (Test-Admin)) {
        throw "installing a driver needs an elevated PowerShell. Right-click " +
              "PowerShell, 'Run as administrator', then run this again."
    }
    if (Test-Driver 'HidHide') {
        Write-Host "HidHide is already installed."
        return
    }
    Write-Host "Fetching the latest HidHide release from GitHub..."
    $headers = @{ 'User-Agent' = 'flydigi-apex4-windows-installer' }
    $release = Invoke-RestMethod $HIDHIDE_API -Headers $headers
    $asset = $release.assets | Where-Object { $_.name -like '*.exe' } | Select-Object -First 1
    if (-not $asset) { throw "no .exe asset in HidHide release $($release.tag_name)" }

    $target = Join-Path $env:TEMP $asset.name
    Write-Host "  $($asset.name) ($([math]::Round($asset.size / 1MB, 1)) MB)"
    Invoke-WebRequest $asset.browser_download_url -OutFile $target -UseBasicParsing

    $signature = Get-AuthenticodeSignature $target
    Write-Host "  signature: $($signature.Status) -- $($signature.SignerCertificate.Subject)"
    if ($signature.Status -ne 'Valid') {
        throw "the downloaded installer is not validly signed; refusing to run it"
    }

    Write-Host "`nRunning the HidHide installer. It will ask for a reboot: say yes."
    Start-Process $target -Wait

    Write-Host @"

After the reboot, open 'HidHide Configuration Client' and:
  1. Applications tab: add THIS executable --
       $(Get-PythonInterpreter)
     so the relay can still see the pad once it is hidden.

     Not py.exe. The launcher only starts the real interpreter, and it is
     that process which opens the pad; allow-listing the launcher hides the
     pad from the relay too.

  2. Devices tab: tick the physical pad. On the 2.4 GHz dongle it calls
     itself 'Flydigi VADER3'; over a cable the same pad says 'Flydigi
     APEX 4'. Hide every entry for it, including the ones with no name.
     Do NOT hide 'Wireless Controller' / DualSense -- that is the virtual
     pad games are supposed to see.
  3. Tick 'Enable device hiding'.

Get step 1 wrong and the relay loses the pad too -- then there is no
controller at all. Add the application BEFORE enabling hiding.
"@
}

function Invoke-Hiding {
    <#
      Hide (or unhide) every interface of the pad, through the relay's own
      code so there is one implementation of the rule rather than two that
      drift. Re-launches itself elevated: HidHide's lists are machine-wide
      and writing them needs administrator rights, though reading them does
      not, which is why the relay can check without any of this.
    #>
    param([ValidateSet('hide', 'unhide')][string]$Action)

    $python = Get-PythonCommand
    if (-not $python) { throw "no Python found" }

    $pyArgs = @($python.Prefix) + @('-m', 'apex4ds4.hidhide', $Action)
    if (-not (Test-Admin)) {
        Write-Host "Asking for administrator rights (HidHide's list is machine-wide)..."
        # -NoExit would leave a window open on success too; instead the child
        # pauses only if something went wrong, so a failure stays readable.
        $command = "cd `"$Root`"; & `"$($python.Exe)`" $($pyArgs -join ' '); " +
                   "if (`$LASTEXITCODE -ne 0) { Read-Host 'press Enter' }"
        $proc = Start-Process powershell -Verb RunAs -Wait -PassThru `
            -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $command
        if ($proc.ExitCode -ne 0) { throw "the elevated step failed ($($proc.ExitCode))" }
        # Read the list back in a second process, so the report is not the
        # same run claiming its own writes worked.
        Write-Host "`nDone. Reading the list back:"
        $checkArgs = @($python.Prefix) + @('-m', 'apex4ds4.hidhide', 'check')
        & $python.Exe @checkArgs
        # The relay's interpreter is allow-listed, so it still SEES the pad --
        # that is the point, and it is not evidence either way about games.
        # The verdict a game would get is what -Check measures.
        Write-Host "`nFor the verdict a game would get:  .\install.ps1 -Check"
        return
    }
    & $python.Exe @pyArgs
}

function Enable-Autostart {
    $python = Get-PythonCommand
    if (-not $python) { throw "no Python found; cannot create the task" }
    $script = Join-Path $Root 'apex4-ds4.py'
    $argument = (@($python.Prefix) + @("`"$script`"")) -join ' '

    # A scheduled task rather than a Startup shortcut: it can start hidden, and
    # it restarts the relay if it ever exits.
    $action = New-ScheduledTaskAction -Execute $python.Exe -Argument $argument `
        -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)

    # Elevated when it can be, and for one reason: HidHide's lists are
    # machine-wide, so only an elevated relay can put the hiding right by
    # itself at startup. Unelevated it still runs and still checks -- it
    # just prints what to run instead of doing it. A task registered with
    # the highest run level does not prompt for UAC at logon.
    $elevated = Test-Admin
    $register = @{
        TaskName    = $TaskName
        Action      = $action
        Trigger     = $trigger
        Settings    = $settings
        Description = 'Relays a Flydigi Apex 4 to a virtual DualSense'
        Force       = $true
    }
    if ($elevated) { $register['RunLevel'] = 'Highest' }
    Register-ScheduledTask @register | Out-Null

    Write-Host "Registered the scheduled task '$TaskName' (runs at logon)."
    if ($elevated) {
        Write-Host "It runs elevated, so it hides the physical pad by itself."
    } else {
        Write-Warn "registered unelevated: the relay will CHECK the hiding but"
        Write-Host "        cannot fix it. Re-run this from an admin PowerShell to"
        Write-Host "        get a task that puts it right on its own, or keep the"
        Write-Host "        hiding set up once with:  .\install.ps1 -Hide"
    }
    Write-Host "Start it now with:  Start-ScheduledTask -TaskName '$TaskName'"
}

function Invoke-Uninstall {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed the scheduled task."
    } else { Write-Host "No scheduled task to remove." }

    $config = Join-Path $env:APPDATA 'flydigi-apex4'
    if (Test-Path $config) {
        Write-Host "Settings are left at $config (delete it by hand if you want)."
        Write-Host "  They hold your measured button map, which took pressing 21 buttons."
    }
    Write-Host @"

Not touched, because other software uses them:
  ViGEmBus, HidHide and usbip-win2 drivers -- remove via Settings > Apps if you
  want them gone. usbip-win2 in particular is a general-purpose USB/IP driver
  that other tools (DS4Windows 5 among them) also use.
  This folder itself.
"@
}

if ($Uninstall) { Invoke-Uninstall; return }
if ($FetchViiper) { Get-Viiper; return }
if ($InstallUsbIp) { Install-UsbIp; return }
if ($InstallHidHide) { Install-HidHide; return }
if ($Hide) { Invoke-Hiding -Action hide; return }
if ($Unhide) { Invoke-Hiding -Action unhide; return }
if ($Autostart) { Enable-Autostart; return }
exit (Invoke-Diagnose)
