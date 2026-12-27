#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Watch both collections at once and print whatever changes.

This answers one question: does the ordinary gamepad collection speak at all on
this machine? The vendor stream runs at 1000 Hz regardless, and the Linux
original takes buttons from the gamepad node because that node is
self-describing. If Windows gets nothing there, buttons have to come out of the
vendor report instead -- where they exist, but where the bit order has to be
measured.

Vendor fields shown are the ones the protocol notes name as inputs:
byte 7 paddles, byte 8 Home, bytes 9-10 buttons, 17/19/21/22 sticks,
23/24 analogue triggers.

    py -3 tools\\watch.py [seconds]
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import legacy


def vendor_line(data):
    return ("b7=%02x b8=%02x btn=%02x,%02x  "
            "sticks L=%3d,%3d R=%3d,%3d  trig=%3d,%3d"
            % (data[7], data[8], data[9], data[10],
               data[21], data[22], data[17], data[19],
               data[23], data[24]))


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 25.0

    vendor = legacy.find_vendor_device()
    gamepad = legacy.find_gamepad_device()
    print("vendor  collection: %s" % ("open" if vendor else "MISSING"))
    print("gamepad collection: %s" % ("open" if gamepad else "MISSING"))
    if vendor is None:
        return 1

    print("\nPress buttons, move both sticks, pull both triggers, press the")
    print("paddles on the back and the Home key. %.0f seconds.\n" % seconds)

    end = time.monotonic() + seconds
    last_vendor = None
    gamepad_reports = 0
    last_gamepad = None
    while time.monotonic() < end:
        if gamepad is not None:
            data = gamepad.read(0)
            if data:
                gamepad_reports += 1
                if data != last_gamepad:
                    last_gamepad = data
                    print("GAMEPAD  %s  usages=%s"
                          % (data.hex(" "), gamepad.pressed_usages(data)))
        data = vendor.read(5)
        if not data or not legacy.is_input(data):
            continue
        if legacy.command_echo(data) is not None:
            continue
        line = vendor_line(data)
        if line != last_vendor:
            last_vendor = line
            print("VENDOR   %s" % line)

    print("\ngamepad collection sent %d reports in %.0f s"
          % (gamepad_reports, seconds))
    if gamepad is not None and gamepad_reports == 0:
        print("It is silent. Buttons will have to come from the vendor report.")
    vendor.close()
    if gamepad is not None:
        gamepad.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
