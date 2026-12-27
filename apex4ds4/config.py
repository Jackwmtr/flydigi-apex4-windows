# SPDX-License-Identifier: MIT
"""Settings file, so that nobody has to edit code to move a paddle.

Ported from flydigi-apex4-linux. JSON rather than TOML for the same reason as
there, and the same precedence: defaults < config file < command-line flags, so
a flag can always be used to try something out without touching the file.

The path is the Windows one: %APPDATA%\\flydigi-apex4\\config.json.
"""
import json
import os

APP = "flydigi-apex4"

DEFAULTS = {
    # Which virtual pad to present.
    #   ds5  a DualSense Edge through VIIPER. Native gyro, four real paddle
    #        buttons, adaptive triggers reported. Needs the usbip-win2 kernel
    #        driver as well as nothing else.
    #   ds4  a DualShock 4 through ViGEmBus. No paddles of its own and no
    #        adaptive triggers, but no kernel driver beyond ViGEmBus.
    "backend": "ds5",

    # ds5 only: present the Edge (054C:0DF2) rather than the ordinary
    # DualSense (054C:0CE6). The Edge is what gives the paddles somewhere real
    # to go. Set false if a game or an anti-cheat dislikes the newer pad.
    "ds5_edge": True,

    # What the four back paddles do, in physical order left to right.
    #   ds5: l4, r4, lfn, rfn  the Edge's own four extra buttons -- the two
    #                          back levers and the two function buttons
    #   either backend:
    #     tp-left, tp-right    the two halves of the touchpad as a click
    #     l3, r3               stick clicks
    #     cross/circle/square/triangle/l1/r1/l2/r2/create/options/ps/touchpad
    #     none
    # The default sends the outer two paddles to the Edge's back levers and the
    # inner two to its function buttons, so nothing doubles up an existing
    # button. On the ds4 backend this is not valid -- there are no such
    # buttons -- and the relay will say so and name the alternatives.
    "paddles": ["l4", "lfn", "rfn", "r4"],

    # Pad axes -> DS4 axes. A leading minus inverts that axis.
    # Axis names are the pad's: pitch, yaw, roll for the gyro; x, y, z for the
    # accelerometer.
    "gyro_map": "pitch,yaw,roll",
    "accel_map": "-x,z,y",

    # Output report rate, Hz. The pad streams at 1000; a DS4 reports at 250.
    "rate_hz": 250,

    # Sensor scales for the ds4 backend only, in LSB per unit. The ds5 backend
    # has no equivalent setting and wants none: the DualSense protocol fixes
    # its scales at 16.384 counts per deg/s and 835.07 per m/s2, libVIIPER
    # converts, and both figures were checked by calling it.
    #
    # UNLIKE the constants
    # in legacy.py these are NOT measurements: a real DS4 ships calibration in a
    # feature report and what ViGEmBus serves instead is undocumented. Verify
    # against whatever consumer you care about and change them here.
    #
    # 16.4 is the full-scale figure of a real ±2000 deg/s gyroscope: it puts
    # 2000 deg/s at the top of an int16. The documented figure for a CALIBRATED
    # DS4 is 1024, and that was tried first and is wrong here -- it saturates
    # the report at 32 deg/s, so a flick of the wrist pins the axis. Which says
    # ViGEmBus does not serve calibration the way a real pad does, and that the
    # consumer is reading these values raw.
    "ds4_gyro_lsb_per_deg_s": 16.4,
    "ds4_accel_lsb_per_g": 8192.0,

    # Which bit of the vendor report is which physical input, as measured by
    # tools/map-buttons.py: {"a": [9, 4], ...} meaning byte 9, bit 4. There is
    # no descriptor to fall back on -- the vendor collection declares one
    # opaque byte -- so an unmapped input simply does not work.
    "button_bits": {},

    # Seconds the physical pad may be absent before the virtual one is
    # unplugged as well, so a game is not left reading a controller nobody is
    # holding. The relay keeps running and plugs the virtual pad back in by
    # itself the moment the real one returns, which is why this can be short:
    # the cost of being wrong is a controller that reappears a second later,
    # not a session that has to be restarted. 0 keeps it plugged in forever.
    "drop_after_s": 5,

    # Seconds the pad may be absent before the relay gives up and exits
    # altogether. 0, the default, means never -- it waits for the pad as long
    # as it is running. Set it if you would rather the process ended, for
    # instance when it is started by something that will restart it.
    "exit_after_s": 0,

    # Gyro aiming done by the relay, so Steam Input does not have to do it --
    # and so the game goes on seeing a DualSense, with its adaptive triggers
    # working. With Steam Input on, the game never sees the pad at all and
    # never asks for a trigger effect: measured here, 660 rumbles and zero
    # trigger effects in one session.
    #   off    nothing; use Steam Input, or the game's own gyro if it has one
    #   stick  added to the right stick. Works everywhere, no setup, gamepad
    #          prompts stay correct. Capped by the game's own turn rate.
    #   mouse  relative mouse movement. 1:1 with the hands and no speed cap,
    #          but the game sees a mouse and a pad at once.
    "gyro_aim": "off",

    # Which button must be held for gyro aiming to act. "l2" and "r2" count
    # the analogue pull, so they work in a game that never presses the digital
    # bit. "m1".."m4" are the paddles, and any other mapped button name works.
    # "none" leaves aiming always live -- simplest, but then setting the pad
    # down moves the aim.
    "gyro_aim_button": "l2",

    # Pad axes -> screen, as "horizontal,vertical". A leading minus inverts.
    # Yaw is turning the pad left and right; pitch is tilting it up and down.
    #
    # Both signs are MEASURED, not derived. Turning the pad right produces a
    # negative yaw in the units legacy.Reading hands over, so aiming right
    # needs the minus; pitch is inverted because screen Y grows downwards.
    # The first guess here had yaw the wrong way round and a game duly aimed
    # left when the pad went right -- tools/aim-test.py says which it is in
    # five seconds, without a game to confuse the question.
    "gyro_aim_map": "-yaw,-pitch",

    # stick mode: the rotation rate, in deg/s, that deflects the stick fully.
    # Lower turns faster for the same hand movement.
    #
    # 120 was the first value here and it was too slow to aim with. The reason
    # is that aiming is a SMALL movement: an ordinary correction is 10-40
    # deg/s, and at 120 a 20 deg/s turn asked for 29% of the stick, which in a
    # game is a gentle lean. At 45 the same turn asks for 53%. 120 is a figure
    # for turning the whole body round, not for putting a crosshair on a head.
    #
    # Stick mode has a ceiling this cannot raise: the stick sets a turn RATE
    # and the game decides the rate at full deflection. Once an ordinary
    # movement already pushes the stick to the edge, lowering this further
    # only makes the aim coarser. If it is still slow at the edge, the game's
    # own look-sensitivity is the thing to raise -- or use mouse mode, which
    # has no ceiling.
    "gyro_aim_stick_deg_s": 45.0,

    # stick mode: the game's own inner deadzone on the right stick, as a
    # fraction of full travel. The gyro's output is lifted clear of it, so
    # that a small aiming movement registers at all instead of being thrown
    # away by the game. Raise it if small movements still do nothing; lower
    # it if the aim jumps as soon as the pad moves at all.
    "gyro_aim_stick_deadzone": 0.15,

    # mouse mode: mouse counts per degree of pad rotation. This is the one to
    # change if aiming feels too slow or too fast.
    "gyro_aim_mouse_sens": 20.0,

    # Rotation slower than this is treated as zero, so a resting hand does not
    # creep. The pad reads exactly 0.0 at rest, but a held hand never does.
    "gyro_aim_deadzone_deg_s": 1.5,

    # Switch gyro mode without stopping the game: hold ALL FOUR back paddles
    # and press one of these. Which mode suits a game is not knowable until
    # you are in it -- mouse aims better, stick is what a game expects -- and
    # restarting the relay to find out unplugs the controller for seconds.
    #
    # All four paddles at once is the chord because no game asks for it, so
    # nothing is lost by swallowing it. While the chord is held the paddles
    # and these buttons are NOT passed to the game, or changing mode would
    # also fire whatever they do in it.
    #
    # The same chord with D-pad UP or DOWN changes the live mode's
    # sensitivity by a step, for the same reason the mode itself is on a
    # hotkey: the right number is only findable inside a game. That one is
    # not configurable -- it is the chord plus up and down, always.
    #
    # Set to {} or false to turn the hotkeys off.
    "gyro_aim_hotkeys": {"x": "off", "a": "mouse", "b": "stick"},

    # Check at startup that HidHide is hiding the PHYSICAL pad from other
    # programs, and -- when the relay happens to be running elevated, as the
    # scheduled task does -- put right whatever is missing: allow-list this
    # interpreter, hide every interface of the pad, switch device hiding on.
    #
    # This is not cosmetic. If both pads are visible a game binds to whichever
    # it finds first, and there is no error anywhere -- just aiming that is
    # inverted or dead, or triggers that never click, depending on which one
    # it picked. Two debugging sessions here went to exactly that.
    #
    # Unelevated, it cannot change anything, so it prints what is exposed and
    # the command to fix it. Set false to say nothing at all.
    "hide_pad": True,

    # Pass the game's rumble through to the pad's motors.
    "rumble": True,

    # ds5 only: translate the game's DualSense trigger effects into the Apex
    # 4's own force-trigger command, so the triggers actually resist. The
    # translation table is Flydigi's, read out of their SDK, not guessed.
    "adaptive_triggers": True,

    # How the game's DualSense trigger effects are read.
    #
    #   general   decode the DualSense's own fields: the band of the pull from
    #             the zone mask, the strength from the force levels inside it.
    #   flydigi   only Flydigi's table, which pattern-matches the byte
    #             sequences particular games emit and falls back to a fixed
    #             guess for everything else.
    #
    # Flydigi's table does look wrong where it falls back: measured over eight
    # minutes of one game, a band across stroke 115-192 at force 2 of 8 went
    # out as "resist from 140 at strength 1" -- the position from constants in
    # the branch rather than from the mask, the strength from a raw byte of
    # the force PACKING.
    #
    # `general` is the default, which it was not for most of this project's
    # life. Flydigi's table won every earlier comparison, but it was winning
    # against a general translation with two faults of its own: it put every
    # onset early, because the stroke scale was taken to be the 0..192 of
    # Flydigi's interface rather than the measured one, and it read a
    # one-zone effect as a break, which in the test game was the car's
    # throttle. Both are fixed and measured. Judged side by side afterwards,
    # in one game: the gun and the rattle came out level, the brake and the
    # aim stopped being the same effect, and the trigger pushed back better.
    #
    # One game is thin evidence, so `flydigi` is one line away. Their table is
    # the better bet in a game they tuned for and the worse one everywhere
    # else, where everything lands on a fallback that ignores what was asked.
    "trigger_translation": "general",

    # The same choice for the LEFT trigger alone; null means "whatever
    # trigger_translation says".
    #
    # The two sides of Flydigi's table are not of the same quality. The left
    # 0x21 branch tests only whether the zone mask reaches the last two zones
    # and then hardcodes a race from 140 of 192 -- about 70% of the pull.
    # Measured here: a brake asking for all ten zones and an aim asking for the
    # top three arrived as [140, 2] and [128, 32]. On the bench those two are
    # told apart -- the first weak, the second medium -- but both start at the
    # same place, half way down the pull, which is what makes them feel alike
    # in a game. A brake is a pedal; it should resist from the first
    # millimetre, which is what the game asked for and what `general` gives,
    # because it starts the race at the first zone in the mask.
    #
    # So: "general" here with "flydigi" above keeps the good right side and
    # fixes the left. Left at null until it has been judged by feel in a game.
    "trigger_translation_left": None,

    # Multiplies every trigger force. 1.0 spreads the DualSense's eight levels
    # over 2..64 of the pad's 255, which is where the pad was measured to go
    # from light to firm -- its useful range is roughly the bottom fiftieth,
    # and 64 already resists all the way to the stop.
    #
    # It cannot build a wall: a translated force stops at triggers.FORCE_MAX,
    # under the 255 that stops the finger dead, and a wall has no shape --
    # where it began cannot be felt at all. It does not touch a break either:
    # see BREAK_FORCE.
    #
    # Only the `general` translation uses it. Flydigi's own numbers are left
    # as they are.
    "trigger_force_gain": 1.0,

    # What a WIDE "weapon" (0x25) effect becomes. A narrow one is always a
    # break.
    #
    #   recoil  Flydigi's choice: mode 3, resistance that gives way once.
    #           Right for a gun, and measured here, 0x25 IS the gun.
    #   race    plain resistance from the start of the band, no break. For a
    #           game that drives a throttle or a brake with the effect.
    "trigger_weapon_mode": "recoil",

    # Send a one- or two-zone "feedback" (0x21) effect as a break instead of
    # what Flydigi's fallback makes of it, which is race [1, 1] -- light even
    # resistance from the start of the pull.
    #
    # Off by default, and a guess about the GAME rather than about the pad: a
    # notch is a trigger's break point in one game and the car's throttle in
    # the next. Measured here, it was the throttle, where a break is wrong.
    # A wide band is never touched.
    #
    # Which effect a game uses for what cannot be read off its traffic: the
    # pad holds the last effect until the game replaces it, so the only way
    # to tell is to watch what a trigger is holding at the moment it is
    # pulled. Turn `verbose` on and look for the PULL lines in the log.
    "trigger_narrow_break": False,

    # `general` only. Start a one- or two-zone "feedback" (0x21) effect at the
    # beginning of the pull instead of where the game put it.
    #
    # This is Flydigi's own reading of a notch -- their right-side fallback is
    # race [1, 1] -- and in one game it was judged better than the game's. The
    # car's throttle there asks for zone 7 alone, which honestly translated is
    # nothing at all until two thirds of the way down; from the beginning it
    # drives better. Only the position is overridden, the force stays.
    #
    # A guess about the GAME, like the two settings above, but on by default:
    # it is the one reading of a notch that has been judged better than the
    # alternative on hardware, and it is also what Flydigi do. Turn it off to
    # follow the game exactly. If trigger_narrow_break is on as well, the
    # break wins.
    "trigger_narrow_from_start": True,

    # `general` only. A DualSense "weapon" (0x25) names two zones, the start
    # and the end of a band. On, the pad is given both: resistance from the
    # start zone, giving way at the end one. Off, the break goes at the START
    # zone and the end is ignored, which is what this project did until the
    # band was measured.
    #
    # Measured on the pad, against one game's request for zones 2-6:
    #
    #   on    recoil [78, 194, 68]   resists from 21%, gives way at 60%
    #   off   recoil [36,  60, 68]   resists from  0%, gives way at 20%
    #
    # On by default: in a direct A/B on the bench the span was preferred, and
    # it is also what the game actually asked for.
    #
    # There is a reason to doubt it for AUTOMATIC weapons, and it is not
    # settled. A pistol fires from a released trigger, so the band is crossed
    # once, cleanly. An automatic holds the trigger down and re-arms its 0x25
    # several times a second, which puts a fresh band under a finger that is
    # already sitting inside it; the span covers 21-60% of the pull, where a
    # firing finger tends to be, and the narrow one does not. If an automatic
    # reads as mushy or slow to respond, turn this off and compare.
    "trigger_weapon_span": True,

    # `general` only, and only while trigger_weapon_span is on. Give the span
    # to a PISTOL and the narrow break to an AUTOMATIC, instead of one or the
    # other to both.
    #
    # The two want opposite things, and it is measured rather than argued. A
    # pistol fires from a released trigger: it crosses the band once and the
    # span was preferred by feel. An automatic holds the trigger down and
    # re-arms its 0x25 several times a second, so the band lands under a
    # finger that is already inside it. Over real fire, with the span on, the
    # trigger was bottomed out 54% of the time and the median pull sat at
    # 91%; with it off, 32% and 74%. The left trigger did not move between
    # the two captures, which is the control. "Автомат плотнее" without it.
    #
    # A game sends the same 0x25 for both weapons, so the effect itself
    # cannot say which is in hand. The rattle beside it can: an automatic
    # interleaves 0x26 with its 0x25 every 3-5 seconds, a pistol never sends
    # one. So a 0x25 within AUTOMATIC_WINDOW_S of a rattle on the same side
    # is taken for an automatic.
    #
    # The first break of a burst arrives before the burst's first rattle and
    # so gets the span; the next one corrects it. Six of eight automatic
    # breaks in the measured capture were caught.
    #
    # A guess about GAMES, like trigger_narrow_break and
    # trigger_narrow_from_start. Turn it off to give every 0x25 the span.
    "trigger_automatic_narrow": True,

    # HOW an automatic is recognised, when the setting above is on. The two
    # signals look at different things and fail differently.
    #
    #   rattle  Ask the GAME. A 0x25 within six seconds of a 0x26 on the
    #           same side is a burst. Measured and played: ten of thirteen
    #           breaks classified as intended. It keys on Sony's own
    #           machine-gun effect rather than on one title's byte patterns,
    #           but it still assumes the game sends one. Its standing miss
    #           is the FIRST break of a burst, which arrives before that
    #           burst's first rattle.
    #
    #   held    Ask the FINGER, and assume nothing about the game: a break
    #           arriving on a trigger that is already down is a re-arm
    #           during sustained fire. TRIED AND REFUTED in the one game
    #           measured, which does not re-arm under a held finger -- it
    #           sends the rattle as the trigger goes down and the break as
    #           it comes back up, so 30 of its 38 breaks arrived at 0-1% of
    #           the pull. The detector fired 5 times, the rest got the span,
    #           and the result was the worst measured: 71% of firing time
    #           bottomed out against 32% under `rattle`. Kept because that
    #           is one game's habit; do not make it a default without a
    #           capture showing breaks on a held trigger.
    #
    #   both    Either signal is enough: `rattle` plus whatever `held` adds.
    #
    # Turn `verbose` on and read the "trigger at NN%" on each effect line to
    # see what the finger was doing when a break arrived; that is the
    # evidence `held` stands on.
    "trigger_automatic_detect": "rattle",

    # Multiplies the strength of LEFT trigger effects only, whatever the
    # translation produced. A trim, not a fix: measured on the pad, Flydigi's
    # left strengths ARE told apart from one another -- 2 reads weak and 32
    # medium from the same start -- so the states do not feel alike because
    # they are too quiet. They feel alike because of the start they share,
    # which is what trigger_translation_left is for.
    #
    # Raise it in small steps, and below 1.0 is as useful as above: the pad's
    # whole useful range is small, 64 of 255 already resists to the stop.
    "trigger_left_gain": 1.0,

    # How long a trigger effect must hold before a parameter change within the
    # same mode is sent on. Each change freezes the pad's sticks for ~50 ms,
    # which is why this exists at all; a game that ramps an effect continuously
    # would otherwise make the sticks stutter. Lower is more faithful and more
    # stutter. A change of MODE is never delayed by this.
    "trigger_param_interval_s": 0.5,

    # Log every output report from the game, and every rumble level sent on.
    "verbose": False,

    # Mirror everything the relay prints into a file, because started as a
    # scheduled task it has no console and its output would go nowhere -- as
    # it did the morning the task exited at logon with the pad switched off
    # and left nothing behind but an exit code.
    #
    #   true    %APPDATA%\flydigi-apex4\relay.log
    #   "path"  that file instead
    #   false   do not log
    #
    # The previous run is kept beside it as relay.log.1, and the file stops
    # growing past 8 MB.
    "log_file": True,
}


def directory():
    base = os.environ.get("APPDATA")
    if not base:
        base = os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(base, APP)


def path(explicit=None):
    if explicit:
        return os.path.expanduser(explicit)
    return os.path.join(directory(), "config.json")


def load(explicit=None):
    """Defaults merged with the config file. Returns (settings, source)."""
    settings = dict(DEFAULTS)
    target = path(explicit)
    try:
        # utf-8-sig, not utf-8: Notepad and PowerShell's Set-Content both put a
        # byte-order mark at the front of a file they write, and json.load
        # refuses it. Anyone editing this file by hand on Windows will hit that
        # sooner or later, so tolerate the mark rather than explain it.
        with open(target, encoding="utf-8-sig") as handle:
            stored = json.load(handle)
    except FileNotFoundError:
        return settings, None
    except ValueError as exc:
        # A broken file is worth complaining about rather than silently falling
        # back: someone edited it and expects the edit to matter.
        raise SystemExit("%s: %s" % (target, exc))
    if not isinstance(stored, dict):
        raise SystemExit("%s: expected an object at the top level" % target)
    unknown = sorted(set(stored) - set(DEFAULTS))
    if unknown:
        print("%s: ignoring unknown key(s): %s" % (target, ", ".join(unknown)))
    settings.update({k: v for k, v in stored.items() if k in DEFAULTS})
    return settings, target


def save(settings, explicit=None):
    """Write settings out, creating the directory if need be."""
    target = path(explicit)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    keep = {k: v for k, v in settings.items() if k in DEFAULTS}
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(keep, handle, indent=2)
        handle.write("\n")
    return target


def write_default(explicit=None, force=False):
    """Write a config of defaults, without clobbering an existing one."""
    target = path(explicit)
    if os.path.exists(target) and not force:
        return target, False
    save(DEFAULTS, explicit)
    return target, True


def parse_axis_map(text, names):
    """"pitch,-yaw,roll" -> [(index, sign), ...] against `names`."""
    out = []
    for field in str(text).split(","):
        field = field.strip().lower()
        if not field:
            continue
        sign = 1
        if field.startswith("-"):
            sign, field = -1, field[1:]
        elif field.startswith("+"):
            field = field[1:]
        if field not in names:
            raise SystemExit("unknown axis %r (expected one of %s)"
                             % (field, ", ".join(names)))
        out.append((names.index(field), sign))
    if len(out) != 3:
        raise SystemExit("an axis map needs exactly three axes, got %d" % len(out))
    return out
