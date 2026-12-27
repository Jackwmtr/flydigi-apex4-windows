"""The general trigger translation, against the exact bytes this game sent."""
import os
import sys

# The repository root, so the suite runs from anywhere. Override with an
# argument to test a checkout somewhere else.
ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from apex4ds4 import legacy, triggers as T

ok = True
RACE, RECOIL, NORMAL = (legacy.TRIGGER_MODE_RACE, legacy.TRIGGER_MODE_RECOIL,
                        legacy.TRIGGER_MODE_NORMAL)


def hexp(text):
    return [int(b, 16) for b in text.split()]


def check(label, got, want):
    global ok
    good = got == want
    ok = ok and good
    print("%-56s %-28s %s" % (label, got, "ok" if good else "FAIL want %s" % (want,)))


print("== the force field is value-1, so a stored 0 is force 1 of 8 ==")
check("stored 0 -> lightest, not nothing", T._force(0), 2)
check("stored 1", T._force(1), 11)
check("stored 2", T._force(2), 20)
check("stored 7 -> firm, the top of the measured range", T._force(7), 64)
check("a high gain cannot build a wall", T._force(7, 4.0), 200)
check("every level is told apart from the next",
      sorted(set(T._force(n) for n in range(8))),
      [T._force(n) for n in range(8)])
check("the whole range stays inside what was measured",
      T._force(0) >= 1 and T._force(7) <= T.FORCE_CEIL, True)
check("a break does not take the game's force at all", T.BREAK_FORCE, 68)

print("\n== a break lands where the game asked, by the measured law ==")


def gives_way(mode_params):
    _, v = mode_params
    return (T.BREAK_STROKE_GAIN * v[0] + T.BREAK_BAND_GAIN * v[1]
            + T.BREAK_OFFSET)


for z in range(1, 10):
    asked = 25.5 * z
    check("zone %d asks for %3.0f of 255" % (z, asked),
          abs(gives_way(T._break(z, T.BREAK_FORCE)) - asked) <= 2, True)
check("zone 0 cannot go below the pad's floor",
      T._break(0, T.BREAK_FORCE)[1][0], T.MIN_STROKE)
check("the proven break still gives way a third of the way down",
      round(T.BREAK_STROKE_GAIN * T.PROVEN_BREAK[0]
            + T.BREAK_BAND_GAIN * T.PROVEN_BREAK[1] + T.BREAK_OFFSET), 90)

print("\n== unpacking the ten levels ==")
# c0 03 00 00 44 09: zones 6-9, levels (stored) 1/2/1/1
check("params 2..5 unpack across byte boundaries",
      T._levels(hexp("c0 03 00 00 44 09"))[6:10], [1, 2, 1, 1])
check("zones outside the mask are not consulted",
      T._levels(hexp("80 03 00 00 20 00"))[7], 1)

print("\n== the stroke scale, as measured on the pad ==")
check("zone 0 resists from the first millimetre", T._stroke(0),
      T.STROKE_AT_START)
check("zone 5 is the stroke the bench verified", T._stroke(5), 133)
check("zone 10 is the end of the pull", T._stroke(10), T.STROKE_AT_END)
check("zones are in order and never collapse",
      all(T._stroke(z) < T._stroke(z + 1) for z in range(T.ZONES)), True)
check("nothing is sent past what the pad takes", T._stroke(10) <= 255, True)

print("\n== 0x21, the effects this game actually sent ==")
# Each row: the bytes from the log, and what the band really is.
check("zones 7-9 at force 2 -> race from zone 7",
      T.translate_general(0x21, hexp("80 03 00 00 20 00")),
      (RACE, [170, 11, 0, 0, 0]))
check("zones 6-9, peak force 2 -> race from zone 6",
      T.translate_general(0x21, hexp("c0 03 00 00 44 09")),
      (RACE, [151, 20, 0, 0, 0]))
check("zones 5-9, peak force 2 -> race from zone 5",
      T.translate_general(0x21, hexp("e0 03 00 00 44 49")),
      (RACE, [133, 20, 0, 0, 0]))
check("the whole pull at force 1 -> race from the start",
      T.translate_general(0x21, hexp("ff 03 00 00 00 00")),
      (RACE, [41, 2, 0, 0, 0]))
# The mode comes from the type, not from the band's shape: 0x21 is always
# resistance. Reading a notch as a break put one on the car's throttle twice.
check("zone 7 alone is still resistance, not a break",
      T.translate_general(0x21, hexp("80 00 00 00 00 00")),
      (RACE, [170, 2, 0, 0, 0]))
check("two zones likewise",
      T.translate_general(0x21, hexp("c0 00 00 00 00 00")),
      (RACE, [151, 2, 0, 0, 0]))
check("a notch becomes a break only when asked to",
      T.translate_general(0x21, hexp("80 00 00 00 00 00"), 1.0, RECOIL, True),
      (RECOIL, [138, 60, 68, 0, 0]))
check("or starts from the beginning, when asked that instead",
      T.translate_general(0x21, hexp("80 00 00 00 00 00"), 1.0, RECOIL,
                          False, True),
      (RACE, [41, 2, 0, 0, 0]))
check("the force is kept when the position is overridden",
      T.translate_general(0x21, hexp("80 00 00 00 20 00"), 1.0, RECOIL,
                          False, True)[1][1],
      T.translate_general(0x21, hexp("80 00 00 00 20 00"))[1][1])
check("a break wins over a start, if both are on",
      T.translate_general(0x21, hexp("80 00 00 00 00 00"), 1.0, RECOIL,
                          True, True)[0], RECOIL)
check("a wide band is not touched by it",
      T.translate_general(0x21, hexp("e0 03 00 80 24 00"), 1.0, RECOIL,
                          False, True),
      T.translate_general(0x21, hexp("e0 03 00 80 24 00")))
check("three zones is a band, so resistance",
      T.translate_general(0x21, hexp("e0 00 00 00 00 00"))[0], RACE)
check("an empty mask -> normal, not silence",
      T.translate_general(0x21, hexp("00 00 00 00 00 00")),
      (NORMAL, [0, 0, 0, 0, 0]))

print("\n== 0x25, the pistol ==")
check("0x25 keeps its break by default (Flydigi agree)",
      T.translate_general(0x25, hexp("44 00 01 00 00 00")),
      (RECOIL, [78, 194, 68, 0, 0]))
# Both ends of the band are honoured, not just the start: zones 2-6 means
# resist from 21% of the pull and give way at 60%, which is what the bench
# chose over a break at 20%. The band carries the start, so it is long.
check("both ends of a 0x25 band reach the pad",
      T.translate_general(0x25, hexp("00 03 04")),      # zones 8-9
      (RECOIL, [188, 26, 68, 0, 0]))
check("a band wider than the pad can hold keeps its give-way",
      T.translate_general(0x25, hexp("ff 03 04"))[1][1], 255)
check("weapon_span off brings the old break at the start zone back",
      T.translate_general(0x25, hexp("44 00 01 00 00 00"), 1.0, RECOIL,
                          False, False, False),
      (RECOIL, [36, 60, 68, 0, 0]))
check("the setting reaches the relay",
      T.TriggerRelay(weapon_span=False).weapon_span, False)
check("a wide 0x25 can be made plain resistance instead",
      T.translate_general(0x25, hexp("44 00 01 00 00 00"), 1.0, RACE),
      (RACE, [78, 11, 0, 0, 0]))
check("a narrow 0x25 breaks whatever the setting says",
      T.translate_general(0x25, hexp("80 00 01 00 00 00"), 1.0, RACE)[0],
      RECOIL)
check("empty mask -> leave it to the table",
      T.translate_general(0x25, hexp("00 00 01")), None)

print("\n== it keeps out of everything else ==")
for other in (0x01, 0x02, 0x05, 0x06, 0x22, 0x23, 0x26, 0x27):
    if T.translate_general(other, hexp("ff 03 02")) is not None:
        ok = False
        print("FAIL: it answered for type 0x%02X" % other)
print("types 0x01/02/05/06/22/23/26/27 are not ours            ok")

print("\n== side by side with what the pad was told before ==")
print("%-34s %-30s %s" % ("the game asked for", "Flydigi's table", "general"))
from apex4ds4._ds5.trigger_map import translate_ds5
rows = [
    ("left", "80 03 00 00 20 00", "zones 7-9, force 2"),
    ("left", "c0 03 00 00 44 09", "zones 6-9, force 2"),
    ("left", "ff 03 00 00 00 00", "whole pull, force 1"),
    ("right", "80 00 00 00 00 00", "zone 7 only, force 1"),
    ("right", "ff 03 00 00 00 00", "whole pull, force 1"),
    ("right", "44 00 01 00 00 00", "0x25 zones 2-6, force 2"),
]
for side, params, what in rows:
    p = hexp(params)
    type_ = 0x25 if what.startswith("0x25") else 0x21
    old = translate_ds5(side, type_, p)
    new = T.translate_general(type_, p)
    print("%-5s %-28s %-30s %s" % (side, what, old, new))

print("\n== the switch still reaches the old behaviour ==")
relay = T.TriggerRelay(general=False)
relay.handle([T.TriggerEffect("right", 0x21, hexp("80 00 00 00 00 00"))])
mode, packet = relay.wanted["right"]
check("general=False -> Flydigi's [1, 1]", (mode, list(packet[6:8])),
      (RACE, [1, 1]))
relay = T.TriggerRelay(general=True)
relay.handle([T.TriggerEffect("right", 0x21, hexp("80 00 00 00 00 00"))])
mode, packet = relay.wanted["right"]
check("general=True -> the zone the game named, not Flydigi's stroke 1",
      (mode, list(packet[6:8])), (RACE, [170, 2]))

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)


