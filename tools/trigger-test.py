#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fire adaptive-trigger effects and feel what comes out.

Ported from the Linux project's tools/trigger-test.py. By default it writes
the same USB output report (0x02) a game would, to the VIRTUAL DualSense -- so
it exercises the whole chain: VIIPER's parser, the relay's translation and the
command sent to the pad. Nothing in that path talks to the pad directly.

    trigger-test.py right race 40 180        DS type 0x01: start, strength
    trigger-test.py right recoil 40 60 200   type 0x02: start, end, strength
    trigger-test.py left buzz 30 200 10      type 0x06: frequency, amp, start
    trigger-test.py both off                 type 0x05
    trigger-test.py right raw 0x25 20 0 2    a raw type + up to 10 params

    trigger-test.py sweep                    walk every effect, 3 s each
    trigger-test.py sweep 1.5                ... with a different dwell

The relay must be running. Start it with --verbose and watch its log to see
what each effect was translated to.

Two Flydigi modes cannot be reached this way at all -- their DualSense path
never emits lock or vibration -- so there is a second route for those, which
writes to the PHYSICAL pad instead and needs no virtual one:

    trigger-test.py direct right lock
    trigger-test.py direct left vibration 60 1 200
    trigger-test.py direct both normal       put the triggers back
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import hidwin, legacy, viiper            # noqa: E402

FLAG_RIGHT, FLAG_LEFT = 0x04, 0x08
OFF_FLAGS1 = 1
OFF_RIGHT, OFF_LEFT = 11, 22          # mode byte; the 10 params follow it

NAMED = {"race": 0x01, "recoil": 0x02, "off": 0x05, "buzz": 0x06}

# What the pad itself can be told, past what a DualSense can ask for.
DIRECT_MODES = {"normal": 0, "race": 1, "sniper": 2, "recoil": 3,
                "lock": 4, "vibration": 5}

# Every distinct effect the translation can produce, with the Flydigi mode it
# should come out as. Covers modes 0-3, which is all the DualSense path emits.
SWEEP = [
    ("both", 0x05, [], "off", "normal (0) -- the baseline, triggers free"),
    ("right", 0x01, [40, 180], "race", "race (1) -- resists from 40, firmly"),
    ("left", 0x01, [40, 180], "race", "race (1) on the LEFT trigger"),
    ("right", 0x02, [40, 60, 200], "recoil", "recoil (3) -- a kick at 40-60"),
    ("right", 0x06, [30, 200, 10], "buzz", "sniper (2) -- buzzing resistance"),
    ("right", 0x21, [0], "feedback", "race (1) via DS feedback"),
    ("right", 0x25, [20, 0, 2], "weapon", "recoil (3) via DS weapon"),
    ("right", 0x26, [200, 3, 0, 0, 0, 0, 0, 0, 180], "vibration",
     "sniper (2) via DS vibration"),
    ("right", 0x22, [0x0C, 0x00, 0x24], "bow", "recoil (3) -- our own mapping"),
    ("right", 0x23, [0x0C, 0x00, 0x24, 5], "galloping",
     "sniper (2) -- our own mapping"),
    ("both", 0x05, [], "off", "normal (0) again -- everything released"),
]


def number(text):
    return int(text, 0)


def build_report(side, type_, params):
    block = bytes([type_] + list(params[:10]) + [0] * (10 - len(params[:10])))
    report = bytearray(64)
    report[0] = 0x02
    if side in ("right", "both"):
        report[OFF_FLAGS1] |= FLAG_RIGHT
        report[OFF_RIGHT:OFF_RIGHT + 11] = block
    if side in ("left", "both"):
        report[OFF_FLAGS1] |= FLAG_LEFT
        report[OFF_LEFT:OFF_LEFT + 11] = block
    return bytes(report)


def open_virtual():
    for product in (viiper.DS_PRODUCT_ID_EDGE, viiper.DS_PRODUCT_ID):
        found = hidwin.find_collections(viiper.DS_VENDOR_ID, product)
        if not found:
            continue
        page = 0x01 if 0x01 in found else next(iter(found))
        device = found[page][0]
        for devices in found.values():
            for other in devices:
                if other is not device:
                    other.close()
        return device, product
    raise SystemExit("no virtual DualSense found -- is the relay running?")


def do_direct(argv):
    if len(argv) < 2 or argv[0] not in ("left", "right", "both"):
        raise SystemExit("direct <left|right|both> <%s> [params...]"
                         % "|".join(DIRECT_MODES))
    side, name, params = argv[0], argv[1], [number(v) for v in argv[2:]]
    if name not in DIRECT_MODES:
        raise SystemExit("unknown mode %r; one of %s"
                         % (name, ", ".join(DIRECT_MODES)))
    device = legacy.find_vendor_device()
    if device is None:
        raise SystemExit("no Apex 4 found")
    sides = (("left", "right") if side == "both" else (side,))
    try:
        for one in sides:
            packet = legacy.force_trigger_packet(
                {"left": legacy.SIDE_LEFT, "right": legacy.SIDE_RIGHT}[one],
                DIRECT_MODES[name], params)
            # Sent twice: the pad acknowledges nothing, and the very first
            # effect of a session has been seen not to take.
            for _ in range(2):
                device.write(packet)
                time.sleep(0.01)
            print("%-5s -> mode %d (%s) params %s   [%s]"
                  % (one, DIRECT_MODES[name], name, params, packet.hex(" ")))
    finally:
        device.close()


def do_sweep(dwell):
    device, product = open_virtual()
    print("virtual pad 054C:%04X, %.1f s each. Hold a trigger and feel it.\n"
          % (product, dwell))
    try:
        for side, type_, params, label, expect in SWEEP:
            device.write(build_report(side, type_, params))
            print("  %-6s %-10s type 0x%02X  ->  %s" % (side, label, type_,
                                                        expect))
            time.sleep(dwell)
    except KeyboardInterrupt:
        print("\nstopped -- releasing both triggers")
    finally:
        try:
            device.write(build_report("both", 0x05, []))
        except OSError:
            pass
        device.close()
    print("\nModes 4 (lock) and 5 (vibration) are not in this list because the")
    print("DualSense path never produces them. Try: trigger-test.py direct "
          "right lock")


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == "sweep":
        return do_sweep(float(argv[1]) if len(argv) > 1 else 3.0)
    if argv[0] == "direct":
        return do_direct(argv[1:])
    if len(argv) < 2 or argv[0] not in ("left", "right", "both"):
        raise SystemExit(__doc__)

    side, what, rest = argv[0], argv[1], argv[2:]
    if what == "raw":
        type_, params = number(rest[0]), [number(v) for v in rest[1:]]
    elif what in NAMED:
        type_, params = NAMED[what], [number(v) for v in rest]
    else:
        raise SystemExit("unknown effect %r; one of %s, raw"
                         % (what, ", ".join(NAMED)))

    device, product = open_virtual()
    try:
        device.write(build_report(side, type_, params))
    finally:
        device.close()
    print("054C:%04X: %s type 0x%02X params %s"
          % (product, side, type_, bytes(params[:10]).hex(" ")))


if __name__ == "__main__":
    main(sys.argv[1:])
