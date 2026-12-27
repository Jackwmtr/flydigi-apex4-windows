# SPDX-License-Identifier: MIT
"""Per-side translation: the left on `general`, the right still on Flydigi's.

    python -I side_check.py [project-root]
"""
import os
import sys

# The repository root, so the suite runs from anywhere. Override with an
# argument to test a checkout somewhere else.
ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from apex4ds4 import legacy, triggers  # noqa: E402

RACE, RECOIL = legacy.TRIGGER_MODE_RACE, legacy.TRIGGER_MODE_RECOIL


class Effect:
    def __init__(self, side, type_, params):
        self.side, self.type, self.params = side, type_, list(params)

    def key(self):
        return (self.type, tuple(self.params))

    def __repr__(self):
        return "%s %#x %s" % (self.side, self.type, self.params)


def mapped(relay, side, type_, params):
    relay.seen.clear()
    relay.handle([Effect(side, type_, params)])
    mode, packet = relay.wanted[side]
    return mode, list(packet[6:11])


def relay_for(left_general):
    return triggers.TriggerRelay(general=False, general_left=left_general)


# The four effects this game actually sends, as captured in the PULL log.
BRAKE = (0x21, [0xFF, 0x03, 0x24, 0x92, 0x24, 0x09])     # all ten zones
AIM = (0x21, [0x80, 0x03, 0x00, 0x00, 0x20, 0x00])       # the top three
GUN = (0x25, [68, 0, 1])
THROTTLE = (0x21, [0x80, 0x00, 0x00, 0x00, 0x00, 0x00])

old = relay_for(None)        # both sides on Flydigi's table, today's default
new = relay_for(True)        # left on general, right unchanged

fails = []


def check(what, got, want):
    ok = got == want
    print("  %-34s %s %s" % (what, "OK " if ok else "BAD", got))
    if not ok:
        fails.append("%s: got %s, wanted %s" % (what, got, want))


print("today, both sides on Flydigi's table")
check("brake", mapped(old, "left", *BRAKE), (RACE, [140, 10, 0, 0, 0]))
check("aim", mapped(old, "left", *AIM), (RACE, [128, 32, 0, 0, 0]))

print("\nwith the left on general")
brake = mapped(new, "left", *BRAKE)
aim = mapped(new, "left", *AIM)
check("brake starts at the first zone", brake[1][0],
      triggers.STROKE_AT_START)
check("brake is a race", brake[0], RACE)
check("aim starts late", aim[1][0] > 100, True)
check("aim is a race", aim[0], RACE)
check("brake and aim now differ", brake != aim, True)

print("\nthe right side must not move")
for name, (type_, params) in (("gun", GUN), ("throttle", THROTTLE)):
    check(name, mapped(new, "right", type_, params),
          mapped(old, "right", type_, params))

print("\nnull keeps both sides together")
same = relay_for(None)
check("general_left follows general", same.general_left, same.general)
both = triggers.TriggerRelay(general=True, general_left=None)
check("and when general is on too", both.general_left, True)

print("\n%s" % ("ALL OK" if not fails else "FAILED:\n  " + "\n  ".join(fails)))
sys.exit(1 if fails else 0)
