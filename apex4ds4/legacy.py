# SPDX-License-Identifier: MIT
"""Flydigi Apex 4 ("old dialect", DeviceType 84 / DeviceCode k2) vendor report.

Ported from flydigi-apex4-linux (MIT), where every constant below was measured
on hardware: an Apex 4 on its 2.4 GHz dongle, firmware dongle 04:15, CPU wch
ch573. Only the two functions that located and opened a `/dev/hidraw*` node had
to change; the layout, the scales and the command channel are byte-identical on
Windows, confirmed on this machine by reading the same 32-byte report id 0x04 off
the collection with usage page 0xFFA0.

The layout is Vader-3-Pro-shaped, shifted by one for the report id byte, but the
SCALES ARE NOT: the Apex 4 reports ~790 LSB per g, not 4096, and its three gyro
axes do not share a scale. Both were measured, see GYRO_DEG_PER_LSB.

    [0]        report id 0x04
    [4:5]      gyro yaw, 12-bit copy (low byte 4, high nibble of 5)
    [7]        paddle flags -- bits 3,5,4,2 are M1..M4 left to right (mask 0x3C),
               confirmed twice by pressing them in order.
    [8]        bit 3 = the Home key. It is not a gamepad button at all: the pad
               reports it through the descriptor's Consumer page.
    [9],[10]   button flags; b10 bit4 = L2 pressed, bit5 = R2 pressed
    [11:12]    accel X   [13:14] accel Y   [15:16] accel Z   (int16 LE)
    [17],[19]  LEFT stick X,Y       [21],[22] RIGHT stick X,Y  (8-bit, 0x7f centre)
               (the Linux notes have these two the other way round; see Reading)
    [18],[20]  gyro yaw, full int16 -- DISCONTINUOUS: 18 is low, 20 is high
    [23],[24]  L2, R2 analogue 0..255
    [26:27]    gyro pitch (rotation about the accel X axis)
    [29:30]    gyro roll  (rotation about the accel Y axis)
"""
import struct
import time

from . import hidwin

VENDOR_ID = 0x04B4
PRODUCT_ID = 0x2412
VENDOR_USAGE_PAGE = 0xFFA0
INPUT_REPORT_ID = 0x04
REPORT_LEN = 32

# Command channel: 12 bytes out, [5, cmd, args...]. Replies come back inside the
# 0x04 input stream, discriminated by the command echo in byte 15 -- not by a
# report id of their own, which is what makes them look like input noise.
CMD_REPORT_ID = 0x05
CMD_GET_DEVICE_INFO = 236
CMD_HAPTIC = 0x0F           # [5, 0x0F, left, right], each 0..255
CMD_GET_DONGLE_VERSION = 17
CMD_ECHO_OFFSET = 15
DEVICE_TYPE_APEX4 = 84

# Live adaptive-trigger effect, read out of Flydigi's own SDK
# (ForceTriggerControllerCommandDInput in Flydigi.ControllerSdk.dll, inside
# Space Station 4.x's single-file bundle) and proved on this pad:
#
#     [5, 160, 1, applyFlag, side, mode, p1..p5]
#
# byte 2 is the constant 1 -- not a length; copying the XInput branch's 6 there
# is what made the first dozen framings fail silently. applyFlag 0 is Flydigi's
# "onlyPreview": the effect engages and the profile in flash is left alone.
#
# Modes are Flydigi's AdapterTriggerType: 0 normal, 1 race, 2 sniper,
# 3 recoil, 4 lock, 5 vibration. stroke is on a 0..192 travel scale -- that is
# the range Space Station's own sliders cover; the pad accepts more, and 224
# was measured here to engage at 252 of 255.
#
# The enum names are not what the modes DO, and Flydigi's own UI labels for 2
# and 3 are crossed against them. What each one is, measured:
#
#   1 race    constant resistance from `stroke` to the end of the pull.
#   2 sniper  a VIBRATION past `stroke` -- a rattle. Frequency 10 felt like a
#             machine gun, 30 like a buzz. This is the machine-gun effect.
#   3 recoil  a band of resistance that GIVES WAY once -- a gun's break, not a
#             kick. It reaches the whole pull: 140 + 60 was measured to give
#             way at 188 of 255. An earlier note here claimed the break could
#             not be pushed past the middle, and that was simply wrong.
#   4 lock    a hard stop, and the reported axis stops with it.
#   5         never sent by Flydigi's own software and not identified here.
#
# Parameter names per mode, from openflydigi's PROTOCOL.md (CC0-1.0):
#
#   1 race    stroke, resistance, matchStroke
#   2 sniper  stroke, pressureLevel, strength, frequency, matchStroke
#   3 recoil  stroke, recoilStroke, strength, 0, matchStroke
#   4 lock    stroke, strength (255 in every call Flydigi makes), matchStroke
CMD_FORCE_TRIGGER = 160
SIDE_LEFT, SIDE_RIGHT = 1, 2
TRIGGER_MODE_NORMAL, TRIGGER_MODE_RACE = 0, 1
TRIGGER_MODE_SNIPER, TRIGGER_MODE_RECOIL = 2, 3
TRIGGER_MODE_LOCK, TRIGGER_MODE_VIBRATION = 4, 5
CMD_LEN = 12

# Measured. Slow and fast 360 deg turns agreed within 2% on yaw, so the firmware
# does not clip the top of the range. Pitch and roll are anchored by the
# accelerometer's own sweep through gravity (365 and 359 degrees), which is
# independent of how accurately a hand turn was made.
GYRO_DEG_PER_LSB = {"pitch": 0.377, "yaw": 0.400, "roll": 0.114}

# Accelerometer, from an axis-aligned ellipsoid fit over 614k resting samples in
# three separate captures: the only physical constraint used is that gravity has
# the same length in every orientation. Residual |a| came out 1.0000 with a
# standard deviation of 0.0024, so the axes are pinned, not guessed.
#
# The Y offset of -98 also means the pad reads about +0.12 g on Y while lying
# "flat", i.e. it rests tilted back some 7 degrees on its curved underside. That
# is real and is left in: it is the pad's attitude, not an error to subtract.
ACCEL_LSB_PER_G = (792.2, 803.5, 792.2)
ACCEL_BIAS = (-6.1, -98.0, 13.0)

# Gyro signs, per axis, settled in a game -- not derived. The pad's own axes
# disagree with each other (a full turn about X integrated to -365.4 deg while
# gravity swept -365.1: same sign where opposite was required), and that says
# nothing about how they should land in the consumer's frame.
GYRO_SIGN = {"pitch": 1, "yaw": 1, "roll": -1}

# Battery is a LEVEL, not a percentage: Flydigi report 0..5 steps, with 6 as the
# "charging" sentinel. Reading it as a percentage is why this pad looked like it
# was at 4% for a whole session while its own display showed nearly full.
BATTERY_MAX_LEVEL = 5
BATTERY_CHARGING = 6

CONNECTION = {0: "dongle", 1: "wired", 2: "wireless", 3: "bluetooth"}


def _s16(lo, hi):
    v = lo | (hi << 8)
    return v - 65536 if v & 0x8000 else v


def find_vendor_device():
    """Open the collection carrying the vendor report, or return None.

    The Linux original matched on the report descriptor prefix `06 a0 ff`
    because all four of the pad's interfaces share `04b4:2412` and a command
    written to the mouse one is accepted silently and does nothing. Windows
    parses the descriptor for us, so the same test is a usage-page comparison:
    0xFFA0 is that prefix, decoded.

    Note the pad's product string is deliberately NOT used. It reads "Flydigi
    VADER3" on the dongle and "Flydigi APEX 4" over a cable -- same hardware.
    """
    collections = hidwin.find_collections(VENDOR_ID, PRODUCT_ID)
    for device in collections.get(VENDOR_USAGE_PAGE, []):
        if device.caps.InputReportByteLength >= REPORT_LEN:
            return device
        device.close()
    for devices in collections.values():
        for device in devices:
            device.close()
    return None


def find_gamepad_device():
    """Open the ordinary gamepad collection (Generic Desktop / Gamepad).

    Buttons and sticks come from here rather than from the vendor stream, for
    the reason the Linux version gives: this collection is self-describing, so
    the physical button order needs no guessing. Only the IMU has to come from
    the vendor interface, because nothing decodes that.
    """
    collections = hidwin.find_collections(VENDOR_ID, PRODUCT_ID)
    keep = None
    for device in collections.get(hidwin.USAGE_PAGE_GENERIC, []):
        if keep is None and device.usage in (hidwin.USAGE_GAMEPAD, 0x04):
            keep = device
        else:
            device.close()
    for page, devices in collections.items():
        if page == hidwin.USAGE_PAGE_GENERIC:
            continue
        for device in devices:
            device.close()
    return keep


def haptic_packet(left, right):
    """Rumble command for the old dialect: one write to the vendor interface."""
    return bytes([CMD_REPORT_ID, CMD_HAPTIC, left & 0xFF, right & 0xFF])


def force_trigger_packet(side, mode, params=(), apply=False):
    """One live trigger effect, for one side. Never side 3 ("both").

    Flydigi's ForceTriggerConfigCommon has one quirk, kept here: a race with no
    start position and matchStroke set gets matchStroke cleared.
    """
    values = [max(0, min(255, int(p))) for p in list(params)[:5]]
    values += [0] * (5 - len(values))
    if mode == TRIGGER_MODE_RACE and values[0] == 0 and values[2] == 1:
        values[2] = 0
    packet = [CMD_REPORT_ID, CMD_FORCE_TRIGGER, 1, 1 if apply else 0,
              side, mode] + values
    return bytes(packet + [0] * (CMD_LEN - len(packet)))


def is_input(data):
    return len(data) >= REPORT_LEN and data[0] == INPUT_REPORT_ID


def command_echo(data):
    """The command this frame is answering, or None for a plain input frame."""
    if not is_input(data):
        return None
    echo = data[CMD_ECHO_OFFSET]
    return echo if echo in (236, 235, 234, 231, 229, 51, 17) else None


def parse_device_info(data):
    """Decode a command-236 reply."""
    level = data[11]
    charging = level == BATTERY_CHARGING
    return {
        "device_type": data[3],
        "mac": data[5:9].hex(":"),
        "firmware": (data[10], data[9]),
        "battery_level": level,
        "battery_charging": charging,
        "battery_percent": None if charging
        else min(100, round(100 * level / BATTERY_MAX_LEVEL)),
        "cpu": data[12],
        "connection": CONNECTION.get(data[13], "unknown(%d)" % data[13]),
        "motion_sensor_type": data[14],
    }


def read_device_info(device, timeout=2.0):
    """Ask the pad who it is. Returns the parsed dict, or None on silence.

    The reply is not a report of its own: it arrives inside the ordinary 0x04
    input stream with the command echoed in byte 15, so this reads the stream
    and filters rather than waiting for an answer that never comes separately.
    """
    device.write(bytes([CMD_REPORT_ID, CMD_GET_DEVICE_INFO] + [0] * 10))
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        data = device.read(100)
        if data and is_input(data) and data[CMD_ECHO_OFFSET] == CMD_GET_DEVICE_INFO:
            return parse_device_info(data)
    return None


# The bytes that carry digital inputs. A button is named by (byte, bit), which
# is how tools/map-buttons.py records what it measures.
BUTTON_BYTES = (7, 8, 9, 10)

# Measured on this pad against the vendor stream, with the ordinary gamepad
# collection silent (see below). Everything here was watched going down and
# coming back up; nothing is inferred from the HID specification, because this
# report is not a HID report -- Windows never parses it.
#
# Why the vendor stream carries the buttons at all, when the Linux version takes
# them from the self-describing gamepad node: on Windows that node sends
# NOTHING. Twenty-five seconds of button mashing produced zero reports from it
# while the vendor interface streamed throughout. So there is no second source
# here, and the bit order has to be measured rather than read off a descriptor.
DPAD_BITS = {"up": (9, 0), "right": (9, 1), "down": (9, 2), "left": (9, 3)}

DEFAULT_BUTTON_BITS = {
    "l2": (10, 4), "r2": (10, 5),       # digital halves of the analogue pulls
    "l3": (10, 6), "r3": (10, 7),
    "home": (8, 3),
}

# The four back paddles, in physical order left to right. The bit order is NOT
# the button order: this is the Linux original's measurement, and the mask 0x3C
# is what makes a stray bit elsewhere in byte 7 harmless.
PADDLE_BITS = ((7, 3), (7, 5), (7, 4), (7, 2))


def bits_set(data, byte_indices=BUTTON_BYTES):
    """Every (byte, bit) currently down, for measuring a button order."""
    found = set()
    for index in byte_indices:
        value = data[index]
        for bit in range(8):
            if value & (1 << bit):
                found.add((index, bit))
    return found


class Reading:
    """One decoded input frame, in physical units."""

    __slots__ = ("gyro_deg_s", "accel_g", "l2", "r2", "paddles", "home", "raw",
                 "left_stick", "right_stick", "dpad")

    def __init__(self, data):
        self.raw = data
        # Sticks are 0..255 with the pad resting on 127 -- one step below the
        # arithmetic middle, measured, not assumed.
        #
        # NOTE, and it is a correction to the Linux notes: [17],[19] is the
        # LEFT stick and [21],[22] the RIGHT, which is the opposite of what
        # PROTOCOL.md says. Tested on hardware here, where the two came out
        # swapped in a game. The Linux relay takes its sticks from evdev and
        # only ever labelled these bytes, so the label was never exercised --
        # which is how it stayed wrong.
        self.left_stick = (data[17], data[19])
        self.right_stick = (data[21], data[22])
        self.dpad = data[9] & 0x0F
        pitch = _s16(data[26], data[27])
        roll = _s16(data[29], data[30])
        yaw = _s16(data[18], data[20])          # discontinuous, low then high
        self.gyro_deg_s = tuple(
            GYRO_SIGN[axis] * value * GYRO_DEG_PER_LSB[axis]
            for axis, value in (("pitch", pitch), ("yaw", yaw), ("roll", roll))
        )
        raw = struct.unpack_from("<3h", data, 11)
        self.accel_g = tuple(
            (raw[i] - ACCEL_BIAS[i]) / ACCEL_LSB_PER_G[i] for i in range(3)
        )
        self.l2 = data[23]
        self.r2 = data[24]
        # Physical order left to right; the bit order is not the button order.
        self.paddles = tuple(bool(data[index] & (1 << bit))
                             for index, bit in PADDLE_BITS)
        self.home = bool(data[8] & 0x08)

    def down(self, where):
        """Is the (byte, bit) this names currently down?"""
        if where is None:
            return False
        index, bit = where
        return bool(self.raw[index] & (1 << bit))
