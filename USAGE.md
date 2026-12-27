# Using it

The short version. [README.md](README.md) explains *why* each of these is the
way it is, and what was measured to find out; this file is just the how.

## Once, per machine

```powershell
.\install.ps1 -Check            # what is missing; changes nothing
.\install.ps1 -InstallUsbIp     # elevated, then REBOOT
.\install.ps1 -InstallHidHide   # elevated, then REBOOT
py -3 tools\map-buttons.py      # press each button once; writes the config
.\install.ps1 -Hide             # hide the physical pad (asks for elevation)
```

`map-buttons.py` is not optional. The pad's vendor report has no descriptor,
so an input nobody measured simply does not work — there is nothing to fall
back on.

Then either run it by hand:

```powershell
py -3 apex4-ds4.py
```

or have Windows do it, from an **administrator** PowerShell:

```powershell
.\install.ps1 -Autostart
Start-ScheduledTask -TaskName 'Flydigi Apex 4 relay'
```

Registered from an elevated shell, the task runs elevated — which is what lets
the relay repair the pad hiding by itself at every start. Registered without
elevation it still works, it just reports what needs fixing instead of fixing
it.

## What you get

A virtual **DualSense Edge**: gyroscope, accelerometer, analogue triggers with
real adaptive-trigger effects, four paddles, rumble, touchpad clicks. The
physical pad is hidden, so games see one controller, not two.

**Leave Steam Input off.** It re-presents the pad to the game as something of
its own, and the game then stops sending DualSense trigger effects — you get
the gyro or you get the triggers. This relay does the gyro itself so you do
not have to make that trade.

## Day to day

Everything below is live, with the game running. Hold **all four back
paddles**, then press:

| Chord | Effect |
|---|---|
| + **X** | gyro aiming off |
| + **A** | mouse mode |
| + **B** | stick mode |
| + **D-pad up / down** | the live mode, more / less sensitive |
| + **D-pad right / left** | `stick` only: more / less deadzone compensation |

The pad buzzes once when something changes; silence at the end of a range
means it will not go further. While the chord is held, none of those buttons
reach the game.

Aiming only acts while **L2** is held (`gyro_aim_button`).

Which knob is the one you want:

| It feels like | Turn this |
|---|---|
| slow everywhere | sensitivity — chord + up |
| dead around the centre, then it starts suddenly | deadzone compensation — chord + right |
| still slow with the stick pinned | the **game's** look sensitivity; or use mouse mode |
| aim goes the wrong way | `gyro_aim_map` in the config; `tools\aim-test.py` says which axis |

`stick` works in any game and keeps gamepad button prompts. `mouse` is 1:1
with your hands and has no speed ceiling, but the game sees a mouse and a pad
at once.

## Keeping what you tuned

The chord's changes last until the relay stops. Every change is printed, so
the values are there to copy:

```
gyro tuning -> stick: full deflection at 38 deg/s
gyro tuning -> stick: deadzone lift 19%
```

Put them in `%APPDATA%\flydigi-apex4\config.json`:

```json
{
  "gyro_aim": "stick",
  "gyro_aim_button": "l2",
  "gyro_aim_stick_deg_s": 38.0,
  "gyro_aim_stick_deadzone": 0.19,
  "gyro_aim_mouse_sens": 24.0
}
```

Every setting is listed in the README. `py -3 apex4-ds4.py --write-config`
writes a commented default to start from.

## When something is wrong

Run this first — it checks the whole chain and names the broken link:

```powershell
.\install.ps1 -Check
```

Everything the relay prints also goes to a file, which is the only record
there is when it runs as a scheduled task:

```
%APPDATA%\flydigi-apex4\relay.log      this run
%APPDATA%\flydigi-apex4\relay.log.1    the one before
```

Set `verbose` to `true` in the config to have it log every rumble level and
every trigger effect a game asks for, translated:

```
TriggerEffect(right, type=0x21, params=ff 03 ...) -> mode 1 params [1, 64, 0, 0, 0]
```

That is noisy — turn it back off when you are done reading.

| Symptom | Cause |
|---|---|
| triggers do not click at all | the game bound to the **physical** pad, not ours. `-Hide`, then relaunch the game |
| the game sees two controllers | same thing. A vendor collection left visible is enough — `-Hide` covers all of them |
| no controller at all | the pad is hidden from the relay too: the **interpreter** must be allow-listed, and it is `python.exe`, never `py.exe` |
| the gyro does nothing | something else is hiding the vendor interface. reWASD does this whenever a profile is applied |
| `could not start the VIIPER server on 127.0.0.1:3241` | another copy of the relay, or DS4Windows 5, already has the port |
| it worked until you moved the dongle | the hide rule names one USB port's instance. `-Hide` again |
| the task is `Ready`, not `Running`, after logon | it gave up on an older build. The relay now waits for the pad instead of exiting; `Start-ScheduledTask` to get going again |

Stop it with Ctrl+C, or `Stop-ScheduledTask -TaskName 'Flydigi Apex 4 relay'`.

## Giving it back

```powershell
.\install.ps1 -Unhide       # the pad is a normal controller again
.\install.ps1 -Uninstall    # removes the task; leaves drivers and settings
```
