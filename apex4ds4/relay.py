# SPDX-License-Identifier: MIT
"""The relay: Apex 4 in, virtual PlayStation pad out.

Two backends answer to the same calls, and the relay does not know which one it
is holding. `viiper` presents a real DualSense Edge and is the better one --
native gyro, four genuine paddle buttons, adaptive triggers -- at the cost of
the usbip-win2 kernel driver. `vigem` presents a DualShock 4 and needs only
ViGEmBus, so it stays as the fallback for a machine where that driver is
unwelcome. Everything below this paragraph is the same either way.

One input, which is where this departs from the Linux original. There, buttons
and sticks come from the pad's ordinary gamepad node because the kernel decodes
it from a self-describing descriptor, and only the IMU needs the vendor
interface. On Windows that node is SILENT -- twenty-five seconds of button
mashing produced zero reports from it while the vendor interface streamed
throughout -- so everything comes out of vendor report 0x04: buttons, sticks,
analogue triggers, the paddles, Home and the IMU alike.

That costs the descriptor, and with it the guarantee that the button order is
read rather than guessed. It is bought back by measuring: tools/map-buttons.py
asks for each input and records its bit, and the result lives in the config.

It gains something too. Every input now arrives in the same frame at the same
instant, 1000 times a second, so buttons and gyro cannot disagree about when
something happened.
"""
import os
import threading
import time

from . import aim as aim_mod, config, hidhide, legacy, triggers as triggers_mod
from . import vigem, viiper

GYRO_AXES = ("pitch", "yaw", "roll")
ACCEL_AXES = ("x", "y", "z")

BACKENDS = ("ds5", "ds4")

# How often to retry plugging the virtual pad in after a failed attempt.
# Long enough that a driver which needs a moment gets one, short enough that
# nobody notices the controller was late.
PAD_RETRY_S = 2.0

# The buzz that confirms a gyro-mode hotkey. Short and weak: it is a receipt,
# not an effect, and it has to be distinguishable from a game's own rumble.
HOTKEY_PULSE_S = 0.18
HOTKEY_PULSE_LEVEL = 90

# The pad's own input names, as tools/map-buttons.py asks for them, against the
# PlayStation button each one drives. The letters land on the shapes by
# POSITION, not by letter: this is an Xbox-layout pad, so its A is the bottom
# button and the bottom button is Cross.
INPUT_TO_BUTTON = {
    "a": "cross", "b": "circle", "x": "square", "y": "triangle",
    "l1": "l1", "r1": "r1", "l2": "l2", "r2": "r2",
    "select": "create", "start": "options", "l3": "l3", "r3": "r3",
}

PADDLE_TOUCH = ("tp-left", "tp-right")
TOUCHPAD_W, TOUCHPAD_H = 1920, 943

# Sticks rest one step below the arithmetic middle of their range -- 127 out of
# 0..255, measured both on Linux and here.
STICK_LOW, STICK_HIGH = 0, 255


def scale_stick(value, low=STICK_LOW, high=STICK_HIGH):
    """An axis to 0..255 with the neutral landing exactly on 0x80.

    The two halves are scaled separately, around the range's floored midpoint
    rather than its arithmetic centre, because that is where this pad actually
    rests. A single linear map puts the centre half a step off, which is
    invisible on a test page and a slow drift in a game with a dead zone.
    """
    if high <= low:
        return 128
    mid = (low + high) // 2
    if value >= mid:
        out = 128 + (value - mid) * 127.0 / max(high - mid, 1e-9)
    else:
        out = 128 - (mid - value) * 128.0 / max(mid - low, 1e-9)
    return max(0, min(255, int(round(out))))


# How long the pad is left alone after a trigger command. See PadWriter.run.
QUIET_AFTER_TRIGGER_S = 0.06


class PadWriter(threading.Thread):
    """Writes to the pad from a thread of its own, newest packet per key.

    A driver callback must return promptly and a HID write can block for
    milliseconds. Queueing every packet would also let a game that rumbles in
    a tight loop build a backlog that plays out after it has stopped, so the
    queue holds one packet per key and a newer one replaces it.

    Keys keep the channels apart: rumble cannot starve a trigger effect, and a
    stale rumble level cannot overwrite a fresh one.
    """

    def __init__(self, device, verbose=False):
        super().__init__(daemon=True)
        self.device = device
        self.verbose = verbose
        self._pending = {}
        self._last_level = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def submit(self, key, packet):
        """Queue a packet; replaces anything still pending under that key."""
        with self._lock:
            self._pending[key] = packet
        self._wake.set()

    def set_level(self, large, small):
        with self._lock:
            if (large, small) == self._last_level:
                return
            self._last_level = (large, small)
            self._pending["rumble"] = legacy.haptic_packet(large, small)
        self._wake.set()
        if self.verbose:
            print("rumble -> pad: large=%d small=%d" % (large, small))

    def replace_device(self, device):
        with self._lock:
            self.device = device
            self._last_level = None

    def discard(self):
        """Forget pending writes -- the pad they were meant for is gone."""
        with self._lock:
            self._pending.clear()

    def run(self):
        while not self._stop.is_set():
            self._wake.wait(0.2)
            self._wake.clear()
            while True:
                with self._lock:
                    device = self.device
                    if not self._pending or device is None:
                        break
                    key, packet = self._pending.popitem()
                try:
                    device.write(packet)
                except OSError as exc:
                    if self.verbose:
                        print("%s write failed: %s" % (key, exc))
                    break
                # A trigger command takes the pad ~50 ms to digest, the same
                # 50 ms that shows as frozen sticks. Anything written inside
                # that window lands on top of it -- measured, the two sides
                # came out crossed -- and rumble goes down the same channel,
                # so the quiet has to be kept here, by the thread that owns
                # the channel, and not by the caller.
                if key.startswith("trigger-"):
                    time.sleep(QUIET_AFTER_TRIGGER_S)

    def silence(self):
        """Stop the motors, synchronously, whatever is queued."""
        with self._lock:
            device = self.device
            self._pending.pop("rumble", None)
        if device is not None:
            try:
                device.write(legacy.haptic_packet(0, 0))
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        self._wake.set()


class Relay:
    def __init__(self, settings):
        self.settings = settings
        self.verbose = bool(settings.get("verbose"))
        self.rate = max(1, int(settings.get("rate_hz", 250)))
        self.gyro_map = config.parse_axis_map(settings["gyro_map"], GYRO_AXES)
        self.accel_map = config.parse_axis_map(settings["accel_map"], ACCEL_AXES)

        bits = {name: tuple(where) for name, where
                in (settings.get("button_bits") or {}).items()}
        self.bits = dict(legacy.DEFAULT_BUTTON_BITS)
        self.bits.update(legacy.DPAD_BITS)
        self.bits.update(bits)
        self.measured = bool(bits)

        self.backend = str(settings.get("backend", "ds5")).lower()
        if self.backend not in BACKENDS:
            raise SystemExit("unknown backend %r (expected one of %s)"
                             % (self.backend, ", ".join(BACKENDS)))
        self.pad_class = (viiper.VirtualDS5 if self.backend == "ds5"
                          else vigem.VirtualDS4)

        # A paddle target the chosen backend cannot do is a warning, not a
        # stop. The ds4 backend exists to be fallen back to -- if usbip is
        # broken and the config still says "l4", the right outcome is a
        # working pad minus one paddle, loudly, not no pad at all.
        targets = self.pad_class.PADDLE_TARGETS
        self.paddles = []
        for target in (settings.get("paddles") or []):
            if target in targets:
                self.paddles.append(target)
                continue
            if target in viiper.VirtualDS5.PADDLE_TARGETS:
                print("paddle target %r needs the ds5 backend; disabling that "
                      "paddle" % target)
            else:
                raise SystemExit("unknown paddle target %r (expected one of %s)"
                                 % (target, ", ".join(targets)))
            self.paddles.append("none")
        # A paddle mapped by name uses whichever bit the mapper found for it.
        self.paddle_bits = [self.bits.get(name) for name
                            in ("m1", "m2", "m3", "m4")]

        self.aim = aim_mod.GyroAim(settings)
        self.gyro_hotkeys = self._read_hotkeys(settings)

        self.vendor = None
        self.pad = None
        self.pad_name = "pad"
        self.writer = None
        self.triggers = None
        self._trigger_state = None
        self._left_motor = 0
        self._right_motor = 0
        self._touch_counter = 0
        self._last_attempt = 0.0
        self._last_pad_attempt = 0.0
        self._chord_mode = None
        self._chord_nudge = [0, 0]
        self._interrupted = False
        self._pulling = {}
        self._hold = {}
        self._pulse_until = 0.0
        self.last_seen = time.monotonic()

    def _read_hotkeys(self, settings):
        """Validate the mode hotkeys, dropping any the pad cannot report.

        A hotkey naming an input the button mapper never measured would be
        silently dead, which is worse than being told: the chord would simply
        never fire and the cause would not be guessable from inside a game.
        """
        raw = settings.get("gyro_aim_hotkeys") or {}
        if not isinstance(raw, dict):
            raise SystemExit("gyro_aim_hotkeys must be a mapping of button "
                             "name to mode, or false")
        out = {}
        for name, mode in raw.items():
            name, mode = str(name).lower(), str(mode).lower()
            if mode not in aim_mod.MODES:
                raise SystemExit("gyro_aim_hotkeys: unknown mode %r for %r "
                                 "(expected one of %s)"
                                 % (mode, name, ", ".join(aim_mod.MODES)))
            if self.bits.get(name) is None:
                print("gyro hotkey %r has no measured bit; run "
                      "tools/map-buttons.py. That hotkey is off." % name)
                continue
            out[name] = mode
        return out

    @staticmethod
    def _hide_command():
        """The exact line that fixes the hiding, with this checkout's path."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return ('powershell -ExecutionPolicy Bypass -File "%s" -Hide'
                % os.path.join(root, "install.ps1"))

    # -- input --------------------------------------------------------------

    def open_pad(self):
        """Re-open the vendor collection, but not on every loop iteration."""
        now = time.monotonic()
        if now - self._last_attempt < 1.0:
            return False
        self._last_attempt = now
        self.vendor = legacy.find_vendor_device()
        if self.vendor is not None:
            self.last_seen = now
            if self.writer is not None:
                self.writer.replace_device(self.vendor)
            # Whatever was sent to the old handle went nowhere, and a pad that
            # slept may or may not have kept its effect -- both were seen.
            if self.triggers is not None:
                self.triggers.reopened()
            if self.verbose:
                print("vendor collection opened")
            return True
        return False

    def latest_reading(self):
        """Drain the 1000 Hz stream, keeping only the newest input frame."""
        if self.vendor is None:
            return None
        newest = None
        try:
            while True:
                data = self.vendor.read(0)
                if not data:
                    break
                if legacy.is_input(data) and legacy.command_echo(data) is None:
                    newest = legacy.Reading(data)
        except OSError:
            if self.verbose:
                print("vendor read failed; the pad has probably gone")
            try:
                self.vendor.close()
            except OSError:
                pass
            self.vendor = None
            return None
        if newest is not None:
            self.last_seen = time.monotonic()
        return newest

    # -- assembly -----------------------------------------------------------

    def _aim_held(self, reading):
        """Is the gyro-aim button down? "none" means aiming is always live."""
        button = self.aim.button
        if button in ("none", ""):
            return True
        # A trigger is analogue here, so a pull counts even in a game that
        # never presses the digital bit.
        if button == "l2":
            return reading.l2 >= aim_mod.TRIGGER_HELD or bool(
                reading.down(self.bits.get("l2")))
        if button == "r2":
            return reading.r2 >= aim_mod.TRIGGER_HELD or bool(
                reading.down(self.bits.get("r2")))
        return bool(reading.down(self.bits.get(button)))

    def _gyro_hotkey(self, reading):
        """All four paddles plus a face button change the gyro mode in place.

        Returns True while the chord is held, so that the caller can swallow
        the buttons making it up. Which mode a game wants cannot be known
        until you are in the game, and restarting the relay to change it
        takes the controller away for several seconds -- see the note about
        VIIPER's bus cleanup -- so this has to work without a restart.
        """
        if not self.gyro_hotkeys:
            return False
        if not all(reading.paddles):
            # Let go: the next press of the same button switches again.
            self._chord_mode = None
            self._chord_nudge = [0, 0]
            return False
        for name, mode in self.gyro_hotkeys.items():
            if not reading.down(self.bits.get(name)):
                continue
            if self._chord_mode != mode:
                self._chord_mode = mode
                if self.aim.set_mode(mode):
                    print("gyro aiming -> %s" % self.aim.describe())
                    # Buzz, because the console is not visible from a game
                    # and otherwise there is no way to tell it registered.
                    self._pulse_until = time.monotonic() + HOTKEY_PULSE_S
            break
        self._chord_dpad(reading)
        return True

    def _chord_dpad(self, reading):
        """The D-pad, inside the chord, retunes the live mode.

        Up and down are sensitivity; left and right are the deadzone lift,
        which is the other reason aiming can feel slow and is a different
        fault entirely -- too little lift is a dead patch around centre, not
        a slow aim, and turning the sensitivity up to escape it only makes
        the aim coarse while leaving the dead patch exactly where it was.

        One step per press rather than a repeat while held: a repeat means
        the number depends on how long a thumb stayed down, which is no way
        to land on a setting. A press that would go past the limit does not
        buzz, so the end of the range can be felt.
        """
        axis = [self._pressed_axis(reading, "up", "down"),
                self._pressed_axis(reading, "right", "left")]
        if axis == self._chord_nudge:
            return
        self._chord_nudge = axis
        changed = None
        if axis[0]:
            changed = self.aim.nudge(axis[0])
        elif axis[1]:
            changed = self.aim.nudge_floor(axis[1])
        if changed is None:
            return
        print("gyro tuning -> %s" % changed)
        self._pulse_until = time.monotonic() + HOTKEY_PULSE_S

    def _pressed_axis(self, reading, plus, minus):
        """+1, -1 or 0 for a pair of D-pad directions; both down is 0."""
        up = bool(reading.down(self.bits.get(plus)))
        down = bool(reading.down(self.bits.get(minus)))
        return 1 if up and not down else (-1 if down and not up else 0)

    # A pull is counted once it passes PULL_MARK and not again until it has
    # come back under PULL_CLEAR, so one press is one line in the log however
    # the finger wobbles on the way down.
    PULL_MARK, PULL_CLEAR = 140, 40

    # A hold shorter than this is a tap, and its spread says nothing.
    HOLD_MIN_FRAMES = 30

    def _hold_report(self, side, bins, frames, seconds):
        """Where the finger actually sat, in the DualSense's own ten zones.

        A PULL line says what was on the trigger when it went down; it says
        nothing about where the finger RIDES while it is held, which is the
        question an automatic weapon raises -- its effects are re-armed
        several times a second under a finger that never comes back up.

        Reported in zones, not counts, because that is the unit a game asks
        in: an effect spanning zones 2-6 is resistance over the same stretch
        this line measures.
        """
        zones = [0] * 10
        for value, count in enumerate(bins):
            zones[min(9, value * 10 // 256)] += count

        def percentile(fraction):
            target, seen = frames * fraction, 0
            for value, count in enumerate(bins):
                seen += count
                if seen >= target:
                    return value
            return 255

        spread = " ".join("%d:%d" % (z, round(100.0 * n / frames))
                          for z, n in enumerate(zones) if n)
        low, mid, high = (percentile(0.1), percentile(0.5), percentile(0.9))
        print("HOLD %s %.1fs, %d frames, median %d (%d%%), 10-90%% %d-%d "
              "(%d-%d%%), zone time%%: %s"
              % (side, seconds, frames, mid, round(mid / 2.55), low, high,
                 round(low / 2.55), round(high / 2.55), spread))

    def _note_pulls(self, reading):
        """Feed the trigger relay the live pull, and log each hold.

        The pull itself goes through whatever the verbosity: the `held`
        detector decides which break a weapon effect becomes, so a relay
        that only knew the axis in verbose mode would behave differently
        when watched. Only the logging below is verbose-only.
        """
        if self.triggers is None:
            return
        self.triggers.note_axis("left", reading.l2)
        self.triggers.note_axis("right", reading.r2)
        if not self.verbose:
            return
        now = time.monotonic()
        for side, value in (("left", reading.l2), ("right", reading.r2)):
            if value >= self.PULL_MARK and not self._pulling.get(side):
                self._pulling[side] = True
                self.triggers.note_pull(side, value)
            elif value <= self.PULL_CLEAR:
                self._pulling[side] = False
            held = self._hold.get(side)
            if value > self.PULL_CLEAR:
                if held is None:
                    held = self._hold[side] = {"bins": [0] * 256,
                                               "n": 0, "t0": now}
                held["bins"][value] += 1
                held["n"] += 1
            elif held is not None:
                del self._hold[side]
                if held["n"] >= self.HOLD_MIN_FRAMES:
                    self._hold_report(side, held["bins"], held["n"],
                                      now - held["t0"])

    def apply(self, reading):
        """Turn one decoded frame into the outgoing report."""
        pad = self.pad
        pressed = set()
        touch = None
        chord = self._gyro_hotkey(reading)
        self._pump_pulse()
        self._note_pulls(reading)

        for name, button in INPUT_TO_BUTTON.items():
            if chord and name in self.gyro_hotkeys:
                continue
            if reading.down(self.bits.get(name)):
                pressed.add(button)
        # The analogue pull counts as the button too, so a game that only
        # watches the digital bit still sees a trigger that is held.
        if reading.l2:
            pressed.add("l2")
        if reading.r2:
            pressed.add("r2")
        if reading.home or reading.down(self.bits.get("home")):
            pressed.add("ps")

        for index, target in enumerate(self.paddles[:4]):
            if chord or target == "none" \
                    or not reading.down(self.paddle_bits[index]):
                continue
            if target == "tp-left":
                touch = (TOUCHPAD_W // 4, TOUCHPAD_H // 2)
                pressed.add("touchpad")
            elif target == "tp-right":
                touch = (TOUCHPAD_W * 3 // 4, TOUCHPAD_H // 2)
                pressed.add("touchpad")
            else:
                pressed.add(target)

        pad.set_pressed(pressed)
        # The whole D-pad is the chord's tuning keys, so none of it reaches
        # the game while the chord is held.
        pad.set_dpad(*(False if chord else reading.down(self.bits.get(name))
                       for name in ("up", "right", "down", "left")))

        right_x = scale_stick(reading.right_stick[0])
        right_y = scale_stick(reading.right_stick[1])
        if self.aim.enabled:
            # Gyro aiming folds in here, after the physical stick, so the two
            # add up rather than one replacing the other.
            right_x, right_y = self.aim.apply(
                reading, self._aim_held(reading), right_x, right_y)

        pad.set_sticks(scale_stick(reading.left_stick[0]),
                       scale_stick(reading.left_stick[1]),
                       right_x, right_y)
        pad.set_triggers(reading.l2, reading.r2)
        pad.set_motion(
            tuple(reading.gyro_deg_s[i] * sign for i, sign in self.gyro_map),
            tuple(reading.accel_g[i] * sign for i, sign in self.accel_map))
        pad.set_touch(touch)

    # -- the virtual pad comes and goes with the real one -------------------

    def create_pad(self):
        """Plug the virtual controller in."""
        if self.backend == "ds5":
            edge = bool(self.settings.get("ds5_edge", True))
            self.pad = viiper.VirtualDS5(edge=edge, verbose=self.verbose)
            self.pad_name = "DualSense Edge" if edge else "DualSense"
        else:
            self.pad = vigem.VirtualDS4(
                gyro_scale=float(self.settings["ds4_gyro_lsb_per_deg_s"]),
                accel_scale=float(self.settings["ds4_accel_lsb_per_g"]))
            self.pad_name = "DualShock 4"
        self.pad.on_rumble = self._on_rumble
        self._trigger_state = None
        # A fresh virtual pad has no trigger effects, so the physical one must
        # not be left holding the last session's.
        if self.triggers is not None:
            self.triggers.reset(self.vendor)

    def remove_pad(self):
        """Unplug the virtual controller, leaving the relay running."""
        if self.pad is None:
            return
        if self.triggers is not None:
            self.triggers.reset(self.vendor)
        if self.writer is not None:
            self.writer.discard()
        self.pad.close()
        self.pad = None

    # -- lifetime -----------------------------------------------------------

    def _on_rumble(self, large, small, colour):
        # Flydigi's table reuses the last left motor level for one left-trigger
        # effect, so it has to be remembered even when rumble is turned off.
        self._left_motor = large
        self._right_motor = small
        if self._pulse_until:
            # A hotkey receipt is being buzzed; _pump_pulse will hand the
            # game's own level back when it is done.
            return
        if self.writer is not None and self.settings.get("rumble", True):
            self.writer.set_level(large, small)

    def _pump_pulse(self):
        """Run the hotkey buzz, then give the game its rumble back."""
        if not self._pulse_until or self.writer is None:
            return
        if time.monotonic() < self._pulse_until:
            self.writer.set_level(HOTKEY_PULSE_LEVEL, HOTKEY_PULSE_LEVEL)
            return
        self._pulse_until = 0.0
        if self.settings.get("rumble", True):
            self.writer.set_level(self._left_motor, self._right_motor)
        else:
            self.writer.set_level(0, 0)

    def _poll_triggers(self):
        """Pick up whatever the game last asked the triggers to do.

        The DS5 backend's output callback runs on one of libVIIPER's own
        threads and only parks the effects in an attribute; the work of
        translating and sending them belongs here, in the relay's own loop.
        """
        state = self.pad.trigger_state
        if state is None or state == self._trigger_state:
            return
        self._trigger_state = state
        flags, left, right = state
        # Only a side the host actually meant to change. Every output report
        # carries both trigger blocks, so a report that is only setting the
        # lightbar shows mode 0 on both -- and mode 0 means "no effect". Acting
        # on that would cancel the game's effect whenever anything else moved.
        effects = []
        if flags & viiper.DS_OUTPUT_UPDATE1_TRIGGER_L2:
            effects.append(triggers_mod.TriggerEffect("left", left[0], left[1]))
        if flags & viiper.DS_OUTPUT_UPDATE1_TRIGGER_R2:
            effects.append(triggers_mod.TriggerEffect("right", right[0],
                                                      right[1]))
        if effects:
            self.triggers.handle(effects, self._left_motor)

    def await_pad(self):
        """Wait for the pad to appear. False only if we gave up or were told to.

        The relay used to check once and exit, which is wrong for something
        started at logon: measured here, the scheduled task fired at 00:01:42
        with the pad switched off, exited 1, used up its three retries inside
        three minutes and was still not running two hours later when the pad
        had been on for most of them. Waiting costs nothing -- the loop is
        asleep -- and it removes the whole class of "it did not start".

        `exit_after_s` still has the final word for anyone who would rather
        the process ended; 0, the default, waits as long as it is running.
        """
        # Every look at the hardware is inside the try, the first one too:
        # Ctrl+C during that one call used to escape as a traceback.
        try:
            if self.open_pad():
                return True
            print("no Apex 4 found (%04x:%04x). Is it on, and is anything "
                  "hiding it?" % (legacy.VENDOR_ID, legacy.PRODUCT_ID))
            exit_after = float(self.settings.get("exit_after_s", 0) or 0)
            print("waiting for it%s. Ctrl+C to stop."
                  % ("" if not exit_after else
                     " for up to %.0f s" % exit_after))
            started = time.monotonic()
            while not self.open_pad():
                if exit_after and time.monotonic() - started > exit_after:
                    print("still no pad after %.0f s; stopping" % exit_after)
                    return False
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("\nstopped while waiting for the pad")
            self._interrupted = True
            return False
        print("pad found after %.0f s" % (time.monotonic() - started))
        return True

    def run(self):
        if not self.await_pad():
            # Ctrl+C is not a failure. The difference matters to whatever
            # started this: a scheduled task retries a non-zero exit.
            return 0 if self._interrupted else 1
        # Before the virtual pad exists, so the message is about the physical
        # one and cannot be read as being about the pad just created.
        if self.settings.get("hide_pad", True):
            for line in hidhide.enforce(legacy.VENDOR_ID, legacy.PRODUCT_ID,
                                        script_hint=self._hide_command()):
                print(line)

        if not self.measured:
            print("WARNING: no measured button map in the config, so only the")
            print("         D-pad, triggers, stick clicks and Home will work.")
            print("         Run: py -3 tools\\map-buttons.py")

        self.writer = PadWriter(self.vendor, self.verbose)
        self.writer.start()

        if self.backend == "ds5" and self.settings.get("adaptive_triggers", True):
            how = str(self.settings.get("trigger_translation",
                                        "general")).lower()
            if how not in ("general", "flydigi"):
                raise SystemExit("unknown trigger_translation %r (expected "
                                 "general or flydigi)" % how)
            # None, the default, means "the same as the right side".
            how_left = self.settings.get("trigger_translation_left")
            if how_left is not None:
                how_left = str(how_left).lower()
                if how_left not in ("general", "flydigi"):
                    raise SystemExit("unknown trigger_translation_left %r "
                                     "(expected general or flydigi)" % how_left)
            weapon = str(self.settings.get("trigger_weapon_mode",
                                           "recoil")).lower()
            if weapon not in ("recoil", "race"):
                raise SystemExit("unknown trigger_weapon_mode %r (expected "
                                 "recoil or race)" % weapon)
            detect = str(self.settings.get("trigger_automatic_detect",
                                           "rattle")).lower()
            if detect not in ("rattle", "held", "both"):
                raise SystemExit("unknown trigger_automatic_detect %r "
                                 "(expected rattle, held or both)" % detect)
            self.triggers = triggers_mod.TriggerRelay(
                verbose=self.verbose, writer=self.writer,
                general=(how == "general"),
                general_left=(None if how_left is None
                              else how_left == "general"),
                force_gain=float(self.settings.get("trigger_force_gain", 1.0)),
                weapon_mode=(legacy.TRIGGER_MODE_RACE if weapon == "race"
                             else legacy.TRIGGER_MODE_RECOIL),
                narrow_break=bool(self.settings.get("trigger_narrow_break",
                                                    False)),
                narrow_from_start=bool(self.settings.get(
                    "trigger_narrow_from_start", True)),
                weapon_span=bool(self.settings.get("trigger_weapon_span",
                                                   True)),
                automatic_narrow=bool(self.settings.get(
                    "trigger_automatic_narrow", True)),
                automatic_detect=detect,
                left_gain=float(self.settings.get("trigger_left_gain", 1.0)),
                param_interval=float(self.settings.get(
                    "trigger_param_interval_s",
                    triggers_mod.PARAM_INTERVAL_S)))

        self.create_pad()
        print("virtual %s is up at %d Hz. Ctrl+C to stop."
              % (self.pad_name, self.rate))
        if self.triggers is not None:
            def name(on):
                return "general" if on else "Flydigi's table"

            if self.triggers.general_left == self.triggers.general:
                print("adaptive triggers: on, %s translation"
                      % name(self.triggers.general))
            else:
                print("adaptive triggers: on, %s on the right, %s on the left"
                      % (name(self.triggers.general),
                         name(self.triggers.general_left)))
        print("gyro aiming: %s" % self.aim.describe())
        if self.aim.enabled:
            print("             Steam Input is not needed for gyro now -- "
                  "leave it off\n             so the game keeps seeing a "
                  "DualSense and its triggers work.")
        if self.gyro_hotkeys:
            print("gyro hotkeys: hold ALL FOUR back paddles, then %s"
                  % ", ".join("%s = %s" % (name.upper(), mode)
                              for name, mode in self.gyro_hotkeys.items()))
            print("              same chord + D-pad UP/DOWN: sensitivity "
                  "of the live mode")
            print("              same chord + D-pad LEFT/RIGHT: stick "
                  "deadzone lift")
            print("              the pad buzzes once when anything changes")

        period = 1.0 / self.rate
        started = time.monotonic()
        next_tick = started
        drop_after = float(self.settings.get("drop_after_s", 5) or 0)
        exit_after = float(self.settings.get("exit_after_s", 0) or 0)
        frames = 0
        try:
            while True:
                reading = self.latest_reading()
                # Every iteration, not every tick: pump() is rate-limited on
                # its own and a trigger effect should not wait for the next
                # output frame to go out.
                if self.triggers is not None and self.pad is not None:
                    self._poll_triggers()
                    self.triggers.pump(self.vendor)

                if self.vendor is None:
                    self.open_pad()
                    gone = time.monotonic() - self.last_seen
                    if self.pad is not None and drop_after and gone > drop_after:
                        # The virtual pad goes away with the real one, so a
                        # game does not sit there reading a controller that
                        # nobody is holding. The relay stays up and plugs it
                        # back in by itself when the pad wakes.
                        print("pad gone for %.0f s; unplugging the virtual one"
                              % drop_after)
                        self.remove_pad()
                    if exit_after and gone > exit_after:
                        print("pad gone for %.0f s; stopping" % exit_after)
                        return 0

                # A real pad and no virtual one: make one. Kept out of the
                # branch above and driven by state rather than by the moment
                # the pad reappeared, so that a failed attempt is retried
                # instead of leaving the relay running with nothing attached.
                if self.vendor is not None and self.pad is None:
                    now = time.monotonic()
                    if now - self._last_pad_attempt >= PAD_RETRY_S:
                        self._last_pad_attempt = now
                        # This is the one step that talks to a kernel driver,
                        # so it is the one that can fail for reasons outside
                        # this process -- and it must not take the relay down
                        # with it. Measured: switching the pad off and on
                        # again raced VIIPER's background bus cleanup, and the
                        # unhandled error ended the session, which is the
                        # opposite of the point of unplugging on the way down.
                        try:
                            self.create_pad()
                        except Exception as exc:
                            print("could not plug the virtual pad in: %s" % exc)
                            print("relay still running; retrying every %.0f s"
                                  % PAD_RETRY_S)
                            self.pad = None
                        else:
                            print("pad is back; virtual %s plugged in again"
                                  % self.pad_name)

                if self.pad is None:
                    # Nothing to feed. Wait in a way that does not spin a core
                    # while a pad that may never come back is slept on.
                    time.sleep(0.05)
                    continue

                now = time.monotonic()
                if now < next_tick:
                    time.sleep(min(0.0005, max(0.0, next_tick - now)))
                    continue
                next_tick += period
                if next_tick < now:          # a long stall; do not burst
                    next_tick = now + period

                if reading is not None:
                    self.apply(reading)
                    frames += 1
                self.pad.set_timestamp_us((now - started) * 1e6)
                self.pad.submit()
        except KeyboardInterrupt:
            elapsed = time.monotonic() - started
            print("\nstopping after %.0f s, %d frames relayed (%.0f Hz)"
                  % (elapsed, frames, frames / max(elapsed, 1e-9)))
            return 0
        finally:
            self.close()

    def close(self):
        # Triggers first, and synchronously: a Lock the game left engaged
        # survives the relay, and then nothing running knows about it.
        # remove_pad does that, then unplugs the virtual controller.
        self.remove_pad()
        self.triggers = None
        if self.writer is not None:
            self.writer.discard()
            self.writer.silence()
            self.writer.stop()
            self.writer = None
        if self.vendor is not None:
            try:
                self.vendor.close()
            except OSError:
                pass
            self.vendor = None
