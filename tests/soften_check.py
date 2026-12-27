# SPDX-License-Identifier: MIT
"""Flydigi's table plus the one correction: a wide weapon is not a break."""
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
    print("%-54s %-26s %s"
          % (label, got, "ok" if good else "FAIL want %s" % (want,)))


def through(side, type_, params, weapon_mode=RACE, general=False,
            narrow_break=False):
    relay = T.TriggerRelay(general=general, weapon_mode=weapon_mode,
                           narrow_break=narrow_break)
    relay.handle([T.TriggerEffect(side, type_, hexp(params))])
    mode, packet = relay.wanted[side]
    return mode, list(packet[6:11])


print("== the whole chain, as the relay runs it ==")
check("car gas: Flydigi's break becomes resistance",
      through("right", 0x25, "44 00 01"), (RACE, [1, 68, 0, 0, 0]))
check("... and keeps Flydigi's own start and strength",
      through("right", 0x25, "44 00 01")[1][:2], [1, 68])
check("weapon_mode recoil leaves their break alone",
      through("right", 0x25, "44 00 01", RECOIL),
      (RECOIL, [70, 50, 68, 0, 0]))

print("\n== what it must NOT touch ==")
check("a narrow weapon keeps its break",
      through("right", 0x25, "80 00 01")[0], RECOIL)
check("left 0x25, whose strength Flydigi send as 0",
      through("left", 0x25, "44 00 01"), (RECOIL, [64, 68, 0, 1, 1]))
check("the pistol's 0x21 is Flydigi's again",
      through("right", 0x21, "80 00 00 00 00 00"), (RACE, [1, 1, 0, 0, 0]))
check("the left trigger stays nearly free",
      through("left", 0x21, "f0 03 00 10 29 00"), (RACE, [140, 1, 0, 0, 0]))
check("the heavy left band too",
      through("left", 0x21, "f8 03 00 22 52 09"), (RACE, [140, 10, 0, 0, 0]))
check("right, gun in hand",
      through("right", 0x21, "ff 03 00 00 00 00"), (RACE, [1, 64, 0, 0, 0]))
check("a buzz is not a weapon",
      through("right", 0x06, "1e c8 0a")[0], legacy.TRIGGER_MODE_SNIPER)

print("\n== the pistol, with trigger_narrow_break on ==")
check("zone 7 alone -> a break that gives way at zone 7",
      through("right", 0x21, "80 00 00 00 00 00", narrow_break=True),
      (RECOIL, [138, 60, 68, 0, 0]))
check("two zones is still a notch, placed at its first",
      through("right", 0x21, "c0 00 00 00 00 00", narrow_break=True),
      (RECOIL, [117, 60, 68, 0, 0]))
check("an early zone breaks early",
      through("right", 0x21, "04 00 00 00 00 00", narrow_break=True),
      (RECOIL, [36, 60, 68, 0, 0]))
check("zone 0 falls on the pad's floor",
      through("right", 0x21, "01 00 00 00 00 00", narrow_break=True),
      (RECOIL, [1, 60, 68, 0, 0]))
check("the car's brake is not a break",
      through("left", 0x21, "ff 03 00 00 00 01", narrow_break=True),
      (RACE, [140, 2, 0, 0, 0]))
check("nor the gun-in-hand band",
      through("right", 0x21, "ff 03 00 00 00 00", narrow_break=True),
      (RACE, [1, 64, 0, 0, 0]))
check("0x25 is left to soften_weapon",
      through("right", 0x25, "44 00 01", narrow_break=True),
      (RACE, [1, 68, 0, 0, 0]))
check("off by default: Flydigi's own race survives",
      through("right", 0x21, "80 00 00 00 00 00"), (RACE, [1, 1, 0, 0, 0]))

print("\n== a break is placed where the game asked ==")
check("general, zone 7 -> resistance there, no break",
      T.translate_general(0x21, [0x80, 0, 0, 0, 0, 0]),
      (RACE, [170, 2, 0, 0, 0]))
check("general, zone 7, narrow_break on -> a break there",
      T.translate_general(0x21, [0x80, 0, 0, 0, 0, 0], 1.0, RECOIL, True),
      (RECOIL, [138, 60, 68, 0, 0]))
check("the band is wide enough to be felt", T.BREAK_BAND, 60)

print("\n== the general translation still answers to the same setting ==")
check("general on, wide weapon, race",
      through("right", 0x25, "44 00 01", RACE, general=True),
      (RACE, [78, 11, 0, 0, 0]))

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)
