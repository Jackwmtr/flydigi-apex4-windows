"""Telling an automatic weapon from a pistol by the rattle beside its break.

A game sends the same 0x25 for both. The one thing in its traffic that
separates them is 0x26: an automatic interleaves the rattle with its break
every few seconds, a pistol never sends one. The sequence replayed here is
the one captured from a real game, timestamps and all.
"""
import os
import sys
import time

ROOT = (sys.argv[1] if len(sys.argv) > 1 else
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from apex4ds4 import legacy, triggers as T

ok = True
RECOIL = legacy.TRIGGER_MODE_RECOIL
# What the game actually sent, right trigger, 22:56:55 to 22:57:41.
GUN = [0x44, 0x00, 0x02] + [0] * 7
PISTOL = [0x44, 0x00, 0x01] + [0] * 7
RATTLE = [0xFF, 0x03, 0xDB, 0xB6, 0x6D, 0x1B, 0x00, 0x00, 0x0C, 0x00]
SPAN = [78, 194, 68, 0, 0]       # the whole band, zones 2-6
NARROW = [36, 60, 68, 0, 0]      # a break at the start zone


def check(label, got, want):
    global ok
    good = got == want
    ok = ok and good
    print("%-54s %-24s %s" % (label, got, "ok" if good else
                              "FAIL want %s" % (want,)))


class Clock:
    """A fake monotonic clock, so a 47-second capture runs instantly."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


clock = Clock()
T.time.monotonic = clock            # the relay reads the clock through this


def replay(script, **kwargs):
    """Run (seconds, type, params) through a relay; return the modes sent."""
    relay = T.TriggerRelay(**kwargs)
    out = []
    for at, type_, params in script:
        clock.now = 1000.0 + at
        relay.handle([T.TriggerEffect("right", type_, params)])
        if type_ == 0x25:
            out.append(list(relay.wanted["right"][1][6:11]))
    return out


print("== the captured sequence, automatic then pistol then automatic ==")
# Seconds from 22:56:55. 0x05 lines are left out: they change nothing here.
CAPTURE = [
    (0, 0x25, GUN), (4, 0x26, RATTLE), (6, 0x25, GUN), (9, 0x26, RATTLE),
    (11, 0x25, GUN), (13, 0x26, RATTLE), (18, 0x25, GUN),
    (23, 0x25, PISTOL), (32, 0x25, PISTOL),
    (34, 0x25, GUN), (36, 0x26, RATTLE), (39, 0x25, GUN), (41, 0x25, GUN),
    (45, 0x26, RATTLE), (47, 0x25, GUN),
]
got = replay(CAPTURE)
want = [SPAN,                      # first of the burst, no rattle seen yet
        NARROW, NARROW, NARROW,    # inside the automatic
        SPAN, SPAN,                # the two pistol shots, 10 and 19 s clear
        SPAN,                      # first of the second burst
        NARROW, NARROW, NARROW]    # and the rest of it
check("eight breaks: 6 narrow, and the 2 pistol shots keep the span",
      got, want)
check("every pistol shot got the span", [got[4], got[5]], [SPAN, SPAN])
check("no automatic break after its first got the span",
      [p for p in got[1:4] + got[7:] if p == SPAN], [])

print("\n== the window ==")
check("a break 5 s after a rattle is still automatic",
      replay([(0, 0x26, RATTLE), (5, 0x25, GUN)])[0], NARROW)
check("a break 7 s after one is not",
      replay([(0, 0x26, RATTLE), (7, 0x25, GUN)])[0], SPAN)
check("the window is the measured 6 s", T.AUTOMATIC_WINDOW_S, 6.0)

print("\n== a rattle marks only its own side ==")
relay = T.TriggerRelay()
clock.now = 2000.0
relay.handle([T.TriggerEffect("left", 0x26, RATTLE)])
check("the left rattle leaves the right alone", relay._span_for("right"), True)
check("and marks the left", relay._span_for("left"), False)

print("\n== the settings still reach it ==")
check("automatic_narrow off -> every break keeps the span",
      replay([(0, 0x26, RATTLE), (1, 0x25, GUN)], automatic_narrow=False)[0],
      SPAN)
check("weapon_span off wins over both",
      replay([(0, 0x25, GUN)], weapon_span=False)[0], NARROW)
check("weapon_span off, rattle seen, still narrow",
      replay([(0, 0x26, RATTLE), (1, 0x25, GUN)], weapon_span=False)[0],
      NARROW)

print("\n%s" % ("ALL OK" if ok else "SOMETHING FAILED"))
sys.exit(0 if ok else 1)
