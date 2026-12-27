# flydigi-apex4-windows

Gyroscope, analogue triggers and paddles from a **Flydigi Apex 4** on Windows,
by presenting it to games as a **DualSense Edge** — or as a DualShock 4 where
that is not wanted.

A port of [flydigi-apex4-linux](https://github.com/Jackwmtr/flydigi-apex4-linux).
The measurements are that project's; what is new here is the Windows path and
the findings that only appear on this side.

**[USAGE.md](USAGE.md) is the short version** — install, the live hotkeys,
what to turn when aiming feels wrong, and what each failure means. This file
is the long one: what was measured, and why each decision went the way it did.

## Status

Works, verified on hardware: an Apex 4 on its 2.4 GHz dongle, Windows 11.

- gyroscope and accelerometer, all axes, 1000 Hz off the pad
- sticks, analogue triggers, D-pad, face buttons, shoulders, stick clicks
- **the four back paddles as the Edge's own L4 / R4 / LFN / RFN buttons**, so
  they are extra inputs rather than duplicates of existing ones
- Home as the PS button
- rumble from the game, passed through to both motors
- **adaptive triggers**: the game's DualSense effects translated onto the Apex
  4's own force-trigger command, so the triggers physically resist
- **gyro aiming built in**, to stick or to mouse, so Steam Input can stay off
  and the adaptive triggers survive
- survives the pad sleeping and coming back

## Two backends

| | `ds5` (default) | `ds4` |
|---|---|---|
| Presents | DualSense Edge `054C:0DF2` | DualShock 4 `054C:05C4` |
| Through | [VIIPER](https://github.com/Alia5/VIIPER) + [usbip-win2](https://github.com/vadimgrn/usbip-win2) | [ViGEmBus](https://github.com/nefarius/ViGEmBus) |
| Paddles | four real extra buttons | duplicates of existing buttons |
| Adaptive triggers | yes, driven onto the pad | no field in the protocol |
| Sensor scales | fixed by the protocol | have to be tuned by hand |
| Extra kernel driver | yes, usbip-win2 | no, beyond ViGEmBus |

`ds5` is better in every way except that it needs one more kernel driver.
`ds4` stays as the fallback for a machine where that is unwelcome; switch with
`--backend ds4` or `"backend": "ds4"` in the config.

### What was measured on the `ds5` path

Not taken from the documentation — checked here, on this machine:

- Windows enumerates the device as `HID\VID_054C&PID_0CE6` (`0DF2` for the
  Edge) and **Steam identifies it as a DualSense.**
- **The IMU reaches the host's HID input report.** Reading the virtual pad back
  with this project's own `hidwin` layer showed the gyro tracing the exact sine
  that was fed in, at about 1250 Hz.
- The host drives the device too: Windows set the lightbar and lit player LED
  one unprompted. That is the same channel adaptive-trigger effects arrive on.
- End to end with the real pad: `|accel|` came out at **1.000 g**, and the
  resting tilt reproduced the Linux note about the pad sitting ~7° nose-down on
  its curved underside.
- The usbip-win2 driver is **WHQL-signed by Microsoft** (`CN=Microsoft Windows
  Hardware Compatibility Publisher`), so it loads with test signing off and
  Secure Boot untouched. `install.ps1 -Check` prints the signer it finds.

The DualSense scales need no tuning because the protocol fixes them: 16.384
counts per deg/s, 835.07 per m/s². Both were confirmed by calling libVIIPER's
own converters — 1 deg/s gives 16, 2000 deg/s saturates an int16 exactly, and
one g gives 8189.

## What this port had to find out

Three things differ from Linux, and all three were measured rather than assumed.

**The ordinary gamepad collection is silent on Windows.** On Linux it is the
main source of buttons, because it is self-describing and so the button order
never has to be guessed. Here, twenty-five seconds of button mashing produced
*zero* reports from it while the vendor interface streamed throughout. So
everything comes out of vendor report `0x04` instead — buttons, sticks,
triggers, paddles, Home and the IMU in one frame. That costs the descriptor and
buys back synchronisation: no input can disagree with the gyro about when it
happened.

**The button bit order, measured.** Because there is no descriptor, every bit
was pressed to be known — `tools/map-buttons.py` does this. The order is not
one anybody would guess:

| byte | bit 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| 9 | D-up | D-right | D-down | D-left | A | B | **Select** | X |
| 10 | Y | Start | L1 | R1 | L2 | R2 | L3 | R3 |

Select sits between B and X. The paddles came out on byte 7 bits **3, 5, 4, 2**
for M1–M4 left to right, which **independently reproduces the Linux
measurement** on a different operating system through different code.

**The Linux notes have the sticks the wrong way round.** `PROTOCOL.md` marks
bytes 17/19 as the right stick and 21/22 as the left. It is the other way
about. The Linux relay reads its sticks from evdev and only ever *labelled*
those bytes, so the label was never exercised.

Also worth recording, for the `ds4` backend only: the documented gyro
resolution for a calibrated DS4, 1024 LSB per deg/s, is wrong for a ViGEm
virtual pad — it saturates the report at 32 deg/s and a flick of the wrist pins
the axis. **16.4** works, which is the full-scale figure of a real ±2000 deg/s
gyroscope, so the consumer is reading these values raw. That guess later turned
out to match the DualSense's documented 16.384 exactly.

## Requirements

- **Windows 10 or 11**, 64-bit
- **Python 3.8+** — and nothing else from PyPI. The relay is standard library
  and `ctypes` only, which is deliberate, as in the Linux original.

For the `ds5` backend:

- **[usbip-win2](https://github.com/vadimgrn/usbip-win2/releases)** — the
  kernel driver that attaches VIIPER's virtual device to this machine.
  WHQL-signed by Microsoft. Needs a reboot after installing, and restarts every
  USB 3.0 hub while it installs. Its installer **ships in `vendor\`** (v.0.9.8.1,
  BSD-2-Clause), hash-checked before it runs.
- `vendor\libVIIPER.dll` **ships here**, user-mode, nothing to install. From
  [VIIPER](https://github.com/Alia5/VIIPER) v0.10.1; the release binaries are
  Authenticode-signed by their author. It is GPL-3.0, which governs this
  distribution as a whole — see [NOTICE.md](NOTICE.md).

For the `ds4` backend:

- **[ViGEmBus](https://github.com/nefarius/ViGEmBus/releases)** — archived
  upstream since November 2023 but working; 1.22.0 is the last release.
- `vendor\ViGEmClient.dll` ships here, user-mode. Taken from the `vgamepad`
  PyPI package. **It is not Authenticode-signed.**

Optional, both backends:

- **[HidHide](https://github.com/nefarius/HidHide/releases)** — see below.

## Install

```powershell
.\install.ps1 -Check            # diagnose the chain, change nothing
.\install.ps1 -InstallUsbIp     # elevated; then REBOOT
py -3 tools\map-buttons.py      # measure the button order (21 presses)
py -3 apex4-ds4.py              # run it
```

**Nothing above touches the network.** Every dependency that can live in a
repository does: `libVIIPER.dll`, `ViGEmClient.dll` and the usbip-win2
installer are all in `vendor\`, so a clone installs on a machine with no
internet and keeps working if any upstream disappears. To install the driver
from somewhere else instead:

```powershell
.\install.ps1 -InstallUsbIp -UsbIpInstaller D:\keep\USBip-0.9.8.1-x64.exe
```

The one cost of vendoring a kernel driver is that a pinned copy goes on being
installed after upstream fixes something; `-InstallUsbIp` says so when the
upstream release is newer, and [NOTICE.md](NOTICE.md) records what to update.

`-Check` is the part that matters on a machine that is not mine: it names which
link failed rather than saying it does not work, reports each backend
separately, and ends by reading real frames off the pad and checking that
gravity comes out at 1.00 g — so the whole chain is tested, not the file list.

`-InstallUsbIp` makes a restore point first, downloads the current release from
GitHub, **refuses to run it unless its Authenticode signature is valid**, and
tells you what to expect.

Optional:

```powershell
.\install.ps1 -InstallHidHide   # needs an elevated shell; downloads from GitHub
.\install.ps1 -Hide             # hide the physical pad; asks for elevation itself
.\install.ps1 -Unhide           # stop hiding it
.\install.ps1 -FetchViiper      # refresh vendor\libVIIPER.dll to the newest
.\install.ps1 -Autostart        # a scheduled task, runs at logon
.\install.ps1 -Uninstall        # removes the task; leaves drivers and settings
```

### Hide the physical pad, or games see it twice

Without HidHide every game gets two controllers: the real pad and our virtual
one. In Steam the real one shows up as **Flydigi VADER3** — that is the name
the pad reports on its 2.4 GHz dongle; over a cable the same pad says *Flydigi
APEX 4*. Both are the physical device, and both should be hidden.

One command does the whole job, and asks for elevation itself:

```powershell
.\install.ps1 -Hide
```

It allow-lists the interpreter **first**, then hides every HID interface of
the pad, then switches device hiding on. The order is not incidental: hide the
pad before allow-listing the relay and you have a machine with no working
controller at all.

The relay also checks this every time it starts, and says so in one line:

```
HidHide: pad hidden from other programs (3 interfaces)
```

If something is exposed it names it. Running **elevated** — which is what the
scheduled task from `-Autostart` does, when that was registered from an admin
shell — it simply fixes it and carries on; unelevated it prints the command to
run. `hide_pad: false` in the config turns the whole check off.

The executable that must be allowed is the **real interpreter**, not `py.exe`:
the launcher only starts that interpreter as a separate process, and it is the
interpreter that opens the pad. `-Hide` uses `sys.executable` of the process
doing the work, so it cannot get this wrong by guessing.

Three traps, each of which cost a debugging session here:

**Hiding the gamepad collection is not enough.** This one took two sessions.
`MI_00` was hidden, then disabled outright, and Steam went on listing *Flydigi
VADER3* and responding to its buttons. The reason is that Steam reads the pad
through its **vendor** collection — `MI_02`, the same FFA0 collection this
relay reads — and nothing about hiding a gamepad collection touches that. Hide
`MI_02` and `MI_03` and the duplicate finally goes. This is why `-Hide` takes
every interface rather than the obvious one, and why `-Check` now tests every
interface too: a check that only looked at `MI_00` reported success while a
game was plainly seeing two pads.

**Hiding does not take effect until a reboot.** `HidHideCLI --cloak-state`
answers `--cloak-on` as soon as it is set, which reads like it is working; the
filter is not actually in the stack until the machine restarts. In between,
games see *both* pads and bind to whichever they enumerate first — so the same
game, launched twice from the same shortcut, behaves differently each time.
What that looks like is worth recognising: bind to the virtual DualSense and
the adaptive triggers click and gyro aiming works; bind to the physical pad
and the triggers do not merely misbehave, they are **absent**, because that
device has no DualSense channel at all, and aiming falls back to the bare
right stick.

**HidHide cannot hide a mouse or keyboard node at all.** The pad's `MI_01` is
a Mouse-class device, and HidHide registers as an `UpperFilters` entry on
**HIDClass**, so its filter is not in that stack. Measured: the entry was
added, `--dev-list` reported it, and the node went on opening for every
process. It is put on the list anyway — the rule "every interface" is worth
more than the exception — but `-Check` counts it separately rather than
failing for ever over something that cannot be fixed that way. It carries no
gamepad buttons, so it only matters if the pad starts moving the cursor by
itself; then disable the node with `pnputil /disable-device`.

**The hide rule names one device instance, not a model.**

```
--dev-hide "\\?\hid#vid_04b4&pid_2412&mi_00#8&245cbe3b&0&0000#{...}"
```

That `8&245cbe3b&0&0000` is the instance. Move the dongle to a different USB
port and it changes, the rule stops matching, the physical pad is visible
again, and the duplicate-binding failure above comes straight back. The relay
notices this at startup and names what is exposed; `-Hide` again adds the new
instance. Old entries are harmless and only removed by `-Unhide`.

And a shape worth knowing: the list above holds an **interface path**
(`\\?\hid#...`), which is what the entry looked like when hiding was first set
up here — and it hid nothing at all, while `--cloak-state`, `--dev-list` and
the filter registration all read as healthy. HidHide matches a **device
instance id** (`HID\VID_04B4&PID_2412&MI_02\8&272AB34&0&0000`). The two are
not interchangeable, and nothing warns you. The relay asks Windows for the
instance id rather than deriving it from the path by swapping separators.

### If the pad vanishes

Anything that hides HID devices will take the vendor interface with it, and the
gyroscope lives there. **reWASD** does this whenever a profile is applied, and
its driver keeps doing it after the window is closed — un-apply the profile.
`install.ps1 -Check` looks for this and says so.

### If the virtual pad will not come up

`could not start the VIIPER server on 127.0.0.1:3241` means something already
has that port — usually a second copy of the relay, or DS4Windows 5, which
bundles VIIPER too. Stop the other one.

## Settings

`%APPDATA%\flydigi-apex4\config.json`, written by `map-buttons.py` and editable
by hand. Flags override it, so anything can be tried without editing.

| Key | What it does |
|---|---|
| `backend` | `ds5` or `ds4` |
| `ds5_edge` | present the Edge rather than a plain DualSense; the paddles need it |
| `paddles` | what the four back paddles do, left to right |
| `gyro_map`, `accel_map` | axis order; a leading minus inverts, e.g. `"pitch,-yaw,roll"` |
| `adaptive_triggers` | `ds5` only; translate the game's trigger effects onto the pad |
| `trigger_translation` | `general` (default) reads the DualSense's own fields for effects 0x21 and 0x25; `flydigi` uses only their pattern table. See below |
| `trigger_translation_left`, `trigger_left_gain` | the same choice, and a strength multiplier, for the left trigger alone; see below |
| `trigger_weapon_mode`, `trigger_narrow_break`, `trigger_narrow_from_start`, `trigger_weapon_span`, `trigger_automatic_narrow`, `trigger_automatic_detect` | readings of a game's intent that can be switched over either table; see below |
| `trigger_param_interval_s` | how long an effect holds before a parameter change is sent on; see below |
| `ds4_gyro_lsb_per_deg_s` | `ds4` backend only; see the note above |
| `gyro_aim` | `off`, `stick` or `mouse` — aim with the gyroscope without Steam Input; see below |
| `gyro_aim_button` | which button has to be held for it, e.g. `l2`; empty means always on |
| `gyro_aim_map` | which gyro axes drive horizontal and vertical; default `"-yaw,-pitch"`, both signs measured |
| `gyro_aim_stick_deg_s` | `stick` mode: the rate, in deg/s, that pushes the stick fully over. Default 45 — **lower is faster** |
| `gyro_aim_stick_deadzone` | `stick` mode: the game's own deadzone, as a fraction; the gyro is lifted clear of it |
| `gyro_aim_mouse_sens` | `mouse` mode: mouse counts per degree of rotation |
| `gyro_aim_deadzone_deg_s` | rotation slower than this is ignored, so a held pad does not drift |
| `gyro_aim_hotkeys` | button → mode, switched live by holding all four paddles; `false` disables. The same chord with D-pad up/down retunes the sensitivity and is always on |
| `hide_pad` | check at startup that HidHide hides the physical pad, and fix it when running elevated; default `true` |
| `log_file` | mirror everything printed into `%APPDATA%\flydigi-apex4\relay.log`; `true` (default), a path, or `false`. The previous run is kept as `relay.log.1`; it stops growing past 8 MB |
| `verbose` | log every rumble level and every trigger translation. Noisy, and the only way to see what a game actually asks the triggers for |
| `button_bits` | the measured bit for each input |
| `rate_hz` | output report rate, default 250. The pad streams at 1000, and on `ds5` the USB endpoint is polled at 1000 too, so raising this costs CPU and buys latency |
| `drop_after_s` | how long the real pad may be gone before the virtual one is unplugged too, default 5 s |
| `exit_after_s` | how long before the relay gives up entirely; 0, the default, means never |

A paddle target the chosen backend cannot provide — `l4` on `ds4`, say — is a
warning and that one paddle goes quiet. Falling back should leave you with a
working pad, not no pad.

**Signs are not derivable.** If aiming goes the wrong way, invert that axis in
`gyro_map`. The Linux notes make the point that two of three derived signs
turned out inverted in practice, and that a test page's icons are too small to
notice it — fix it in a game.

## Tools

| Tool | Use |
|---|---|
| `tools/map-buttons.py` | measure which bit is which input; writes the config |
| `tools/caps.py` | what each collection declares; `watch` to see it live |
| `tools/watch.py` | both collections side by side — how the silence was found |
| `tools/dump.py` | decode the vendor stream in physical units |
| `tools/vigem-test.py` | the output half alone, with no pad |
| `tools/trigger-test.py` | fire trigger effects; `sweep` walks every one, `direct` reaches the two modes a DualSense cannot ask for |
| `tools/aim-test.py` | gyro aiming live, with no game in the way — settles which side has a sign wrong |

## The virtual pad follows the real one

Switch the Apex 4 off, or let it fall asleep, and the virtual controller is
unplugged after `drop_after_s` (5 s) — so a game is not left reading a pad
nobody is holding. The relay keeps running and plugs it back in the moment the
real pad returns:

```
pad gone for 5 s; unplugging the virtual one
pad is back; virtual DualSense Edge plugged in again
```

**It also waits for the pad at startup** rather than exiting, which matters
for the scheduled task: measured here, the task fired at logon with the pad
switched off, exited 1, spent its three retries inside three minutes and was
still not running two hours later — with the pad on for most of them. Now it
waits, asleep, and takes the pad whenever it turns up. `exit_after_s` still
has the last word for anyone who wants the process to end instead.

Nothing has to be restarted, which is why the timeout can be short: being
wrong costs a controller that reappears a second later. Set `drop_after_s` to
0 to keep the virtual pad plugged in regardless, or `exit_after_s` if you want
the process to end instead — useful when something else restarts it.

Both triggers are set back to normal whenever the virtual pad goes, and the
new one starts with no effects. A Lock left engaged by a game would otherwise
outlive the controller that asked for it.

**Replugging waits for VIIPER to let go.** Tearing a virtual USB bus down is
asynchronous over there — its log says "Started bus cleanup goroutine" and,
later, "timeout: removed empty bus". Measured by closing a pad and rebuilding
at once, four times over: the first build takes 2.0 s and every rebuild
**7.05 s**. Asking for the new bus before the old one has gone fails, so the
relay keeps asking for up to 20 s rather than taking the first no.

It took a power cycle on real hardware to find that: the pad came back faster
than the cleanup, `CreateUSBBus` failed, and the unhandled error **ended the
relay** — so switching the pad off and on again left no controller at all,
which is the exact opposite of what unplugging on the way down is for. Plugging
the virtual pad in is now retried every 2 s and can no longer take the process
down with it, because it is the one step here that depends on a kernel driver
and so the one that can fail for reasons this program does not control.

## Gyro aiming, without Steam Input

Most PC games do nothing with a gamepad's gyroscope. The usual answer is Steam
Input, which converts gyro to stick or mouse for you — but Steam Input
re-presents the pad to the game as something of its own, and the game then
stops sending DualSense trigger effects. **You get the gyro or you get the
adaptive triggers.** There is no Steam setting for adaptive triggers to split
the difference with: the only PC interface for them is the game-side call
`ISteamInput::SetDualSenseTriggerEffect`, which the game has to make itself.

So the relay does the conversion instead, upstream of all of that. The game
still sees a plain DualSense, which is what keeps the triggers alive.

```powershell
py -3 apex4-ds4.py --gyro-aim stick --gyro-aim-button l2
```

| `gyro_aim` | |
|---|---|
| `off` | default; the IMU is still reported, for games that read it themselves |
| `stick` | rotation rate is folded into the right stick, on top of the physical one |
| `mouse` | rotation is integrated and moved as mouse input |

`stick` works in any game that has gamepad aiming at all, and keeps everything
inside the controller. `mouse` can be 1:1 with your hands, which `stick` can
never be — a stick can only ask for a turn *rate* — but it needs a game that
takes mouse input while a gamepad is connected.

### Switching mode and sensitivity without stopping the game

Hold **all four back paddles** and press:

| Chord | Effect |
|---|---|
| four paddles + **X** | gyro aiming off |
| four paddles + **A** | mouse |
| four paddles + **B** | stick |
| four paddles + **D-pad up / down** | the live mode, one step more / less sensitive |
| four paddles + **D-pad right / left** | `stick` only: deadzone lift, one step up / down |

The pad buzzes once when anything changes, because the console is not visible
from inside a game and there would otherwise be no way to tell it registered.

A sensitivity step is ×1.2, so five presses double it; the deadzone lift moves
in flat 2% steps, because it is matched against a number the game keeps to
itself and the only way to find it is to walk up until the dead patch closes.
Both are one step per press rather than a repeat while held — a repeat would
make the result depend on how long your thumb stayed down, which is no way to
land on a setting. Each mode carries its own numbers (`stick` has a rate and a
lift, `mouse` has counts per degree, and they are not comparable), so retuning
one leaves the other alone. At the end of a range a press does **not** buzz,
which is how you feel the limit.

**Up/down and left/right are not two ways to fix the same thing.** Too little
lift is a *dead patch around centre* — small movements do nothing, then aiming
starts abruptly. Too little sensitivity is *slow everywhere*. Turning the
sensitivity up to escape a dead patch only makes the aim coarse and leaves the
patch exactly where it was, which is why the lift has a hotkey of its own.

The adjustment lasts until the relay stops; the chosen values are printed to
the console, so copy them into `gyro_aim_stick_deg_s`,
`gyro_aim_stick_deadzone` or `gyro_aim_mouse_sens` to keep them.

This exists because which mode a game wants is not knowable until you are in
the game — measured here, the same game felt "very slow" on stick and right on
mouse — and changing it by restarting the relay takes the controller away for
seconds while VIIPER disposes of the old bus. All four paddles at once is the
chord because no game asks for it; while it is held the paddles, those face
buttons and the whole D-pad are kept from the game, so changing mode does not
also fire whatever they do in it. Remap or disable the face buttons with
`gyro_aim_hotkeys` in the config; the D-pad is fixed.

`gyro_aim_button` is the activator: hold it to aim, release to stop. `l2` and
`r2` count as held from about a fifth of the pull, so aiming starts as a
shooter's aim-down-sights does. Leave it empty for always-on. Rotation slower
than `gyro_aim_deadzone_deg_s` (1.5 deg/s) is dropped so that holding the pad
still does not creep.

### Why gyro-to-stick feels dead without one more step

The first build of `stick` mode felt, in the words of the person testing it,
"somehow very weak" — and the arithmetic says it had to. An ordinary aiming
movement is 10–40 deg/s. Against a full scale of 180 deg/s that is 7–22% of
the stick, and games cut an inner deadzone of 10–20% off the right stick, so
**most of the aiming landed inside the deadzone and did nothing at all**. A
2 deg/s nudge produced 2.12 of the stick's 127 — 1.7%, which no game would
act on.

So the gyro's contribution is now remapped from `0 … 1` onto
`gyro_aim_stick_deadzone … 1`: the smallest real movement already clears the
game's deadzone, and none of the range is spent escaping it. The same nudge
now produces 20.85. The lift is applied to the vector, not to each axis, so a
45° turn stays at 45° rather than being bent towards an axis, and magnitude is
clamped before the lift so a fast whip cannot overshoot the edge.

If small movements still do nothing, raise `gyro_aim_stick_deadzone`; if the
aim jumps the instant the pad moves, lower it. 0.15 is a guess at a number the
game never tells anyone, so expect to move it. What it is worth, for a slow
3 deg/s correction against a full scale of 45:

| lift | stick | of travel |
|---|---|---|
| 0% | 8.5 / 127 | 7% |
| 15% | 26.2 / 127 | 21% |
| 25% | 38.1 / 127 | 30% |
| 35% | 50.0 / 127 | 39% |

A game that cuts 25% off the stick swallows the whole 15% row, which is felt
as a dead patch around centre — hence the hotkey, four paddles + D-pad right,
to walk it up from inside the game until the patch closes.

### `stick` was still too slow, and why 45

Clearing the deadzone was not enough: the same tester came back with "very
slow" for `stick` while `mouse` at the same moment felt right. Full scale was
120 deg/s, and the arithmetic says why. An aiming correction is 10–40 deg/s,
so a 20 deg/s turn asked for **29%** of the stick — a gentle lean, not an aim.
120 deg/s is the rate of turning your whole body round; it has no business
being the number that puts a crosshair on a head. At 45 the same turn asks for
**53%**, and the default is now 45.

There is a ceiling this cannot raise. A stick sets a turn **rate** and the
*game* decides what rate full deflection means, so once an ordinary movement
already pushes the stick to the edge, lowering `gyro_aim_stick_deg_s` further
only makes the aim coarser — everything saturates sooner. If `stick` is still
slow with the stick pinned, the thing to raise is the game's own look
sensitivity, or use `mouse`, which integrates to an angle and has no ceiling
at all. That difference is not a tuning problem; it is what the two modes are.

### If aiming is inverted or fights you

**First check that the game is bound to the virtual pad at all.** If the
physical pad is not hidden, the game may be reading that one instead, and then
gyro aiming is not inverted — it is simply absent, and what you are feeling is
the bare right stick. The tell is the triggers: no clicks at all means the
game is not on the DualSense. See the HidHide traps above.

Second, `stick` mode is not the only thing that can be reading the gyro. A game with
native DualSense support reads the pad's motion itself, and this relay reports
real IMU data in the DualSense report precisely so that it can. With both
running you have **two aim sources at once**, often with opposite polarity,
which feels like inverted and weak at the same time as they partly cancel.
Turn the game's own motion aiming off, or leave it on and set `gyro_aim` to
`off`. `tools\aim-test.py` tells the two apart: it prints what the relay is
about to send, with no game involved, so a direction that is right there and
wrong in the game is the game's doing.

```
py -3 tools\aim-test.py
X ----------#--------    +0.0 d/s   Y ----------#--------    +0.0 d/s
```

Two more things found while building it, both worth knowing before you tune:

- **`mouse` mode's sensitivity is not pixels.** Windows applies pointer
  acceleration to relative mouse input: asking for `dx=40` here moved the
  desktop cursor **59** pixels. Games that read raw input — which is most
  shooters — are not affected and see the number as sent. The relay does not
  compensate, deliberately: correcting for the desktop would put that error
  into every game that does the right thing.
- Fractions are **carried between frames** rather than truncated. At 250 Hz a
  slow turn is a fraction of a count per frame, and rounding each frame away
  would simply discard slow movement — exactly the movement a fine aim is made
  of.

## Adaptive triggers

The game sends a DualSense effect; the relay turns it into the Apex 4's own
force-trigger command (`[5, 160, 1, 0, side, mode, p1..p5]`). The translation
table is Flydigi's own, read out of their SDK rather than guessed, and is
vendored unchanged in `apex4ds4/_ds5/trigger_map.py`. The policy around it
comes from the Linux project and every rule in it was measured:

- effects go out with **applyFlag 0**, so the profile in the pad's flash is
  never rewritten by something a game sends hundreds of times a session;
- **every effect is sent more than once**, because the pad acknowledges
  nothing a relay can see — the very first left-trigger effect sent on
  hardware did not take, and the identical packet sent again did;
- **changes are rationed, repeats are not.** Each *change* freezes the pad's
  sticks for ~50 ms; the same packet repeated costs nothing. So a change of
  mode goes out at once, but a parameter ramp within one mode is sampled at
  `trigger_param_interval_s` (0.5 s), or 0.15 s if something moved by more
  than a quarter. A game that ramps an effect every 20 ms would otherwise make
  the sticks stutter;
- on exit both sides are set back to normal, because a Lock left engaged
  survives the relay and then nothing running knows about it.

An effect Flydigi's table does not recognise is logged, not guessed at, and
the trigger is left alone — except the three the Linux project added mappings
for (bow, galloping, machine), which are marked as its own rather than
Flydigi's.

### Flydigi's table, and the `general` alternative

Flydigi's table is a **pattern matcher**, not a converter: it recognises the
byte sequences particular games emit and maps each to a hand-tuned effect,
with a fixed guess for everything else. That is their note, kept in the
vendored file, and it is accurate — but most real traffic lands on the guess.

Measured with `verbose` on, over eight minutes of one game: 149 effects, every
one of them `0x21` (resistance across a band of the pull), `0x25` (resistance
that gives way) or "off". With Flydigi's fallbacks in charge:

| the game asked for | the pad was told |
|---|---|
| zones 7–9, stroke 134–192, force 2 of 8 | resist from stroke 128, strength 32 of 255 |
| zones 6–9, stroke 115–192, force 2 of 8 | resist from stroke **140**, strength **1** of 255 |
| zones 5–9, stroke 96–192, force 3 of 8 | resist from stroke **140**, strength **10** of 255 |
| the **whole pull**, force 1 of 8 | resist from stroke **140**, strength **1** of 255 |
| zone 7 only, stroke 134–154, force 1 | resist from stroke **1**, strength 1 |
| `0x25` zones 2–6, force 2 | recoil from 70, for 50, strength 68 |

Three faults, none of them subtle:

- **Position came from constants in the branch, not from the data.** The 140
  is literal: on the left trigger every mask with its high bit set hits one
  catch-all that starts resistance at stroke 140, whether the game asked for
  115, 96 or 0.
- **Strength was read from the wrong byte** — a raw byte of the force
  *packing* rather than an unpacked level. Hence the inversion in rows 2 and
  3: the game asks for more force and the pad is told less.
- **A band that stops short was sent as `race`**, which has a start and no
  end, so the notch at 134–154 became resistance from the very beginning.

So `general` decodes the fields for what they are: the band from the 10-bit
zone mask, the strength from the three-bit levels inside it, `race` when the
resistance runs to the end of the pull and `recoil` — the only mode with both
a start and a length — when it stops short.

| the game asked for | general sends (at gain 1.0) |
|---|---|
| zones 6–9, force 2 of 8 | race from 151, strength 20 |
| the whole pull, force 1 of 8 | race from 41, strength 2 |
| zone 7 only, force 1 | **a break** giving way at zone 7 |
| `0x25` zones 2–6, force 2 | **a break** resisting from zone 2, giving way at zone 6 |

The strengths are small on purpose: see the force scale below. A break always
goes out at 68 — the game's force level is not mapped onto it, because mode 3
at strength 0 and at 68 were measured to be the same break — and its position
is solved from the measured give-way law, also below.

**`general` is the default**, which it was not for most of this project's
life. Flydigi's table won every earlier comparison — but it was winning
against a general translation carrying two faults of its own: every onset
came early, because the stroke scale was taken to be the 0–192 of Flydigi's
own interface rather than the measured one, and a one-zone effect was read as
a break, which in the test game was the car's throttle. Both are fixed and
measured, and the comparison was then run again, in one game: the gun and the
automatic's rattle came out level, the brake and the aim stopped being the
same effect, and the trigger pushed back better.

One game is thin evidence, so `flydigi` is one line away. Their table is the
better bet in a game they tuned for and the worse one everywhere else, where
everything lands on a fallback that ignores what was asked.

It replaces **only** `0x21` and `0x25` in any case. Every other type still
goes to Flydigi's hand-tuned branches and to this project's own mappings for
bow, galloping and machine.

#### The pad's own modes, which the names misdescribe

Flydigi's enum calls mode 3 "recoil", but it is **not a kick**: it is a band
of resistance that gives way once, which is what a gun's trigger does. Their
own UI labels modes 2 and 3 the other way round from the enum. The rattle a
machine gun wants is mode 2 ("sniper" in the enum), which is where `0x26` and
`0x27` already go.

#### Where a break gives way

A break cannot be stopped on — when the resistance yields, the finger lurches
forward — so judging the point by hand is hopeless. Instead nothing was asked
of the hand but a slow, even pull to the bottom, repeated a dozen times, while
the analogue value was traced. The give-way shows in the trace as a jump in
speed.

That the jump is the pad and not the finger was checked against a control with
no effect at all: a bare pull peaked at 666–1358/s and landed anywhere between
22 and 229 of 255, while a break came in at 3100–5900/s and within a few
counts of the same place every time.

| stroke | 20 | 60 | 100 | 140 | 60 | 60 | 60 |
|---|---|---|---|---|---|---|---|
| band | 60 | 60 | 60 | 60 | 20 | 120 | 200 |
| **gives way at, of 255** | 36 | 84 | 132 | 188 | 66 | 102 | 132 |

Fitted: `axis = 1.26 × stroke + 0.37 × band − 17`, no point off by more than 7
of 255. Checked on a combination held out of the fit — 100+60 wide was
predicted at 153 and measured at 148.

Three things follow:

- **This law is for where a break *yields*, not where it starts to push.**
  Those are two different points, and an earlier note here confused the
  matter by claiming mode 3's stroke was a scale of its own that could not be
  read off mode 1's. It can — see the next section.
- **A break does reach the far end of the pull.** 140+60 gives way at 188 of
  255, three quarters down. The old note here said it stopped at the middle,
  and the code clamped every break to stroke 20 because of it. Both are gone:
  a notch is now placed where the game asked for it, to within a count or two.
- **The band is the length of the resistance, not its weight.** A band of 20
  against one of 60 reads as "shorter, same force" — and it carries the
  give-way with it, which is why it appears in the law at all.

Strength still does not: 64+60 at strength 0 and at 68 were the same break.
Every break therefore goes out at Flydigi's own 68. At 200 it becomes a wall,
stopping a quickly pulled finger before the give-way.

A band under about 40 is passed unnoticed; Flydigi's own breaks run 36–200
wide, and 60 is the default here.

#### Where a break starts to push, and why both ends can be aimed

A DualSense `0x25` names **two** zones, the start and the end of a band. For a
long time only the start was used and the break went there, which for the one
game measured — zones 2–6 — gave way at 20% of the pull. It felt like a gun,
so it shipped; it is still not what was asked for.

Four breaks were then put side by side against that same request, applied
straight to the pad, one per hand-advanced step:

| sent | resists from | gives way at | felt |
|---|---|---|---|
| `recoil [36, 60, 68]` | 0% | **20%** | "срыв процентах на 20, натяг короткий" |
| `recoil [70, 50, 68]` | 17% | **35%** | "срыв процентах на 35, натяг подлиннее" |
| `recoil [117, 60, 68]` | 42% | **60%** | "срыв на 60, сопротивление ближе к срыву — на срыве" |
| `recoil [76, 201, 68]` | 20% | **60%** | "всё так, как ты написал" |

The first is what shipped, the second is Flydigi's own answer to that request,
the third puts the break at the end zone, and the fourth spans the band the
game actually asked for. Every one landed where the two laws predicted,
including the predicted *start* — which is the result that matters:

> **`stroke` sets where a break begins to resist, by the `race` law
> `1.383 × stroke − 54`. `band` stretches that resistance forward to the
> give-way, by the law above.** Both ends of a break can be aimed at once.

So the whole band now reaches the pad. The band is solved for first, then the
stroke is solved back from it, which means a clamp costs the *start* and never
the give-way — the point the hand actually noticed on the bench. A request for
all ten zones runs the band past 255 and so begins late, at 44% rather than 0,
but still yields where it was told to.

The fourth was chosen over the first by feel, in a direct A/B.

**That A/B was a pistol, and a pistol is the easy case.** It fires from a
released trigger, so the band is crossed once, cleanly, and the break is the
whole sensation. An automatic is a different problem: it holds the trigger
down and alternates `0x26`, the pad's rattle, with `0x25`, the break, several
times a second. The rattle is untouched by any of this — `0x26` goes
through Flydigi's table under both translations and comes out identical. What
changed is the other half, and it changed in the worst place: the span makes
the finger push through resistance across 21–60% of the pull before anything
gives way, where the old narrow break let go at 20% and left the rest free.

(An earlier draft here guessed that the band was being re-armed *under* a
finger already inside it. Logging the pull at each effect's arrival showed
otherwise — the game arms the break while the trigger is up — and that guess
is what the `held` detector below was built on, and what refuted it. The
observable effect is the same either way: a long band to shove through.)

That was a hypothesis when it was written, prompted by the first report from
a game — "неплотно, сильнее продавливается и не так отзывчиво", hedged by the
reporter's own "но это неточно". It predicted something checkable: that the
axis during sustained fire sits inside 21–60%. So it was checked.

With `verbose` on the relay now prints a **HOLD** line each time a trigger
comes back up, giving where the finger sat for the whole of that hold — in
the DualSense's own ten zones, the unit a game asks in. Over 14 holds and
about 4 900 frames of real firing:

| band | where it is | share of firing time the finger spent in it |
|---|---|---|
| the narrow break (`trigger_weapon_span: false`) | zones 0–1, 0–20% | **0%** |
| the span (default) | zones 2–6, 21–60% | **31%**, up to 66% on short holds |

Both halves hold. The old narrow break sat where a firing finger never goes —
not one frame in zone 0 across the whole capture — so it could not have been
felt during fire at all. The span covers a third of it, and the game re-armed
it 28 times in that session: each re-arm drops a fresh 68 of resistance under
a finger already inside the band, which is pushed through rather than broken.

The rattle is not displaced by any of this, which was the other suspicion:
writes came out as 28 breaks to 15 rattles, 35% — against 38.5% measured for
`general` and 40% for `flydigi` earlier, the same within the noise of a
sample this size.

For contrast, the left trigger under a held aim has a median of exactly 100%
and spends 96–97% of its time in zone 9. The top of its travel is unused.

So the span is right for a pistol, which fires from a released trigger, and
in the way for an automatic, which does not.

Turning the span off was then tried in the same game, and the verdict matched
the numbers from the other side: "автомат плотнее, как в flydigi. пистолет
норм в целом, хоть и не такой крутой как в предыдущем варианте." The two
weapons want opposite things.

| | span on | span off |
|---|---|---|
| time in zones 2–6 | 31% | 41% |
| **time bottomed out** (zone 9) | **54%** | **32%** |
| **median pull** | **91%** | **74%** |

The span was pushing the finger to the floor: with it, the trigger spent over
half of all firing time jammed at the bottom. The left trigger did not move
between the two captures — 93% against 96% bottomed, median 99% against 100%
— which is the control that says the difference is the setting and not a
different evening's trigger finger.

#### Telling an automatic from a pistol

A game sends the **same** `0x25` for both, so the effect cannot say which is
in hand. What can is the rattle beside it: an automatic interleaves `0x26`
with its break every 3–5 seconds, and a pistol never sends one. From the
capture, right trigger, seconds from the first break:

```
 0  0x25 44 00 02      automatic: a break
 4  0x26 ff 03 ...       ... and a rattle, interleaved
 6  0x25 44 00 02
 9  0x26 ff 03 ...
...
23  0x25 44 00 01      pistol: breaks only, no rattle within 19 s
32  0x25 44 00 01
34  0x25 44 00 02      automatic again, rattle again
```

So `trigger_automatic_narrow` (on by default) gives the narrow break to a
`0x25` within six seconds of a rattle on the same side, and the span to every
other one. Six of the eight automatic breaks in that capture are caught; the
two misses are the first of each burst, which arrive before the burst's first
rattle and are corrected by the next break. `tests/automatic_check.py`
replays the whole captured sequence and asserts exactly that split.

The strength byte also differed — `02` for the automatic, `01` for the pistol
— but that is one weapon each and could be nothing more than two guns with
different recoil, so it is not used.

**Checked in the game afterwards**, verdict "теперь плотно", and the capture
shows why. Thirteen breaks, ten classified as intended:

```
auto     -> span      a miss: first break of the burst, no rattle yet
auto     -> narrow    x5
pistol   -> narrow    a miss: the rattle was 5 s old, the window still open
pistol   -> span
auto     -> span      a miss: first break of the second burst
auto     -> narrow    x4
```

The HOLD numbers came out at 32% bottomed and a median of 70% — the same as
with the span off everywhere, and half the 54% / 91% the span alone produced.
The automatic got what it wanted while the pistol kept its span.

Two of the three misses are the known first-of-burst case. The third is new
and is the window's price: a pistol shot fired within six seconds of a burst
is still taken for automatic. Worth knowing; both outcomes are a working
break, so it costs the better of two rather than breaking anything.

Every automatic break in this second capture arrived within **2** seconds of
a rattle, so a 4-second window would have classified all thirteen correctly.
The six comes from the first capture, which had one five-second gap. Tuning
it on two captures of one game would be fitting noise, so it stands at six.

#### How far this generalises

It is a guess about **games**, in the same class as `trigger_narrow_from_start`,
and it has been tried on one. What argues for it is that it does not key on
one game's byte patterns but on how the DualSense itself is meant to be
used: `0x26` is Sony's own machine-gun effect, so any game that builds an
automatic the intended way lands in the rule.

What it costs when it is wrong is small by construction. A game that drives
something else with `0x26` on the same trigger, or an automatic that sends no
rattle at all, gets the *other* break — and both breaks were judged workable
by hand before either became a default. It touches `general` only, effect
`0x25` only, mode 3 only; the `flydigi` table, `0x21`, `0x26` and everything
else never see it, and one line turns it off.

#### Asking the finger instead of the game

There is a second signal, and it assumes nothing about the game at all. A
`0x25` arriving while the trigger is **already down** is a re-arm during
sustained fire, because that is what sustained fire is; one arriving on a
released trigger is a weapon being readied or a shot about to be taken from
rest. `trigger_automatic_detect` chooses which signal is used:

| | asks | standing miss |
|---|---|---|
| `rattle` (default) | the game — a `0x26` within six seconds | the **first** break of a burst, which arrives before that burst's first rattle |
| `held` | the finger — the pull at or past `HELD_AT`, a quarter of travel | **refuted below** |
| `both` | either of the two | — |

**`held` was tried and it does not work here.** The reasoning was that a game
re-arms its break under a held finger during sustained fire. The game does
not. It swaps the two effects *around* the pull: the rattle goes out as the
trigger goes down, the break as it comes back up. Captured with the pull
logged at each effect's arrival:

| effect | arrivals | at 0–1% of pull | median pull on arrival |
|---|---|---|---|
| `0x26` rattle | 15 | 0 | **100%** |
| `0x25` break | 38 | 30 | **0%** |

So the detector stayed silent for 33 of 38 breaks and they got the span,
which is "span everywhere" by another name — and it measured worst of all
three arrangements: 71% of firing time bottomed out, median pull 92%, where
`rattle` gives 32% and 70%.

It is kept, switchable and off, because that is one game's habit and another
may genuinely re-arm mid-burst. It should not become a default without a
capture that shows breaks arriving on a held trigger.

`HELD_AT` is a quarter of the pull, well below where a firing finger lives —
over real bursts the 10th percentile sat at 42–61% of travel, and between
taps the trigger returns under 16%.

The pull is now fed to the translation on every frame regardless of
verbosity, since it decides which break a weapon effect becomes; a relay that
only knew the axis while being watched would behave differently when watched.
With `verbose` on, every effect line carries the pull at the instant the
effect arrived — "trigger at 71%" — which is the evidence `held` stands on
and cannot be recovered after the fact.

An earlier use of held state — deferring *writes* under a finger — had to be
removed because it froze an automatic's rattle. Choosing parameters from it
defers nothing and does not repeat that mistake.

No translated force reaches 255 at all (`FORCE_MAX`): at 255 the finger
cannot pass, so nothing of the effect can be felt except the wall. Mode 4 is
the mode for a hard stop, and a game that wants one asks for it.

The peak force is used, not the mean: the pad has one strength for the whole
band, and averaging a ramp flattens what gives it its character.

One fix came out of this that applies everywhere: a DualSense force is stored
as *value minus one*, so a stored `0` is force level **1 of 8** — the lightest
it can ask for, not nothing. The old helper read the raw value as the level
and turned a stored 0 into 3 of 255.

### Corrections you can switch over the table

Each is a guess about a particular **game** rather than a fact about the pad,
and each leaves the rest of Flydigi's table alone. The first two are off by
default; the rest are on, and their rows below are what changing them does.

| setting | what it does |
|---|---|
| `trigger_weapon_mode: "race"` | a wide `0x25` becomes plain resistance instead of a break — for a game that drives a throttle or a brake with the weapon effect |
| `trigger_narrow_break: true` | a one- or two-zone `0x21` becomes a break instead of Flydigi's `race [1, 1]`, light resistance from the start of the pull |
| `trigger_weapon_span: false` | a `0x25` breaks at its **start** zone and its end zone is ignored — the behaviour before the band was measured, and what an automatic weapon wants |
| `trigger_automatic_narrow: false` | stop telling an automatic from a pistol at all, and give every `0x25` the span |
| `trigger_automatic_detect` | how that telling-apart is done: `rattle` (default), `held` or `both` — see above |

### The left trigger, where the table throws the mask away

Two settings touch the left side alone:

| setting | what it does |
|---|---|
| `trigger_translation_left` | the translation for the left trigger only; `null` means the same as `trigger_translation` |
| `trigger_left_gain` | multiplies the strength of **left** trigger effects only |

The two sides of Flydigi's table are not of the same quality, and the vendored
file says so in its own header: the right trigger pattern-matches in detail,
the left is a single mapping. The left `0x21` branch tests only whether the
zone mask reaches the last two zones, and then hardcodes the start:

```python
if p[1] == 3:
    out[0], out[1] = 140, (p[5] + 1) & 0xFF
```

140 of 192 is about 73% of the pull. So in one game, measured:

| the game asked the left for | what it asked | sent |
|---|---|---|
| the car's brake | all ten zones | `race [140, 2]` |
| aim | the top three zones | `race [128, 32]` |
| aim, firmer | the top three | `race [140, 10]` |
| everything else | varies | `race [140, 1..10]` |

The brake and the aim are opposite requests — a pedal that resists from the
first millimetre, and a stop at the end of the pull — and they arrive as the
same thing: resistance from two thirds down. By feel in the game they are
indistinguishable, which is the symptom this explains.

`trigger_translation_left: "general"` reads the mask and starts the race at the
first zone the game named. Paired with `trigger_translation: "flydigi"`, which
keeps the right side, the game's own masks are followed instead of being
flattened. Captured in that game: aiming asks for the **whole pull**
(`ff 03`) and the car's brake for the **second half only** (`f0 03`, `e0 03`,
`c0 03`, moving with the car) — the opposite way round from what a pedal
suggests, and Flydigi's table sent all four out as resistance from 140.

Judged in that game: the two states are no longer the same effect, and each
starts where its own mask says. `trigger_left_gain` trims the strength if one
of them comes out too heavy or too light.

### Where resistance actually starts, measured off the pad

The `stroke` parameter is not a percentage of the pull, and the 0–192 range
in Flydigi's own interface is not its scale. Measured by applying
`race [stroke, 32]`, pulling slowly until the resistance was felt, stopping
there, and reading the **analogue value back off the pad** — no judging
percentages by hand:

| stroke sent | 32 | 64 | 96 | 128 | 160 | 192 | 224 |
|---|---|---|---|---|---|---|---|
| resistance begins at, of 255 | 20 | 32 | 72 | 124 | 168 | 208 | 252 |

224 is accepted and lands at 252, so the scale does not end at 192. A line
through the points is `axis = 1.386 × stroke − 57`: anything up to about **41**
resists from the first millimetre, and **225** puts the onset at the very end.

Inverted, that is what the translation needs — `stroke = 0.72 × axis + 41` —
and it was checked before being used: zone 5, half the pull, asks for stroke
133, predicted to engage at 127, measured at 132.

The old form was `zone × 192 ÷ 10`, which put every onset early. Zone 5 went
out as 96 and engaged at 72 of 255, a little over a quarter of the pull
instead of half. That is why a car's brake asked for at mid-travel arrived at
25–30%.

### What the pad's force scale actually is

Measured on the pad, in `race`, by feel, at a start of 1 and again from the
middle of the pull:

| strength of 255 | from the middle | from the start |
|---|---|---|
| 2 | weak | medium |
| 32 | medium | — |
| 64 | — | firm all the way to the stop |

So the useful part of the pad's range is roughly its bottom fiftieth, and
where an effect **starts** changes how strong it feels as much as its strength
does. The eight DualSense force levels are spread over 2…64 for that reason.
An earlier mapping used 32…200, which put the DualSense's lightest level at
what the pad reads as medium and its heaviest well past firm — every effect
arrived as a wall with a different starting point.

### How to find out which effect a game uses for what

Not from its traffic. **The pad holds the last effect until the game replaces
it**, and games set an effect at a state change and then leave it — so an
effect in the log may have been set a minute before the trigger that meets it
was pulled, and a game that clears an effect leaves the trigger bare.

Turn `verbose` on and look for the `PULL` lines, which record what a trigger
was holding at the moment it was pulled:

```
[17:53:44] PULL right to 149, holding mode 1 params [1, 68, 0, 0, 0]
```

That is the only reading that attributes an effect to an action. Guessing
instead — from which effect arrived nearest in time, or from the shape of its
zone mask — produced a confident and completely wrong map of one game, in
which the pistol and the car's throttle were each other.

### Delivering an effect, which is not the same as sending one

**No two commands within 60 ms** (`WRITE_GAP_S`, and `QUIET_AFTER_TRIGGER_S`
in the writer thread, which also keeps rumble out of that window). A change of
effect takes the pad about 50 ms — the same 50 ms that shows up as frozen
sticks. At 10 ms apart the second side's command landed inside the first's and
**the two triggers came out with each other's effects**. Changes of mode are
rationed to one per `MODE_GAP_S` (100 ms) for the same reason.

That ration is a real limit, not a precaution. An automatic weapon in one game
alternates two effects — `0x26`, the pad's vibration, and `0x25`, a break —
several times a second, and the pad holds one effect at a time. Some of that
alternation cannot be delivered, and nothing in software can change it.

There used to be a second rule here: **an effect is not changed under a finger
that is already pulling**, for up to three seconds. It is gone. It was added to
cure a game whose effects came out swapped, and the swap turned out to be a
misreading of which effect belonged to which action — see the `PULL` lines
above — so the rule never had a reason behind it. Then it was measured doing
harm: that automatic weapon alternates its two effects *with the trigger held
down*, which is precisely the case the rule froze. The gun lost its rattle and
became one long break.

### What public sources confirm, and what they do not

Everything above was measured on this pad before anyone went looking for
documentation. Afterwards three public sources were read against it. Two of
them settle questions this project had left open; none of them contradicts a
measurement made here.

**[Nielk1's `TriggerEffectGenerator`](https://gist.github.com/Nielk1/6d54cc2c00d2201ccb8c2720ad7538db)
(MIT)** is the reference decoding of the DualSense effect buffer, and it
settles the layout of every type this project touches:

| type | bytes after the type byte |
|---|---|
| `0x21` feedback | a **run** of zone bits in p[0:2], then ten 3-bit forces as `value-1` packed across p[2:6] |
| `0x25` weapon | **two** zone bits, `(1 << start) \| (1 << end)`; p[2] = `strength - 1` |
| `0x26` vibration | a run of zone bits, ten 3-bit amplitudes across p[2:6], **frequency in p[8]** |
| `0x22` bow | two zone bits; p[2] bits 0-2 `strength-1`, bits 3-5 `snapForce-1` |
| `0x23` galloping | two zone bits; p[2] bits 0-2 `secondFoot`, bits 3-5 `firstFoot`; p[3] frequency |
| `0x27` machine | two zone bits; p[2] bits 0-2 `amplitudeA`, bits 3-5 `amplitudeB`; p[3] frequency, p[4] period |
| `0x05` off | all zeros. `0x00` is not a DualSense effect type at all |

Three things follow. The `general` translation's reading of `0x25` — the two
bytes as a zone mask — was a guess when it was written and is now confirmed:
the game's `0x25 44 00 01` really does mean *resist from zone 2 to zone 6,
strength 2 of 8*. The frequency this project pulls out of `p[8]` for `0x26`
is the right byte. And the mappings for bow, galloping and machine, which
this README called guesses, are guesses only about **which pad mode suits
them** — the fields they read are the right fields.

**[openflydigi's `PROTOCOL.md`](https://github.com/mkaliaha/openflydigi/blob/main/PROTOCOL.md)
(CC0-1.0)** names the trigger-mode parameters: `matchStroke` is the trailing
byte this project always sends as 0, mode 5 is unidentified there too, and
`side = 3` ("both") is ignored by the pad, which is why effects go out one
side at a time here. It also records that Space Station's own travel sliders
stop at 192 — the pad accepts more, and 224 was measured here to engage at
252 of 255. It documents the Apex 5, not the Apex 4.

**[SDL's `SDL_hidapi_flydigi.c`](https://github.com/libsdl-org/SDL/blob/main/src/joystick/hidapi/SDL_hidapi_flydigi.c)
(zlib)** independently agrees with this project's input-report offsets, byte
for byte: sticks at 17/19/21/22, triggers at **23 and 24**, gyro at 26, 18/20
and 29/30, accelerometer at 11, 13 and 15. It identifies the Apex 4 by device
id **84**, as `legacy.py` does. It has nothing on force triggers: SDL drives
the vibration motors only, and even trigger rumble it enables just for the
Vader 4 Pro and 5 Pro.

What none of them has is a byte-level description of the Apex 4's own force
trigger. The `[5, 160, 1, applyFlag, side, mode, p1..p5]` framing, the stroke
and break laws, and the force scale are still this project's own measurements.
[ApexSenseBridge](https://github.com/ReynArts/ApexSenseBridge) (MIT) is the
one other project that claims the Apex 4; it publishes no protocol notes.

## Still open

- **The `0x25` rules rest on one game.** The span, the narrow break and the
  rattle that chooses between them were all measured in play, but in play of
  a single title. The rule is built on Sony's own use of `0x26` rather than
  on that game's byte patterns, which is the argument that it travels; it is
  still an argument. `trigger_automatic_narrow: false` and
  `trigger_weapon_span: false` are the ways out, and
  `trigger_translation: "flydigi"` drops the whole general translation.
- **`trigger_automatic_detect: "held"` is kept although it was refuted.**
  Measured in the game above, it fires on 5 breaks of 38 and the rest get
  the span, which is the worst of the three arrangements. It stays off and
  switchable only because its premise — a game re-arming its break under a
  held finger — could be true of some other title. `"both"` has not been
  played at all; on the measured traffic it behaves as `rattle` does.
- **Gyro axis signs** are settled on this machine (`-yaw,-pitch`, confirmed in
  a game, not on a test page) but they are one pad's. Check them once with
  `tools\aim-test.py` before trusting them on another.
- usbip-win2 0.9.8.1 is, by its author's own release notes, the result of an
  AI-assisted review of 100 commits "with a possibility of regression errors".
  It has behaved here; that is one machine.

## Licence

The project's own source is MIT. `vendor\libVIIPER.dll` is GPL-3.0, so **the
distribution as a whole is GPL-3.0-or-later** — the details, and why the
bundle is self-contained on purpose, are in [NOTICE.md](NOTICE.md).

## Credit

The protocol work, the calibration constants and the method are from
[flydigi-apex4-linux](https://github.com/Jackwmtr/flydigi-apex4-linux) (MIT),
which in turn vendors from [openflydigi](https://github.com/mkaliaha/openflydigi).
The DualSense path rests on [VIIPER](https://github.com/Alia5/VIIPER) by Peter
Repukat (GPL-3.0) and [usbip-win2](https://github.com/vadimgrn/usbip-win2) by
Vadym Hrynchyshyn.

No code is taken from them, but three public sources were read against this
project's measurements and are credited above: John "Nielk1" Klein's
[`TriggerEffectGenerator`](https://gist.github.com/Nielk1/6d54cc2c00d2201ccb8c2720ad7538db)
(MIT), [openflydigi](https://github.com/mkaliaha/openflydigi)'s `PROTOCOL.md`
(CC0-1.0) and [SDL](https://github.com/libsdl-org/SDL)'s Flydigi driver
(zlib). MIT, as the Linux project is.
