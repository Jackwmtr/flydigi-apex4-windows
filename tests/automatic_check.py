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
    """Run a script through a relay and return the break params it sent.

    A step is (seconds, type, params) or (seconds, type, params, axis),
    where axis is where the finger was when the effect arrived. Without
    one the trigger is taken to be at rest.
    """
    relay = T.TriggerRelay(**kwargs)
    out = []
    for step in script:
        at, type_, params = step[0], step[1], step[2]
        clock.now = 1000.0 + at
        relay.note_axis("right", step[3] if len(step) > 3 else 0)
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

print("\n== `held`: ask the finger, not the game ==")
# No rattle anywhere in these: the game says nothing, the finger says it all.
check("a break on a trigger already down is a burst",
      replay([(0, 0x25, GUN, 200)], automatic_detect="held")[0], NARROW)
check("a break on a released trigger is a single shot",
      replay([(0, 0x25, GUN, 0)], automatic_detect="held")[0], SPAN)
check("the line is a quarter of the pull", T.HELD_AT, 64)
check("just under it is still a single shot",
      replay([(0, 0x25, GUN, 63)], automatic_detect="held")[0], SPAN)
check("just over it is a burst",
      replay([(0, 0x25, GUN, 64)], automatic_detect="held")[0], NARROW)
check("`held` ignores the rattle entirely",
      replay([(0, 0x26, RATTLE), (1, 0x25, GUN, 0)],
             automatic_detect="held")[0], SPAN)

print("\n== where the two detectors disagree ==")
# A break that genuinely arrives mid-pull, with no rattle before it. This is
# the case `held` exists for -- and the case the measured game never
# produced, which is why `held` is not the default. See HELD_AT.
check("a break arriving mid-pull is invisible to rattle",
      replay([(0, 0x25, GUN, 220)], automatic_detect="rattle")[0], SPAN)
check("held sees it",
      replay([(0, 0x25, GUN, 220)], automatic_detect="held")[0], NARROW)
# A pistol shot soon after a burst: rattle is stale-but-recent, finger is up.
check("rattle misses a pistol shot 5 s after a burst",
      replay([(0, 0x26, RATTLE), (5, 0x25, PISTOL, 0)],
             automatic_detect="rattle")[0], NARROW)
check("held gets that one right",
      replay([(0, 0x26, RATTLE), (5, 0x25, PISTOL, 0)],
             automatic_detect="held")[0], SPAN)
check("both takes either signal: the mid-pull break",
      replay([(0, 0x25, GUN, 220)], automatic_detect="both")[0], NARROW)
check("both keeps the rattle's reach when the finger is up",
      replay([(0, 0x26, RATTLE), (2, 0x25, GUN, 0)],
             automatic_detect="both")[0], NARROW)

print("\n== what the measured game actually does, and what held makes of it ==")
# Captured with verbose on: the rattle arrives as the trigger goes DOWN and
# the break as it comes back UP. 30 of 38 breaks arrived at 0-1% of the pull.
# So `held` stays silent and the span goes out, which measured worst of all.
BURSTS = [(0, 0x26, RATTLE, 255), (1, 0x25, GUN, 0),
          (3, 0x26, RATTLE, 255), (4, 0x25, GUN, 0),
          (6, 0x26, RATTLE, 255), (7, 0x25, GUN, 2)]
check("held gives the span to every break of it",
      replay(BURSTS, automatic_detect="held"), [SPAN, SPAN, SPAN])
check("rattle gives the narrow break to every one",
      replay(BURSTS, automatic_detect="rattle"), [NARROW, NARROW, NARROW])
check("so does both",
      replay(BURSTS, automatic_detect="both"), [NARROW, NARROW, NARROW])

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
