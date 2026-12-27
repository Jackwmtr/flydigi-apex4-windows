# SPDX-License-Identifier: MIT
"""Where a race actually starts, read off the pad instead of guessed.

Applies `race [stroke, force]` to one trigger, then watches the analogue
value while the trigger is pulled. Pull slowly until the resistance is felt,
STOP there and hold; the number held is the answer.

    python -I calib_step.py <project-root> <stroke> [side] [seconds]
"""
import sys
import time
import winsound
from collections import Counter

root = sys.argv[1]
stroke = int(sys.argv[2])
side_name = sys.argv[3] if len(sys.argv) > 3 else "left"
window = float(sys.argv[4]) if len(sys.argv) > 4 else 12.0
sys.path.insert(0, root)

from apex4ds4 import legacy  # noqa: E402

SIDE = {"left": legacy.SIDE_LEFT, "right": legacy.SIDE_RIGHT}[side_name]
FORCE = 32          # medium: felt without being a wall
HELD_MIN = 12       # below this the finger is off the trigger

device = legacy.find_vendor_device()
if device is None:
    raise SystemExit("no Apex 4 vendor interface found")

try:
    packet = legacy.force_trigger_packet(SIDE, legacy.TRIGGER_MODE_RACE,
                                         [stroke, FORCE])
    for _ in range(2):          # the first effect of a session can be lost
        device.write(packet)
        time.sleep(0.01)
    print("race [%d, %d] on the %s trigger -- pull to the resistance, stop, "
          "hold" % (stroke, FORCE, side_name))
    print("  low beep now, 10 s to get ready, high beep starts the window")
    sys.stdout.flush()
    winsound.Beep(300, 400)
    time.sleep(10.0)
    winsound.Beep(880, 150)

    samples = []
    end = time.monotonic() + window
    while time.monotonic() < end:
        data = device.read(50)
        if not data or not legacy.is_input(data):
            continue
        value = legacy.Reading(data).l2 if side_name == "left" \
            else legacy.Reading(data).r2
        if value >= HELD_MIN:
            samples.append(value)
    winsound.Beep(300, 250)

    for _ in range(2):
        device.write(legacy.force_trigger_packet(SIDE,
                                                 legacy.TRIGGER_MODE_NORMAL))
        time.sleep(0.01)

    if not samples:
        print("  nothing was pulled")
    else:
        # Where the finger stopped and waited, not the deepest stab at it.
        held, count = Counter(v // 4 * 4 for v in samples).most_common(1)[0]
        print("  held at %d of 255 (%.0f%% of the pull), %d frames; "
              "peak %d" % (held, held * 100.0 / 255, count, max(samples)))
        print("  sent stroke %d: %.0f%% if the scale ends at 192, "
              "%.0f%% if at 255" % (stroke, stroke * 100.0 / 192,
                                    stroke * 100.0 / 255))
finally:
    device.close()
