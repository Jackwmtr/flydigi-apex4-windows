# SPDX-License-Identifier: MIT
"""The left-trigger strength multiplier."""
import os
import sys

# The repository root, so the suite runs from anywhere. Override with an
# argument to test a checkout somewhere else.
ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, ROOT)

from apex4ds4 import legacy, triggers as T                # noqa: E402

ok = True
RACE, RECOIL = legacy.TRIGGER_MODE_RACE, legacy.TRIGGER_MODE_RECOIL


def hexp(text):
    return [int(b, 16) for b in text.split()]


def check(label, got, want):
    global ok
    good = got == want
    ok = ok and good
    print("%-54s %-24s %s"
          % (label, got, "ok" if good else "FAIL want %s" % (want,)))


def through(side, type_, params, left_gain=1.0):
    relay = T.TriggerRelay(general=False, left_gain=left_gain)
    relay.handle([T.TriggerEffect(side, type_, hexp(params))])
    mode, packet = relay.wanted[side]
    return mode, list(packet[6:11])


print("== the left trigger, as this game asks ==")
for params, what in (("ff 03 00 00 00 01", "the car's brake"),
                     ("80 03 00 00 20 00", "aim"),
                     ("c0 03 00 00 44 09", "aim, firmer")):
    plain = through("left", 0x21, params)
    lifted = through("left", 0x21, params, 4.0)
    print("  %-16s %-22s -> %s" % (what, plain, lifted))

check("the brake comes up from 2", through("left", 0x21, "ff 03 00 00 00 01",
                                           4.0), (RACE, [140, 8, 0, 0, 0]))
check("aim comes up from 32", through("left", 0x21, "80 03 00 00 20 00",
                                      4.0), (RACE, [128, 128, 0, 0, 0]))
check("the start is Flydigi's, untouched",
      through("left", 0x21, "80 03 00 00 20 00", 4.0)[1][0], 128)
check("the order between states is kept",
      through("left", 0x21, "ff 03 00 00 00 01", 4.0)[1][1]
      < through("left", 0x21, "80 03 00 00 20 00", 4.0)[1][1], True)

print("\n== what it must not touch ==")
check("the right trigger, same effect",
      through("right", 0x21, "ff 03 00 00 00 00", 4.0),
      (RACE, [1, 64, 0, 0, 0]))
check("the right trigger's break",
      through("right", 0x25, "44 00 01", 4.0), (RECOIL, [70, 50, 68, 0, 0]))
check("a gain of 1.0 changes nothing",
      through("left", 0x21, "80 03 00 00 20 00", 1.0),
      through("left", 0x21, "80 03 00 00 20 00"))
check("an effect cleared to normal stays cleared",
      through("left", 0x05, "00 00 00 00 00 00", 4.0),
      (legacy.TRIGGER_MODE_NORMAL, [0, 0, 0, 0, 0]))
check("a strength of 0 is left alone: multiplying it changes nothing",
      T.scale_strength((RECOIL, [64, 68, 0, 1, 1]), 4.0),
      (RECOIL, [64, 68, 0, 1, 1]))
check("it cannot build a wall",
      T.scale_strength((RACE, [1, 200, 0, 0, 0]), 8.0)[1][1], T.FORCE_MAX)

print("\n== the right parameter, per mode ==")
check("race strength is the second", T.scale_strength((RACE, [10, 20, 0, 0,
                                                              0]), 2.0),
      (RACE, [10, 40, 0, 0, 0]))
check("recoil strength is the third",
      T.scale_strength((RECOIL, [70, 50, 68, 0, 0]), 2.0),
      (RECOIL, [70, 50, 136, 0, 0]))
check("sniper strength is the third",
      T.scale_strength((legacy.TRIGGER_MODE_SNIPER, [10, 1, 30, 10, 0]), 2.0),
      (legacy.TRIGGER_MODE_SNIPER, [10, 1, 60, 10, 0]))
check("normal has none",
      T.scale_strength((legacy.TRIGGER_MODE_NORMAL, [0] * 5), 4.0),
      (legacy.TRIGGER_MODE_NORMAL, [0] * 5))

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)
