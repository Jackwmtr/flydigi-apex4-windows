# SPDX-License-Identifier: MIT
"""An effect must reach the pad while the trigger is held.

This file used to assert the opposite -- that a change waits for the finger
to come off. That rule was removed: an automatic weapon alternates a
vibration and a break several times a second with the trigger held down, and
deferring the change took the rattle away and left one long break.
"""
import os
import sys

# The repository root, so the suite runs from anywhere. Override with an
# argument to test a checkout somewhere else.
ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, ROOT)

from apex4ds4 import legacy, triggers as T                # noqa: E402

ok = True


def check(label, got, want):
    global ok
    good = got == want
    ok = ok and good
    print("%-56s %-14s %s"
          % (label, got, "ok" if good else "FAIL want %s" % (want,)))


class Device:
    def __init__(self):
        self.written = []

    def write(self, packet):
        # [id, cmd, 1, apply, side, mode, p1..p5]
        self.written.append(list(packet[4:11]))


# The two effects an automatic weapon alternates in this game: 0x26, which
# Flydigi's table turns into the pad's vibration, and 0x25, a break.
RATTLE = T.TriggerEffect("right", 0x26, [0xff, 0x03, 0xdb, 0xb6, 0x6d, 0x1b,
                                         0, 0, 0x0c, 0])
BREAK = T.TriggerEffect("right", 0x25, [0x44, 0, 0x02, 0, 0, 0])

print("== a change lands with the trigger held down ==")
relay = T.TriggerRelay()
relay.handle([BREAK])
device = Device()
relay.pump(device, 100.0)
check("the first effect goes out", len(device.written), 1)
relay.handle([RATTLE])
relay.pump(device, 100.0 + T.MODE_GAP_S + 0.01)
check("and so does the next one, finger or no finger",
      len(device.written), 2)
check("the pad really got the other mode", device.written[1][1],
      legacy.TRIGGER_MODE_SNIPER)

print("\n== changes are still rationed, which is a hardware cost ==")
relay = T.TriggerRelay()
relay.handle([BREAK])
device = Device()
relay.pump(device, 200.0)
relay.handle([RATTLE])
relay.pump(device, 200.0 + T.MODE_GAP_S / 2)
check("no second change inside MODE_GAP_S", len(device.written), 1)
relay.pump(device, 200.0 + T.MODE_GAP_S + 0.01)
check("but it is not lost, only delayed", len(device.written), 2)

print("\n== alternating effects keep reaching the pad ==")
relay = T.TriggerRelay()
device = Device()
now = 300.0
for turn in range(6):
    relay.handle([RATTLE if turn % 2 else BREAK])
    for _ in range(3):
        now += T.MODE_GAP_S
        relay.pump(device, now)
modes = [row[1] for row in device.written]
check("both modes got through", sorted(set(modes)),
      sorted({legacy.TRIGGER_MODE_RECOIL, legacy.TRIGGER_MODE_SNIPER}))
check("and they alternate rather than one winning",
      len([1 for a, b in zip(modes, modes[1:]) if a != b]) >= 4, True)

print("\n== the deferral is gone, not merely disabled ==")
check("no hold-deferral constant", hasattr(T, "HOLD_DEFER_MAX_S"), False)
check("no finger tracking left behind", hasattr(T.TriggerRelay, "set_held"),
      False)

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)
