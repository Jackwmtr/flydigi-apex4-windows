#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bring up a virtual DS4 and wiggle it, with no pad involved.

Checks the output half on its own: that ViGEmBus accepts the client, that the
extended report is the size the driver expects, and that rumble comes back.
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import vigem


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    print("DS4_REPORT_EX is %d bytes (the driver expects 63)"
          % len(bytes(vigem.DS4ReportEx())))

    pad = vigem.VirtualDS4()
    print("virtual DS4 plugged in; wiggling for %.0f s" % seconds)

    rumbles = []
    pad.on_rumble = lambda large, small, colour: rumbles.append((large, small, colour))

    start = time.monotonic()
    try:
        while True:
            now = time.monotonic() - start
            if now >= seconds:
                break
            phase = now * 2.0
            # A slow circle on the left stick, so the device is visibly alive in
            # any controller test page, plus a swinging gyro yaw.
            pad.set_sticks(int(128 + 110 * math.sin(phase)),
                           int(128 + 110 * math.cos(phase)), 128, 128)
            pad.set_motion((0.0, 200.0 * math.sin(phase), 0.0), (0.0, 0.0, 1.0))
            pad.set_timestamp_us(now * 1e6)
            pad.submit()
            time.sleep(1.0 / 250)
    finally:
        pad.close()

    print("unplugged. rumble callbacks received: %d" % len(rumbles))
    if rumbles:
        print("  last: large=%d small=%d colour=%s" % rumbles[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
