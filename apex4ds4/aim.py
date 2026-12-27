# SPDX-License-Identifier: MIT
"""Gyro aiming done here, so that Steam Input does not have to do it.

Steam Input is the usual way to get gyro aiming on PC, and it costs the
adaptive triggers to have it: Steam reads the pad as a raw device and re-emits
it to the game as XInput, so the game never sees a DualSense and never asks
for a trigger effect. Measured on this machine -- a session with Steam Input
on logged 660 rumble events from the game and not one trigger effect.

This module removes the reason to turn Steam Input on. The gyro arrives here
at 1000 Hz in degrees per second, calibrated, before anything else sees it, so
the aiming can be done on the way past and the game can go on seeing a real
DualSense with its triggers working.

Two ways out, because they are not the same trade:

  stick  The turn is added to the right stick inside the DualSense report.
         Works in every game with no setup, and the game stays in gamepad
         mode -- correct button prompts, adaptive triggers intact. The
         ceiling is the game's own maximum turn rate: past that, turning the
         pad faster does nothing.

  mouse  Relative mouse movement through SendInput, the way standalone gyro
         tools do it. No speed ceiling and a 1:1 feel, because mouse motion
         is an ANGLE where a stick is a RATE. The cost is that the game sees
         a mouse and a gamepad at once, so button prompts may flicker and the
         game's own mouse acceleration, if it has any, will be applied on top.

A note on what each one maps. In stick mode the pad's angular VELOCITY sets
the stick's deflection, which the game turns into a turn rate -- so turn rate
follows how fast the pad is moving, which is what makes it feel right. In
mouse mode the velocity is integrated into an angle first, which is why mouse
mode can be 1:1 with the hands and stick mode can only ever be proportional.

MEASURED HERE, and worth knowing before tuning the sensitivity: a SendInput
move of dx=40 shifted the desktop cursor by 59 pixels. That is Windows
pointer acceleration ("Enhance pointer precision"), which is applied to
relative mouse input on its way to the cursor. It is NOT applied to raw input,
which is what shooters read, so in a game the numbers below arrive as they
left. Do not try to correct for it here: compensating for the desktop would
put the error into every game that does the right thing.
"""
import ctypes
import time

from ctypes import wintypes

MODES = ("off", "stick", "mouse")
AXES = ("pitch", "yaw", "roll")

# One press of the sensitivity hotkey, as a factor. 1.2 is a step you can
# feel without overshooting: five presses double it, so the useful range is
# crossed in a few seconds, and no single press ruins a fight.
SENS_STEP = 1.2

# Limits for the live adjustment. The stick bounds are the rotation rate that
# deflects it fully: 10 deg/s is a twitchy pad that answers a breath, 720 is
# slower than the 120 that was the default here and felt dead.
STICK_DEG_S_MIN, STICK_DEG_S_MAX = 10.0, 720.0
MOUSE_SENS_MIN, MOUSE_SENS_MAX = 1.0, 400.0

# The deadzone lift moves in flat steps, not by a factor: it is a fraction of
# the stick's travel being matched against a number the game keeps to itself,
# and the only way to find it is to walk up until the dead patch closes.
FLOOR_STEP = 0.02
FLOOR_MIN, FLOOR_MAX = 0.0, 0.6

# A trigger counts as held past this much of its travel. Well clear of the
# rest position and well short of the wall, so it is reached by an ordinary
# pull and never by a resting finger.
TRIGGER_HELD = 48

MOUSEEVENTF_MOVE = 0x0001
INPUT_MOUSE = 0

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 \
    else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT),
                              ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT


def move_mouse(dx, dy):
    """One relative mouse move. Ignored by the OS when both are zero."""
    if not dx and not dy:
        return
    event = INPUT(type=INPUT_MOUSE)
    event.mi = MOUSEINPUT(dx=int(dx), dy=int(dy), mouseData=0,
                          dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
    _user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))


def parse_pair(text):
    """"yaw,-pitch" -> [(index, sign), (index, sign)] for horizontal, vertical."""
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
        if field not in AXES:
            raise SystemExit("unknown gyro axis %r (expected one of %s)"
                             % (field, ", ".join(AXES)))
        out.append((AXES.index(field), sign))
    if len(out) != 2:
        raise SystemExit("gyro_aim_map needs exactly two axes "
                         "(horizontal,vertical), got %d" % len(out))
    return out


class GyroAim:
    """Turns the pad's rotation into aim, in whichever of the two ways."""

    def __init__(self, settings):
        self.mode = str(settings.get("gyro_aim", "off")).lower()
        if self.mode not in MODES:
            raise SystemExit("unknown gyro_aim %r (expected one of %s)"
                             % (self.mode, ", ".join(MODES)))
        self.button = str(settings.get("gyro_aim_button", "l2")).lower()
        self.map = parse_pair(settings.get("gyro_aim_map", "-yaw,-pitch"))
        self.full_scale = float(settings.get("gyro_aim_stick_deg_s", 45.0))
        self.sensitivity = float(settings.get("gyro_aim_mouse_sens", 20.0))
        self.deadzone = float(settings.get("gyro_aim_deadzone_deg_s", 1.5))
        # The game's OWN inner deadzone on the right stick, as a fraction of
        # full travel. Nothing can measure it from here, so it is a setting.
        # Without this the gyro feels dead: an ordinary aiming motion is
        # 10-40 deg/s, which is a small deflection, and a game that ignores
        # the first 15% of the stick ignores most of the aiming.
        self.stick_deadzone = float(settings.get("gyro_aim_stick_deadzone", 0.15))
        # Fractional mouse counts carried to the next frame. Dropping them
        # instead would lose every slow movement: at 250 Hz a gentle turn is
        # well under one count per frame, and truncating each frame to zero
        # makes the aim stick until the pad is moved sharply.
        self._carry = [0.0, 0.0]
        self._last = None

    @property
    def enabled(self):
        return self.mode != "off"

    def set_mode(self, mode):
        """Change mode while running. Returns True if anything changed.

        The carry goes with the old mode: it is a fraction of a mouse count
        owed from the last frame, and spending it after a switch would jump
        the aim at the worst possible moment.
        """
        mode = str(mode).lower()
        if mode not in MODES:
            return False
        if mode == self.mode:
            return False
        self.mode = mode
        self._carry = [0.0, 0.0]
        self._last = None
        return True

    def nudge(self, direction):
        """Change the live mode's sensitivity by one step. +1 is faster.

        Each mode has its own number and they are not comparable -- stick is
        the rate that deflects fully, where mouse is counts per degree -- so
        this adjusts whichever one is in use and leaves the other alone. A
        setting that is already at its limit returns None, so the caller can
        decline to buzz and the limit is felt rather than guessed at.
        """
        if self.mode == "stick":
            # full_scale is the rate at which the stick is already hard over,
            # so MORE sensitive is a SMALLER number. Divide to speed up.
            value = (self.full_scale / SENS_STEP if direction > 0
                     else self.full_scale * SENS_STEP)
            value = max(STICK_DEG_S_MIN, min(STICK_DEG_S_MAX, value))
            if abs(value - self.full_scale) < 1e-6:
                return None
            self.full_scale = value
            return "stick: full deflection at %.0f deg/s" % value
        if self.mode == "mouse":
            value = (self.sensitivity * SENS_STEP if direction > 0
                     else self.sensitivity / SENS_STEP)
            value = max(MOUSE_SENS_MIN, min(MOUSE_SENS_MAX, value))
            if abs(value - self.sensitivity) < 1e-6:
                return None
            self.sensitivity = value
            return "mouse: %.1f counts per degree" % value
        return None

    def nudge_floor(self, direction):
        """Move the deadzone lift by one step. +1 lifts higher.

        Only stick mode has one: mouse movement is an angle and goes nowhere
        near the game's stick. Returns None when nothing changed, so a press
        at a limit -- or in the wrong mode -- does not pretend to have done
        something.
        """
        if self.mode != "stick":
            return None
        value = self.stick_deadzone + direction * FLOOR_STEP
        value = max(FLOOR_MIN, min(FLOOR_MAX, value))
        if abs(value - self.stick_deadzone) < 1e-6:
            return None
        self.stick_deadzone = value
        return "stick: deadzone lift %.0f%%" % (value * 100.0)

    def sensitivity_line(self):
        """The live mode's sensitivity, in that mode's own units."""
        if self.mode == "stick":
            return ("full deflection at %.0f deg/s, deadzone lift %.0f%%"
                    % (self.full_scale, self.stick_deadzone * 100.0))
        if self.mode == "mouse":
            return "%.1f counts per degree" % self.sensitivity
        return ""

    def describe(self):
        """One line for a log, naming the mode and what turns it on."""
        if self.mode == "off":
            return "off"
        where = ("always on" if self.button in ("none", "")
                 else "while %s is held" % self.button.upper())
        return "%s, %s, %s" % (self.mode, where, self.sensitivity_line())

    def rates(self, reading):
        """(horizontal, vertical) in deg/s, after the axis map and deadzone."""
        out = []
        for index, sign in self.map:
            value = reading.gyro_deg_s[index] * sign
            if abs(value) < self.deadzone:
                value = 0.0
            out.append(value)
        return out

    def _deflection(self, horizontal, vertical):
        """Rotation rate -> stick offset, lifted clear of the game's deadzone.

        The offset is scaled as a VECTOR, not per axis, so compensating does
        not bend a diagonal towards the axes: a 45-degree turn has to stay at
        45 degrees. Magnitude is clamped before the lift, so turning faster
        than full scale cannot push the result past the edge of the stick.
        """
        dx = horizontal / self.full_scale
        dy = vertical / self.full_scale
        magnitude = (dx * dx + dy * dy) ** 0.5
        if magnitude <= 0.0:
            return 0.0, 0.0
        if magnitude > 1.0:
            dx, dy, magnitude = dx / magnitude, dy / magnitude, 1.0
        floor = max(0.0, min(0.9, self.stick_deadzone))
        # Remap 0..1 onto floor..1, so the smallest real movement already
        # clears the deadzone and nothing is spent getting out of it.
        lifted = floor + magnitude * (1.0 - floor)
        scale = lifted / magnitude * 127.0
        return dx * scale, dy * scale

    def apply(self, reading, held, rx, ry):
        """Fold the gyro into the right stick, or send it to the mouse.

        Returns the right stick as it should go out. In mouse mode the stick
        is returned untouched and the movement is sent as a side effect.
        """
        now = time.monotonic()
        last, self._last = self._last, now
        if self.mode == "off" or not held:
            # Let go of the carry, or a pause mid-turn would be spent as one
            # jump the moment aiming resumes.
            self._carry = [0.0, 0.0]
            return rx, ry

        horizontal, vertical = self.rates(reading)

        if self.mode == "stick":
            # Velocity to deflection: the game turns a deflected stick at a
            # rate, so turn rate ends up following pad speed.
            if self.full_scale <= 0:
                return rx, ry
            dx, dy = self._deflection(horizontal, vertical)
            return (_clamp_byte(rx + dx), _clamp_byte(ry + dy))

        # mouse: velocity integrated into an angle, then counts per degree.
        dt = 0.0 if last is None else min(now - last, 0.05)
        if dt <= 0.0:
            return rx, ry
        wanted = [self._carry[0] + horizontal * dt * self.sensitivity,
                  self._carry[1] + vertical * dt * self.sensitivity]
        whole = [int(wanted[0]), int(wanted[1])]
        self._carry = [wanted[0] - whole[0], wanted[1] - whole[1]]
        move_mouse(whole[0], whole[1])
        return rx, ry


def _clamp_byte(value):
    return max(0, min(255, int(round(value))))
