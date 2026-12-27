# SPDX-License-Identifier: MIT
"""A virtual DualShock 4 through ViGEmBus, with gyroscope and accelerometer.

This replaces the Linux version's `/dev/uhid` path, and it is the one place
where Windows is strictly worse. On Linux the relay writes a real DualSense
descriptor and `hid-playstation` adopts it as a genuine PS5 pad, which brings
adaptive triggers and the Edge's four extra buttons. ViGEmBus knows exactly two
devices -- Xbox 360 and a wired DualShock 4 -- so the DualSense is not available
at any price, and with it go the adaptive triggers: the DS4 protocol has no
field for them. Nothing else on Windows emulates a DualSense either.

What survives is what matters most here: `DS4_REPORT_EX` carries six sensor
axes, so the gyroscope this project exists for reaches games.

A caveat worth keeping in sight. A real DS4 ships calibration in feature report
0x02, and SDL applies it before handing values to a game; what ViGEmBus serves
in its place is not documented, so SENSOR SCALES BELOW ARE A STARTING POINT, not
a measurement like the ones in legacy.py. They are config values for that reason
-- verify against a consumer and adjust, exactly as the Linux notes insist.
"""
import ctypes
import os
import sys

# ViGEm's own error space. 0x20000000 is the success code.
VIGEM_ERROR_NONE = 0x20000000
VIGEM_ERRORS = {
    0xE0000001: "bus not found -- is ViGEmBus installed?",
    0xE0000002: "no free slot",
    0xE0000003: "invalid target",
    0xE0000004: "removal failed",
    0xE0000005: "already connected",
    0xE0000006: "target uninitialised",
    0xE0000007: "target not plugged in",
    0xE0000008: "bus version mismatch",
    0xE0000009: "bus access failed",
    0xE0000010: "callback already registered",
    0xE0000011: "callback not found",
    0xE0000012: "bus already connected",
    0xE0000013: "bus invalid handle",
    0xE0000014: "transfer not supported by this bus version",
}

# DS4 digital buttons, as ViGEm's Common.h lays them out.
DS4_BUTTON_THUMB_RIGHT = 1 << 15
DS4_BUTTON_THUMB_LEFT = 1 << 14
DS4_BUTTON_OPTIONS = 1 << 13
DS4_BUTTON_SHARE = 1 << 12
DS4_BUTTON_TRIGGER_RIGHT = 1 << 11
DS4_BUTTON_TRIGGER_LEFT = 1 << 10
DS4_BUTTON_SHOULDER_RIGHT = 1 << 9
DS4_BUTTON_SHOULDER_LEFT = 1 << 8
DS4_BUTTON_TRIANGLE = 1 << 7
DS4_BUTTON_CIRCLE = 1 << 6
DS4_BUTTON_CROSS = 1 << 5
DS4_BUTTON_SQUARE = 1 << 4

# The hat lives in the low nibble of the same field as a direction, not as bits.
DPAD_NORTH, DPAD_NORTHEAST, DPAD_EAST, DPAD_SOUTHEAST = 0, 1, 2, 3
DPAD_SOUTH, DPAD_SOUTHWEST, DPAD_WEST, DPAD_NORTHWEST, DPAD_NONE = 4, 5, 6, 7, 8
DPAD_MASK = 0x000F

# bSpecial: the two buttons that are not in wButtons.
DS4_SPECIAL_PS = 1 << 0
DS4_SPECIAL_TOUCHPAD = 1 << 1

# The same logical names the VIIPER backend answers to, so the relay can name a
# button once and not care which pad is underneath. "create" is the DualSense's
# name for the button a DS4 calls Share: one button, two eras.
DS4_BUTTON = {
    "cross": DS4_BUTTON_CROSS, "circle": DS4_BUTTON_CIRCLE,
    "square": DS4_BUTTON_SQUARE, "triangle": DS4_BUTTON_TRIANGLE,
    "l1": DS4_BUTTON_SHOULDER_LEFT, "r1": DS4_BUTTON_SHOULDER_RIGHT,
    "l2": DS4_BUTTON_TRIGGER_LEFT, "r2": DS4_BUTTON_TRIGGER_RIGHT,
    "create": DS4_BUTTON_SHARE, "options": DS4_BUTTON_OPTIONS,
    "l3": DS4_BUTTON_THUMB_LEFT, "r3": DS4_BUTTON_THUMB_RIGHT,
}
DS4_SPECIAL = {"ps": DS4_SPECIAL_PS, "touchpad": DS4_SPECIAL_TOUCHPAD}

# Which way the hat points, from the four separate direction bits. HID and the
# DS4 both number a hat clockwise from north, so this is the translation from
# "four bits" to "one direction". A DualSense keeps the four bits instead,
# which is why this table lives in the backend and not in the relay.
DPAD_DIRECTIONS = {
    (True, False, False, False): DPAD_NORTH,
    (True, True, False, False): DPAD_NORTHEAST,
    (False, True, False, False): DPAD_EAST,
    (False, True, True, False): DPAD_SOUTHEAST,
    (False, False, True, False): DPAD_SOUTH,
    (False, False, True, True): DPAD_SOUTHWEST,
    (False, False, False, True): DPAD_WEST,
    (True, False, False, True): DPAD_NORTHWEST,
}

TOUCHPAD_W, TOUCHPAD_H = 1920, 943

# Starting scales -- see the caveat in the module docstring. These are the
# resolutions Linux's hid-sony uses for a calibrated DS4.
DS4_GYRO_LSB_PER_DEG_S = 1024.0
DS4_ACCEL_LSB_PER_G = 8192.0

# The DS4's own timestamp advances in units of 5.333 us.
DS4_TIMESTAMP_TICK_US = 16.0 / 3.0


class DS4Touch(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("bPacketCounter", ctypes.c_ubyte),
                ("bIsUpTrackingNum1", ctypes.c_ubyte),
                ("bTouchData1", ctypes.c_ubyte * 3),
                ("bIsUpTrackingNum2", ctypes.c_ubyte),
                ("bTouchData2", ctypes.c_ubyte * 3)]


class DS4ReportExInner(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("bThumbLX", ctypes.c_ubyte), ("bThumbLY", ctypes.c_ubyte),
                ("bThumbRX", ctypes.c_ubyte), ("bThumbRY", ctypes.c_ubyte),
                ("wButtons", ctypes.c_ushort), ("bSpecial", ctypes.c_ubyte),
                ("bTriggerL", ctypes.c_ubyte), ("bTriggerR", ctypes.c_ubyte),
                ("wTimestamp", ctypes.c_ushort), ("bBatteryLvl", ctypes.c_ubyte),
                ("wGyroX", ctypes.c_short), ("wGyroY", ctypes.c_short),
                ("wGyroZ", ctypes.c_short),
                ("wAccelX", ctypes.c_short), ("wAccelY", ctypes.c_short),
                ("wAccelZ", ctypes.c_short),
                ("_bUnknown1", ctypes.c_ubyte * 5),
                ("bBatteryLvlSpecial", ctypes.c_ubyte),
                ("_bUnknown2", ctypes.c_ubyte * 2),
                ("bTouchPacketsN", ctypes.c_ubyte),
                ("sCurrentTouch", DS4Touch),
                ("sPreviousTouch", DS4Touch * 2)]


class DS4ReportEx(ctypes.Union):
    _pack_ = 1
    _fields_ = [("Report", DS4ReportExInner),
                ("ReportBuffer", ctypes.c_ubyte * 63)]


class DS4LightbarColour(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("Red", ctypes.c_ubyte), ("Green", ctypes.c_ubyte),
                ("Blue", ctypes.c_ubyte)]


DS4_NOTIFICATION = ctypes.WINFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_ubyte,
    DS4LightbarColour, ctypes.c_void_p)


class ViGEmError(RuntimeError):
    pass


def _check(code, what):
    if code != VIGEM_ERROR_NONE:
        raise ViGEmError("%s: %s (0x%08X)"
                         % (what, VIGEM_ERRORS.get(code, "unknown error"), code))


def default_dll_path():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "vendor", "ViGEmClient.dll")


class VirtualDS4:
    """One virtual DualShock 4, plugged in for as long as this object lives."""

    # What a paddle may be mapped to here. A DS4 has no paddles of its own, so
    # every target is a button it already has: a paddle can only ever double up
    # something. The VIIPER backend is the one that can do better.
    PADDLE_TARGETS = ("cross", "circle", "square", "triangle", "l1", "r1",
                      "l2", "r2", "create", "options", "l3", "r3", "ps",
                      "touchpad", "tp-left", "tp-right", "none")

    def __init__(self, dll_path=None,
                 gyro_scale=DS4_GYRO_LSB_PER_DEG_S,
                 accel_scale=DS4_ACCEL_LSB_PER_G):
        if sys.maxsize <= 2 ** 32:
            raise ViGEmError("this build of Python is 32-bit; "
                             "the bundled ViGEmClient.dll is x64")
        path = dll_path or default_dll_path()
        if not os.path.exists(path):
            raise ViGEmError("ViGEmClient.dll not found at %s" % path)
        self._dll = ctypes.WinDLL(path)
        self._bind()
        self.gyro_scale = gyro_scale
        self.accel_scale = accel_scale

        self._client = self._dll.vigem_alloc()
        if not self._client:
            raise ViGEmError("vigem_alloc failed (out of memory)")
        _check(self._dll.vigem_connect(self._client), "vigem_connect")

        self._target = self._dll.vigem_target_ds4_alloc()
        if not self._target:
            self._dll.vigem_free(self._client)
            raise ViGEmError("vigem_target_ds4_alloc failed")
        _check(self._dll.vigem_target_add(self._client, self._target),
               "vigem_target_add")

        # Keep a reference to the trampoline: if Python collects it, the driver
        # calls into freed memory the next time a game rumbles.
        self._callback = None
        self.on_rumble = None
        self._report = DS4ReportEx()
        self._mask = 0
        self._dpad = DPAD_NONE
        self._touch_counter = 0
        self.reset()
        self._register()

    def _bind(self):
        dll = self._dll
        dll.vigem_alloc.restype = ctypes.c_void_p
        dll.vigem_free.argtypes = [ctypes.c_void_p]
        dll.vigem_connect.restype = ctypes.c_uint
        dll.vigem_connect.argtypes = [ctypes.c_void_p]
        dll.vigem_disconnect.argtypes = [ctypes.c_void_p]
        dll.vigem_target_ds4_alloc.restype = ctypes.c_void_p
        dll.vigem_target_free.argtypes = [ctypes.c_void_p]
        dll.vigem_target_add.restype = ctypes.c_uint
        dll.vigem_target_add.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        dll.vigem_target_remove.restype = ctypes.c_uint
        dll.vigem_target_remove.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        dll.vigem_target_ds4_update_ex.restype = ctypes.c_uint
        dll.vigem_target_ds4_update_ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                   DS4ReportEx]
        dll.vigem_target_ds4_register_notification.restype = ctypes.c_uint
        dll.vigem_target_ds4_register_notification.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, DS4_NOTIFICATION, ctypes.c_void_p]
        dll.vigem_target_ds4_unregister_notification.argtypes = [ctypes.c_void_p]

    def _register(self):
        def trampoline(_client, _target, large, small, colour, _user):
            handler = self.on_rumble
            if handler is not None:
                try:
                    handler(large, small, (colour.Red, colour.Green, colour.Blue))
                except Exception:       # a driver callback must never raise
                    pass

        self._callback = DS4_NOTIFICATION(trampoline)
        _check(self._dll.vigem_target_ds4_register_notification(
            self._client, self._target, self._callback, None),
            "vigem_target_ds4_register_notification")

    # -- report building ----------------------------------------------------

    def reset(self):
        """Neutral state: sticks centred, hat released, nothing pressed."""
        ctypes.memset(ctypes.byref(self._report), 0, ctypes.sizeof(self._report))
        report = self._report.Report
        report.bThumbLX = report.bThumbLY = 0x80
        report.bThumbRX = report.bThumbRY = 0x80
        report.wButtons = DPAD_NONE
        report.bBatteryLvl = 0xFF
        self._mask = 0
        self._dpad = DPAD_NONE

    @property
    def report(self):
        return self._report.Report

    def set_sticks(self, lx, ly, rx, ry):
        report = self._report.Report
        report.bThumbLX, report.bThumbLY = lx & 0xFF, ly & 0xFF
        report.bThumbRX, report.bThumbRY = rx & 0xFF, ry & 0xFF

    def set_triggers(self, left, right):
        report = self._report.Report
        report.bTriggerL, report.bTriggerR = left & 0xFF, right & 0xFF

    def set_buttons(self, mask, dpad=DPAD_NONE):
        self._report.Report.wButtons = (mask & ~DPAD_MASK) | (dpad & DPAD_MASK)

    def set_special(self, mask):
        self._report.Report.bSpecial = mask & 0xFF

    # -- the interface both backends share ----------------------------------

    def set_pressed(self, names):
        """Press exactly these logical buttons and release everything else."""
        mask, special = 0, 0
        for name in names:
            if name in DS4_BUTTON:
                mask |= DS4_BUTTON[name]
            elif name in DS4_SPECIAL:
                special |= DS4_SPECIAL[name]
        self._mask = mask
        self._report.Report.wButtons = (mask & ~DPAD_MASK) | self._dpad
        self._report.Report.bSpecial = special

    def set_dpad(self, up, right, down, left):
        self._dpad = DPAD_DIRECTIONS.get((bool(up), bool(right),
                                          bool(down), bool(left)), DPAD_NONE)
        self._report.Report.wButtons = (self._mask & ~DPAD_MASK) | self._dpad

    def set_touch(self, point):
        """One finger on the touchpad, or None for nothing touching."""
        report = self._report.Report
        if point is None:
            report.bTouchPacketsN = 0
            report.sCurrentTouch.bIsUpTrackingNum1 = 0x80   # 0x80 = finger up
            return
        x, y = point
        self._touch_counter = (self._touch_counter + 1) & 0xFF
        report.bTouchPacketsN = 1
        current = report.sCurrentTouch
        current.bPacketCounter = self._touch_counter
        current.bIsUpTrackingNum1 = 0x00                    # active, id 0
        current.bTouchData1[0] = x & 0xFF
        current.bTouchData1[1] = ((y & 0x0F) << 4) | ((x >> 8) & 0x0F)
        current.bTouchData1[2] = (y >> 4) & 0xFF
        current.bIsUpTrackingNum2 = 0x80

    def set_motion(self, gyro_deg_s, accel_g):
        """Six sensor axes, converted from physical units and clamped."""
        report = self._report.Report
        report.wGyroX, report.wGyroY, report.wGyroZ = (
            _clamp_short(value * self.gyro_scale) for value in gyro_deg_s)
        report.wAccelX, report.wAccelY, report.wAccelZ = (
            _clamp_short(value * self.accel_scale) for value in accel_g)

    def set_timestamp_us(self, microseconds):
        ticks = int(microseconds / DS4_TIMESTAMP_TICK_US)
        self._report.Report.wTimestamp = ticks & 0xFFFF

    def set_battery(self, level_0_to_255):
        self._report.Report.bBatteryLvl = level_0_to_255 & 0xFF

    def submit(self):
        _check(self._dll.vigem_target_ds4_update_ex(self._client, self._target,
                                                    self._report),
               "vigem_target_ds4_update_ex")

    # -- lifetime -----------------------------------------------------------

    def close(self):
        if getattr(self, "_target", None):
            try:
                self._dll.vigem_target_ds4_unregister_notification(self._target)
                self._dll.vigem_target_remove(self._client, self._target)
            finally:
                self._dll.vigem_target_free(self._target)
                self._target = None
        if getattr(self, "_client", None):
            self._dll.vigem_disconnect(self._client)
            self._dll.vigem_free(self._client)
            self._client = None
        self._callback = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _clamp_short(value):
    return max(-32768, min(32767, int(round(value))))
