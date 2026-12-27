# SPDX-License-Identifier: MIT
"""The pad is left alone after a trigger command, by the thread that writes."""
import os
import sys

# The repository root, so the suite runs from anywhere. Override with an
# argument to test a checkout somewhere else.
ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import time

sys.path.insert(0, ROOT)

from apex4ds4 import legacy, relay as R                   # noqa: E402

ok = True


def check(label, got, want):
    global ok
    good = got == want
    ok = ok and good
    print("%-54s %-18s %s"
          % (label, got, "ok" if good else "FAIL want %s" % (want,)))


class Device:
    def __init__(self):
        self.at = []

    def write(self, packet):
        self.at.append((time.monotonic(), bytes(packet)))


device = Device()
writer = R.PadWriter(device)
writer.start()
try:
    left = legacy.force_trigger_packet(legacy.SIDE_LEFT,
                                       legacy.TRIGGER_MODE_RACE, [1, 64])
    right = legacy.force_trigger_packet(legacy.SIDE_RIGHT,
                                        legacy.TRIGGER_MODE_RECOIL,
                                        [70, 50, 68])
    writer.submit("trigger-left", left)
    writer.submit("trigger-right", right)
    for level in range(1, 40):              # a game rumbling in a tight loop
        writer.set_level(level, level)
    time.sleep(1.0)
finally:
    writer.stop()
    writer.join(timeout=2.0)

writes = device.at
sides = [p[4] for _, p in writes if p[1] == legacy.CMD_FORCE_TRIGGER]
check("both sides reached the pad", sorted(sides),
      [legacy.SIDE_LEFT, legacy.SIDE_RIGHT])
check("the rumble got through too",
      any(p[1] == legacy.CMD_HAPTIC for _, p in writes), True)

gaps = []
for (first, packet), (second, _) in zip(writes, writes[1:]):
    if packet[1] == legacy.CMD_FORCE_TRIGGER:
        gaps.append(second - first)
check("nothing follows a trigger command too soon",
      all(gap >= R.QUIET_AFTER_TRIGGER_S * 0.9 for gap in gaps), True)
print("   gaps after a trigger write: %s"
      % ", ".join("%.0f ms" % (gap * 1000) for gap in gaps))

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)
