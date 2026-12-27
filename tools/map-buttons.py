#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ask for each input in turn and record which bit of the vendor report it is.

Measured, not assumed. This report is not a HID report in any sense Windows
understands -- the collection declares one opaque byte and nothing else -- so
there is no descriptor to read a button order off. The Linux version sidesteps
that by taking buttons from the pad's ordinary gamepad node, but on Windows
that node sends nothing at all, so every bit here has to be pressed to be
known.

The paddle order is the reason to be careful rather than clever: pressing M1 to
M4 left to right lights bits 3, 5, 4 and 2, in that order.

    py -3 tools\\map-buttons.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import config, legacy

PROMPTS = [
    ("up", "D-pad UP"),
    ("right", "D-pad RIGHT"),
    ("down", "D-pad DOWN"),
    ("left", "D-pad LEFT"),
    ("a", "A   (bottom face button)"),
    ("b", "B   (right face button)"),
    ("x", "X   (left face button)"),
    ("y", "Y   (top face button)"),
    ("l1", "L1  (left shoulder)"),
    ("r1", "R1  (right shoulder)"),
    ("l2", "L2  (left trigger, pull it fully)"),
    ("r2", "R2  (right trigger, pull it fully)"),
    ("select", "SELECT / Back / the small left button"),
    ("start", "START / Menu / the small right button"),
    ("l3", "L3  (click the LEFT stick straight down)"),
    ("r3", "R3  (click the RIGHT stick straight down)"),
    ("home", "HOME (the Flydigi logo button)"),
    ("m1", "M1  (back paddle, FAR LEFT)"),
    ("m2", "M2  (back paddle, inner left)"),
    ("m3", "M3  (back paddle, inner right)"),
    ("m4", "M4  (back paddle, FAR RIGHT)"),
]


def read_bits(device, timeout_ms=50):
    data = device.read(timeout_ms)
    if not data or not legacy.is_input(data):
        return None
    if legacy.command_echo(data) is not None:
        return None
    return legacy.bits_set(data)


def wait_quiet(device, timeout=6.0):
    """Wait until nothing is held, for two consecutive clean frames."""
    end = time.monotonic() + timeout
    clean = 0
    while time.monotonic() < end:
        bits = read_bits(device)
        if bits is None:
            continue
        clean = clean + 1 if not bits else 0
        if clean >= 2:
            return True
    return False


def wait_press(device, timeout=30.0):
    """The single bit that goes down next, or None."""
    end = time.monotonic() + timeout
    warned = False
    while time.monotonic() < end:
        bits = read_bits(device)
        if not bits:
            continue
        if len(bits) == 1:
            found = next(iter(bits))
            # Let it settle, so a bouncing contact is not read as two inputs.
            time.sleep(0.05)
            return found
        if not warned:
            warned = True
            print("\n      (%d inputs at once: %s -- release everything)"
                  % (len(bits), ", ".join("b%d.%d" % b for b in sorted(bits))),
                  end="", flush=True)
            wait_quiet(device)
    return None


def main():
    device = legacy.find_vendor_device()
    if device is None:
        print("no vendor collection found -- pad absent, or hidden by "
              "reWASD/HidHide")
        return 1

    print("Mapping %r through its vendor report." % device.product_string())
    print("Press each input as it is named, ONE AT A TIME, and let go between.")
    print("Hold nothing else -- not a stick, not a trigger.")
    print("Ctrl+C aborts; nothing is written until the end.\n")

    mapping, seen = {}, {}
    try:
        for key, label in PROMPTS:
            if not wait_quiet(device):
                print("  something is being held down; release it to continue")
                wait_quiet(device, timeout=30.0)
            print("  press  %-42s" % label, end="", flush=True)
            where = wait_press(device)
            if where is None:
                print("timed out -- skipped")
                continue
            if where in seen:
                print("byte %d bit %d, already %r -- skipped"
                      % (where[0], where[1], seen[where]))
                continue
            seen[where] = key
            mapping[key] = list(where)
            print("byte %d bit %d" % where)
    except KeyboardInterrupt:
        print("\ninterrupted -- nothing written")
        device.close()
        return 1

    wait_quiet(device)
    device.close()

    print("\nresult:")
    for key, _ in PROMPTS:
        where = mapping.get(key)
        print("  %-8s %s" % (key, "byte %d bit %d" % tuple(where) if where
                             else "(not mapped)"))

    paddles = [mapping.get(k) for k in ("m1", "m2", "m3", "m4")]
    if all(paddles):
        order = ", ".join("%d" % p[1] for p in paddles)
        print("\npaddle bit order, left to right: %s" % order)
        if order != "3, 5, 4, 2":
            print("  (the Linux measurement was 3, 5, 4, 2 -- yours differs,")
            print("   which is worth knowing and worth keeping)")

    settings, _ = config.load()
    settings["button_bits"] = mapping
    path = config.save(settings)
    print("\nwritten to %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
