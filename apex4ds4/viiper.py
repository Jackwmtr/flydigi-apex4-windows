# SPDX-License-Identifier: MIT
"""A virtual DualSense Edge through VIIPER, with everything the DS4 path lost.

This is the backend the Linux version always had and Windows was missing. The
Linux relay writes a real DualSense descriptor to /dev/uhid and hid-playstation
adopts it; ViGEmBus, the obvious Windows answer, emulates exactly two devices --
Xbox 360 and a wired DualShock 4 -- so the DualSense was out of reach and the
adaptive triggers and the Edge's four extra buttons went with it.

VIIPER closes that gap by a different route: it is a userspace USB device server
speaking USB/IP, and the usbip-win2 kernel driver attaches its devices to the
local machine. The pad Windows then enumerates is 054C:0DF2 -- a genuine
DualSense Edge product id -- and it arrives through the real USB and HID stacks,
not through a gamepad shim.

VERIFIED ON HARDWARE HERE, not taken from the documentation:

  * Windows enumerates HID\\VID_054C&PID_0CE6 (and 0DF2 for the Edge) and Steam
    identifies it as a DualSense.
  * The IMU reaches the host's HID input report. Reading the virtual pad back
    with this project's own hidwin layer showed the gyro sweeping the exact sine
    that was fed in, at about 1250 Hz.
  * The host drives the device too: Windows set the lightbar and lit player LED
    one without being asked, which is the same channel the adaptive triggers
    arrive on.

Unlike the DS4 backend's sensor scales, THE SCALES HERE ARE NOT GUESSES. The
DualSense protocol fixes them, libVIIPER exposes the conversions, and they were
checked by calling them: 1 deg/s is 16 counts, 2000 deg/s saturates an int16
exactly, and one g is 8189 counts.
"""
import ctypes
import os
import sys
import time

# Sony's own ids, which is the point: a game looking for a PS5 pad finds one.
DS_VENDOR_ID = 0x054C
DS_PRODUCT_ID = 0x0CE6
DS_PRODUCT_ID_EDGE = 0x0DF2

DS_TOUCHPAD_MAX_X = 1920
DS_TOUCHPAD_MAX_Y = 1080

# How long to keep asking for a USB bus while VIIPER finishes disposing of the
# previous one, and how long to pause between tries.
#
# MEASURED, by closing a pad and rebuilding at once, four times over: the
# first build takes 2.0 s and every rebuild 7.05 s, which is VIIPER's own
# timeout-driven bus cleanup ("timeout: removed empty bus busID=1"). So the
# wait has to clear 7 s by a wide margin -- the cost of waiting is a
# controller that appears late, the cost of giving up is no controller at all.
BUS_WAIT_S = 20.0
BUS_RETRY_GAP_S = 0.25

# The twelve ordinary buttons, plus PS, touchpad and mute, plus the Edge's four.
DS_BUTTON = {
    "square": 0x00000010, "cross": 0x00000020,
    "circle": 0x00000040, "triangle": 0x00000080,
    "l1": 0x00000100, "r1": 0x00000200,
    "l2": 0x00000400, "r2": 0x00000800,
    "create": 0x00001000, "options": 0x00002000,
    "l3": 0x00004000, "r3": 0x00008000,
    "ps": 0x00010000, "touchpad": 0x00020000, "mute": 0x00040000,
    "lfn": 0x00100000, "rfn": 0x00200000,
    "l4": 0x00400000, "r4": 0x00800000,
}

# A DualSense sends the hat as four separate bits, not as a direction index the
# way a DS4 does. That difference is why the relay hands each backend four
# booleans and lets it decide, instead of a number that means one of them.
DS_DPAD_UP, DS_DPAD_DOWN, DS_DPAD_LEFT, DS_DPAD_RIGHT = 0x01, 0x02, 0x04, 0x08

# Which parts of an output report the host means. A DualSense output report
# always carries every field, so the trigger bytes of a report that is only
# changing the lightbar read as mode 0 -- and mode 0 means "no effect". Acting
# on those would cancel a game's trigger effect every time something else was
# updated, so an effect counts only when its own bit is set here.
DS_OUTPUT_UPDATE1_TRIGGER_R2 = 0x04
DS_OUTPUT_UPDATE1_TRIGGER_L2 = 0x08

TRIGGER_MODE_NAMES = {
    0x00: "none", 0x01: "simple-feedback", 0x02: "simple-weapon",
    0x05: "off", 0x06: "simple-vibration", 0x11: "limited-feedback",
    0x12: "limited-weapon", 0x21: "feedback", 0x22: "bow", 0x23: "galloping",
    0x25: "weapon", 0x26: "vibration", 0x27: "machine",
}

_LOG_NAMES = {-4: "debug", 0: "info", 4: "warn", 8: "error"}

G_IN_M_S2 = 9.80665


class USBServerConfig(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_char_p),
                ("connection_timeout_ms", ctypes.c_uint64),
                ("device_handler_connect_timeout_ms", ctypes.c_uint64),
                ("write_batch_flush_interval_ms", ctypes.c_uint32),
                ("report_buffer", ctypes.c_uint32)]


class DSDeviceState(ctypes.Structure):
    _fields_ = [("LX", ctypes.c_int8), ("LY", ctypes.c_int8),
                ("RX", ctypes.c_int8), ("RY", ctypes.c_int8),
                ("Buttons", ctypes.c_uint32),
                ("DPad", ctypes.c_uint8),
                ("L2", ctypes.c_uint8), ("R2", ctypes.c_uint8),
                ("Touch1X", ctypes.c_uint16), ("Touch1Y", ctypes.c_uint16),
                ("Touch1Active", ctypes.c_uint8),
                ("Touch2X", ctypes.c_uint16), ("Touch2Y", ctypes.c_uint16),
                ("Touch2Active", ctypes.c_uint8),
                ("GyroX", ctypes.c_int16), ("GyroY", ctypes.c_int16),
                ("GyroZ", ctypes.c_int16),
                ("AccelX", ctypes.c_int16), ("AccelY", ctypes.c_int16),
                ("AccelZ", ctypes.c_int16)]


class DSTriggerEffect(ctypes.Structure):
    _fields_ = [("Mode", ctypes.c_uint8),
                ("Params", ctypes.c_uint8 * 10),
                ("ZoneStrengths", ctypes.c_uint8 * 10),
                ("StartZone", ctypes.c_uint8), ("EndZone", ctypes.c_uint8),
                ("StartPosition", ctypes.c_uint8),
                ("EndPosition", ctypes.c_uint8),
                ("Strength", ctypes.c_uint8), ("SnapForce", ctypes.c_uint8),
                ("AmplitudeA", ctypes.c_uint8), ("AmplitudeB", ctypes.c_uint8),
                ("FirstFoot", ctypes.c_uint8), ("SecondFoot", ctypes.c_uint8),
                ("Frequency", ctypes.c_uint8), ("Period", ctypes.c_uint8)]


class DSOutputState(ctypes.Structure):
    _fields_ = [("UpdateFlags1", ctypes.c_uint8),
                ("UpdateFlags2", ctypes.c_uint8),
                ("UpdateFlags3", ctypes.c_uint8),
                ("RumbleSmall", ctypes.c_uint8),
                ("RumbleLarge", ctypes.c_uint8),
                ("LedRed", ctypes.c_uint8), ("LedGreen", ctypes.c_uint8),
                ("LedBlue", ctypes.c_uint8),
                ("PlayerLeds", ctypes.c_uint8),
                ("TriggerR2", DSTriggerEffect),
                ("TriggerL2", DSTriggerEffect)]


LOG_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p)
OUTPUT_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_size_t, DSOutputState)


class ViiperError(RuntimeError):
    pass


def default_dll_path():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "vendor", "libVIIPER.dll")


def driver_present():
    """True if the usbip-win2 kernel driver is installed and running.

    Checked by service rather than by trying and failing, so --check can say
    what is wrong before anything is created.
    """
    try:
        import subprocess
        out = subprocess.run(
            ["sc", "query", "usbip2_ude"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return False
    return "RUNNING" in out.stdout.upper()


class VirtualDS5:
    """One virtual DualSense, plugged in for as long as this object lives.

    The relay talks to this and to VirtualDS4 through the same small interface:
    sticks and triggers in 0..255 with 0x80 neutral, buttons as a set of
    logical names, the hat as four booleans, motion in physical units.
    """

    # What a paddle may be mapped to on this backend. The four Edge buttons are
    # the whole reason for preferring it: on the DS4 backend a paddle can only
    # ever double up an existing button.
    PADDLE_TARGETS = ("l4", "r4", "lfn", "rfn", "cross", "circle", "square",
                      "triangle", "l1", "r1", "l2", "r2", "create", "options",
                      "l3", "r3", "ps", "touchpad", "mute",
                      "tp-left", "tp-right", "none")

    def __init__(self, dll_path=None, edge=True, address="127.0.0.1:3241",
                 verbose=False):
        if sys.maxsize <= 2 ** 32:
            raise ViiperError("this build of Python is 32-bit; "
                              "the bundled libVIIPER.dll is x64")
        path = dll_path or default_dll_path()
        if not os.path.exists(path):
            raise ViiperError("libVIIPER.dll not found at %s" % path)

        self.verbose = verbose
        self.edge = bool(edge)
        self.on_rumble = None
        self.last_player_leds = 0
        # (update flags, (left mode, left params), (right mode, right params))
        # as the host last sent, or None while it has sent nothing. Written by
        # the output callback, read by the relay loop.
        self.trigger_state = None

        self._dll = ctypes.CDLL(path)
        self._bind()

        # Keep every trampoline alive for as long as the device is: the Go side
        # calls these from its own threads, and a collected one is a crash in
        # someone else's stack.
        self._log_cb = LOG_CALLBACK(self._on_log)
        self._out_cb = OUTPUT_CALLBACK(self._on_output)

        config = USBServerConfig(address.encode("ascii"), 30000, 5000, 1, 16)
        self._server = ctypes.c_size_t(0)
        if not self._dll.NewUSBServer(ctypes.byref(config),
                                      ctypes.byref(self._server), self._log_cb):
            raise ViiperError("could not start the VIIPER server on %s "
                              "(is another copy already running?)" % address)

        # VIIPER tears a bus down in background goroutines ("Started bus
        # cleanup goroutine" in its log), so a bus removed a moment ago can
        # still be in the way of a new one. That is not a corner case: it is
        # what happens every time the pad is switched off and on again, since
        # the relay unplugs the virtual pad on the way down and plugs it back
        # in as soon as the real one returns. Measured here -- a power cycle
        # quicker than the cleanup killed the relay outright with
        # "CreateUSBBus failed". So wait for the old bus instead of giving up.
        self._bus = ctypes.c_uint32(0)
        deadline = time.monotonic() + BUS_WAIT_S
        while not self._dll.CreateUSBBus(self._server, ctypes.byref(self._bus)):
            if time.monotonic() >= deadline:
                self.close()
                raise ViiperError(
                    "CreateUSBBus kept failing for %.0f s -- the previous "
                    "virtual bus was never cleaned up" % BUS_WAIT_S)
            time.sleep(BUS_RETRY_GAP_S)

        create = (self._dll.CreateDualSenseEdge if self.edge
                  else self._dll.CreateDualSense)
        self._device = ctypes.c_size_t(0)
        ok = create(self._server, ctypes.byref(self._device), self._bus.value,
                    1,          # attach to this machine's USB/IP client
                    0, 0,       # default vendor and product ids
                    None)
        if not ok:
            self.close()
            raise ViiperError(
                "could not attach the virtual pad. The usbip-win2 driver is "
                "what does the attaching -- install it with "
                "install.ps1 -InstallUsbIp, then reboot.")

        self._dll.SetDualSenseOutputCallback(self._device, self._out_cb)
        self._state = DSDeviceState()
        self.reset()

    def _bind(self):
        dll = self._dll
        dll.NewUSBServer.argtypes = [ctypes.POINTER(USBServerConfig),
                                     ctypes.POINTER(ctypes.c_size_t),
                                     LOG_CALLBACK]
        dll.NewUSBServer.restype = ctypes.c_uint8
        dll.CloseUSBServer.argtypes = [ctypes.c_size_t]
        dll.CloseUSBServer.restype = ctypes.c_uint8
        dll.CreateUSBBus.argtypes = [ctypes.c_size_t,
                                     ctypes.POINTER(ctypes.c_uint32)]
        dll.CreateUSBBus.restype = ctypes.c_uint8
        for name in ("CreateDualSense", "CreateDualSenseEdge"):
            fn = getattr(dll, name)
            fn.argtypes = [ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
                           ctypes.c_uint32, ctypes.c_uint8,
                           ctypes.c_uint16, ctypes.c_uint16, ctypes.c_void_p]
            fn.restype = ctypes.c_uint8
        dll.SetDualSenseDeviceState.argtypes = [ctypes.c_size_t, DSDeviceState]
        dll.SetDualSenseDeviceState.restype = ctypes.c_uint8
        dll.SetDualSenseOutputCallback.argtypes = [ctypes.c_size_t,
                                                   OUTPUT_CALLBACK]
        dll.SetDualSenseOutputCallback.restype = ctypes.c_uint8
        dll.RemoveDualSense.argtypes = [ctypes.c_size_t]
        dll.RemoveDualSense.restype = ctypes.c_uint8
        dll.DualSenseGyroDpsToRaw.argtypes = [ctypes.c_double]
        dll.DualSenseGyroDpsToRaw.restype = ctypes.c_int16
        dll.DualSenseAccelMS2ToRaw.argtypes = [ctypes.c_double]
        dll.DualSenseAccelMS2ToRaw.restype = ctypes.c_int16

    # -- callbacks from the library's own threads ---------------------------

    def _on_log(self, level, message):
        if self.verbose:
            text = message.decode("utf-8", "replace") if message else ""
            print("viiper[%s] %s" % (_LOG_NAMES.get(level, level), text))

    def _on_output(self, _handle, state):
        # This runs on a Go thread. It must not raise and must not block, so
        # the trigger effects are copied into a plain tuple and left for the
        # relay loop to pick up rather than dispatched from here. Rebinding
        # one attribute is atomic, so no lock is needed and the loop can never
        # see half an update.
        try:
            self.last_player_leds = state.PlayerLeds
            self.trigger_state = (
                state.UpdateFlags1,
                (state.TriggerL2.Mode, bytes(state.TriggerL2.Params)),
                (state.TriggerR2.Mode, bytes(state.TriggerR2.Params)))
            if self.on_rumble is not None:
                self.on_rumble(state.RumbleLarge, state.RumbleSmall,
                               (state.LedRed, state.LedGreen, state.LedBlue))
        except Exception:
            pass

    # -- report building ----------------------------------------------------

    def reset(self):
        ctypes.memset(ctypes.byref(self._state), 0, ctypes.sizeof(self._state))

    def set_sticks(self, lx, ly, rx, ry):
        """0..255 with 0x80 neutral, as the DS4 backend uses.

        A DualSense state takes signed axes centred on zero, so the shift
        happens here and the relay never has to know which pad it is feeding.
        """
        state = self._state
        state.LX, state.LY = _to_signed(lx), _to_signed(ly)
        state.RX, state.RY = _to_signed(rx), _to_signed(ry)

    def set_triggers(self, left, right):
        self._state.L2, self._state.R2 = left & 0xFF, right & 0xFF

    def set_pressed(self, names):
        mask = 0
        for name in names:
            flag = DS_BUTTON.get(name)
            if flag:
                mask |= flag
        self._state.Buttons = mask

    def set_dpad(self, up, right, down, left):
        bits = 0
        if up:
            bits |= DS_DPAD_UP
        if right:
            bits |= DS_DPAD_RIGHT
        if down:
            bits |= DS_DPAD_DOWN
        if left:
            bits |= DS_DPAD_LEFT
        self._state.DPad = bits

    def set_motion(self, gyro_deg_s, accel_g):
        state = self._state
        to_gyro = self._dll.DualSenseGyroDpsToRaw
        to_accel = self._dll.DualSenseAccelMS2ToRaw
        state.GyroX = to_gyro(float(gyro_deg_s[0]))
        state.GyroY = to_gyro(float(gyro_deg_s[1]))
        state.GyroZ = to_gyro(float(gyro_deg_s[2]))
        state.AccelX = to_accel(float(accel_g[0]) * G_IN_M_S2)
        state.AccelY = to_accel(float(accel_g[1]) * G_IN_M_S2)
        state.AccelZ = to_accel(float(accel_g[2]) * G_IN_M_S2)

    def set_touch(self, point):
        """One finger on the touchpad, or None for nothing touching."""
        state = self._state
        if point is None:
            state.Touch1Active = 0
            state.Touch2Active = 0
            return
        x, y = point
        state.Touch1X = max(0, min(DS_TOUCHPAD_MAX_X, int(x)))
        state.Touch1Y = max(0, min(DS_TOUCHPAD_MAX_Y, int(y)))
        state.Touch1Active = 1

    def set_timestamp_us(self, microseconds):
        # The DualSense carries its own timestamp, which libVIIPER maintains
        # as it builds each report. Nothing to do here; the method exists so
        # the two backends answer to the same calls.
        pass

    def set_battery(self, level_0_to_255):
        pass

    def submit(self):
        self._dll.SetDualSenseDeviceState(self._device, self._state)

    # -- lifetime -----------------------------------------------------------

    def close(self):
        device = getattr(self, "_device", None)
        if device is not None and device.value:
            self._dll.RemoveDualSense(device)
            self._device = None
        server = getattr(self, "_server", None)
        if server is not None and server.value:
            self._dll.CloseUSBServer(server)
            self._server = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _to_signed(value):
    """0..255 with 0x80 neutral -> -128..127 with 0 neutral."""
    return max(-128, min(127, int(value) - 128))
