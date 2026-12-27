# SPDX-License-Identifier: MIT
"""Where a mode-3 break gives way, found from the trace, not from the finger.

A break cannot be stopped on: when the resistance yields, the finger lurches
forward. So nothing is asked of the hand except a slow, even pull to the
bottom, several times. The give-way shows in the trace as a sudden jump in
speed, and that is what this reports.

    python -I calib_break2.py <project-root> <stroke> <band> [strength] [side]
"""
import sys
import time
import winsound
from statistics import median

root = sys.argv[1]
# "none" sends no effect at all: the control, to show what the detector finds
# in a bare pull. If it reports a jump in the same place as a real break, the
# jump is the finger, not the pad.
control = sys.argv[2] == "none"
stroke = 0 if control else int(sys.argv[2])
band = int(sys.argv[3])
strength = int(sys.argv[4]) if len(sys.argv) > 4 else 68
side_name = sys.argv[5] if len(sys.argv) > 5 else "right"
window = 25.0
sys.path.insert(0, root)

from apex4ds4 import legacy  # noqa: E402

SIDE = {"left": legacy.SIDE_LEFT, "right": legacy.SIDE_RIGHT}[side_name]
DOWN, UP = 12, 200          # a pull counts once it crosses both
SPAN_S = 0.04               # speed is measured over this much time


def pulls(trace):
    """Split a trace into single pulls: up from DOWN, past UP, back down."""
    out, current, armed = [], [], False
    for stamp, value in trace:
        if value <= DOWN:
            if armed and len(current) > 8:
                out.append(current)
            current, armed = [], False
            continue
        current.append((stamp, value))
        if value >= UP:
            armed = True
    if armed and len(current) > 8:
        out.append(current)
    return out


def give_way(pull):
    """The value where speed jumps most: the moment resistance stopped."""
    best, where = 0.0, None
    for i, (stamp, value) in enumerate(pull):
        j = i
        while j + 1 < len(pull) and pull[j + 1][0] - stamp < SPAN_S:
            j += 1
        if j == i:
            continue
        speed = (pull[j][1] - value) / (pull[j][0] - stamp)
        if speed > best:
            best, where = speed, value
    return where, best


device = legacy.find_vendor_device()
if device is None:
    raise SystemExit("no Apex 4 vendor interface found")

try:
    if control:
        packet = legacy.force_trigger_packet(SIDE, legacy.TRIGGER_MODE_NORMAL)
    else:
        packet = legacy.force_trigger_packet(SIDE, legacy.TRIGGER_MODE_RECOIL,
                                             [stroke, band, strength, 0, 0])
    for _ in range(2):          # the first effect of a session can be lost
        device.write(packet)
        time.sleep(0.01)
    print("CONTROL: no effect at all, %s trigger" % side_name if control
          else "recoil [%d, %d, %d] on the %s trigger"
          % (stroke, band, strength, side_name))
    print("  pull SLOWLY and EVENLY all the way to the bottom, let go,")
    print("  repeat until the low beep. Three or four pulls is plenty.")
    print("  low beep now, 8 s to get ready, high beep starts 25 s")
    sys.stdout.flush()
    winsound.Beep(300, 400)
    time.sleep(8.0)
    winsound.Beep(880, 150)

    trace = []
    end = time.monotonic() + window
    while time.monotonic() < end:
        data = device.read(50)
        if not data or not legacy.is_input(data):
            continue
        reading = legacy.Reading(data)
        trace.append((time.monotonic(),
                      reading.l2 if side_name == "left" else reading.r2))
    winsound.Beep(300, 250)

    for _ in range(2):
        device.write(legacy.force_trigger_packet(SIDE,
                                                 legacy.TRIGGER_MODE_NORMAL))
        time.sleep(0.01)

    # Measured control, no effect at all: a bare pull peaks at 666-1358/s and
    # lands anywhere. A real break came out at 4900-5900/s and within 15 of
    # 255 every time. Anything slower than this is the finger, not the pad.
    # Lowered from 3000 after a break at 188 of 255 came in at 1500-2400/s:
    # that close to the bottom the finger has nowhere left to accelerate, so
    # the same break reads slower. The control's ceiling was 1358/s.
    BREAK_SPEED = 1400
    every = [(v, s) for v, s in (give_way(p) for p in pulls(trace))
             if v is not None]
    for n, (value, speed) in enumerate(every, 1):
        print("   all: pull %2d  %3d of 255  %4.0f/s  %s"
              % (n, value, speed, "BREAK" if speed >= BREAK_SPEED else "-"))
    found = [(v, s) for v, s in every if s >= BREAK_SPEED]
    if not found:
        print("  no complete pull seen -- pull all the way down and release")
    else:
        for n, (value, speed) in enumerate(found, 1):
            print("  pull %d: gave way at %3d of 255 (%2.0f%%), %4.0f/s"
                  % (n, value, value * 100.0 / 255, speed))
        values = [v for v, _ in found]
        print("  median %d of 255 (%.0f%%) over %d pulls"
              % (median(values), median(values) * 100.0 / 255, len(values)))
        print("  a race at stroke %d starts at %d; at %d, %d"
              % (stroke, max(0, round(1.383 * stroke - 54)),
                 stroke + band, max(0, round(1.383 * (stroke + band) - 54))))
finally:
    device.close()
