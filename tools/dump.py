#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Decode the vendor stream and print it in physical units. Creates no device.

The Windows equivalent of `./apex4-ds5 --dump`. Also exercises the command
channel, because a pad that reads but will not answer command 236 means the
relay's rumble and trigger effects would fail silently later.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import legacy


def main():
    device = legacy.find_vendor_device()
    if device is None:
        print("no vendor collection (usage page 0xFFA0) found.")
        print("is the pad connected, and is anything hiding it (reWASD, HidHide)?")
        return 1

    print("vendor collection: %s" % device.path)
    print("  ids       %04x:%04x" % (device.vendor_id, device.product_id))
    print("  product   %r" % device.product_string())
    print("  report    in %d bytes, out %d bytes"
          % (device.caps.InputReportByteLength, device.caps.OutputReportByteLength))

    info = legacy.read_device_info(device)
    if info is None:
        print("\ncommand 236: no reply (the command channel is not answering)")
    else:
        print("\ndevice info (command 236):")
        for key in ("device_type", "mac", "firmware", "battery_level",
                    "battery_charging", "battery_percent", "cpu", "connection",
                    "motion_sensor_type"):
            print("  %-18s %s" % (key, info[key]))
        if info["device_type"] != legacy.DEVICE_TYPE_APEX4:
            print("  NOTE: device type %d is not an Apex 4 (%d). The scales in"
                  % (info["device_type"], legacy.DEVICE_TYPE_APEX4))
            print("        legacy.py are per-model and would quietly lie here.")

    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    print("\nreading for %.1f s -- move and rotate the pad\n" % seconds)
    print("      %-26s %-26s %-9s %s" % ("gyro deg/s (pitch,yaw,roll)",
                                         "accel g (x,y,z)", "|a|", "L2  R2  paddles  home"))

    end = time.monotonic() + seconds
    frames = 0
    last_print = 0.0
    worst = 0.0
    while time.monotonic() < end:
        data = device.read(200)
        if not data or not legacy.is_input(data):
            continue
        frames += 1
        reading = legacy.Reading(data)
        magnitude = sum(a * a for a in reading.accel_g) ** 0.5
        worst = max(worst, abs(magnitude - 1.0))
        now = time.monotonic()
        if now - last_print < 0.25:
            continue
        last_print = now
        print("      %-26s %-26s %-9s %3d %3d  %s  %s"
              % ("%7.1f %7.1f %7.1f" % reading.gyro_deg_s,
                 "%7.3f %7.3f %7.3f" % reading.accel_g,
                 "%.3f" % magnitude,
                 reading.l2, reading.r2,
                 "".join("X" if p else "." for p in reading.paddles),
                 "HOME" if reading.home else "    "))

    print("\n%d frames in %.1f s (%.0f Hz)" % (frames, seconds, frames / seconds))
    print("worst deviation of |a| from 1 g while moving: %.3f" % worst)
    device.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
