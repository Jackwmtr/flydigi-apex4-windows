# SPDX-License-Identifier: MIT
"""Adaptive triggers: DualSense effects from a game -> the Apex 4's own.

Ported from flydigi-apex4-linux's apex4ds5/triggers.py. The translation table
itself is Flydigi's, vendored unchanged in _ds5/trigger_map.py; what lives here
is everything around it that a long-running relay has to get right. Every rule
below was measured on hardware by that project, and none of them is guesswork
worth re-deriving:

* **Every effect goes out with applyFlag 0** (Flydigi's "onlyPreview"). It
  engages the effect without rewriting the stored profile, which matters for
  something a game may send hundreds of times a session -- openflydigi always
  sends 1, and that is the one thing about it not to copy.

* **A live effect is not cleared by anything but an explicit normal.** Measured:
  reloading a profile left a Lock engaged. So the relay sends normal to both
  sides on exit, the same lesson rumble taught, or a game's last Lock outlives
  the relay with nothing left that knows about it.

* **The wanted effect is remembered per side and sent again whenever the
  vendor interface is reopened.** A pad that slept or was switched off may come
  back with or without the effect -- both were seen.

* **Every effect is sent more than once.** The pad acknowledges nothing a relay
  can see. Flydigi's own SDK waits for an ACK and retries three times; blind,
  the equivalent is to repeat. The very first left-trigger effect sent on
  hardware did not take, and the same packet sent again did.

* **Changes are rationed; repeats are not.** Every *change* of effect freezes
  the pad's sticks for ~50 ms -- measured with R2 held and the right stick
  spinning: 349 stick events/s with no effect, 246 with an effect changing five
  times a second, while the *same* packet five times a second cost nothing. So
  a change of mode goes out at once but no two changes closer than MODE_GAP_S;
  a parameter change within one mode waits PARAM_FAST_S if something moved by
  more than a quarter, else PARAM_INTERVAL_S, and then sends whatever is
  newest. A ramp becomes a few steps and the sticks stay live.

What is different on Windows is only where the effects come from. There, a
DualSense output report is read off /dev/uhid and parsed by hand; here VIIPER
has already parsed it, and `viiper.VirtualDS5.trigger_state` holds the mode and
the raw ten parameter bytes for each side. Those are the same bytes -- VIIPER's
own header puts the left trigger's mode at offset 22 of the output report,
which is exactly the `data[22]` Flydigi's table switches on.
"""
import time

from . import legacy
from ._ds5.trigger_map import translate_ds5

SIDES = {"left": legacy.SIDE_LEFT, "right": legacy.SIDE_RIGHT}

# When to repeat an effect after sending it -- repeats of an identical packet
# do not disturb the pad, see above.
SEND_SCHEDULE_S = (0.0, 0.1, 0.5)
# Minimum gap between any two writes to the command channel. A change of
# effect takes the pad ~50 ms, the same 50 ms that shows as frozen sticks;
# at 0.01 s the second side's command landed inside the first's and the two
# sides came out crossed. See also QUIET_AFTER_TRIGGER_S in relay.py, which
# keeps rumble out of the same window.
WRITE_GAP_S = 0.06
# Rationing of changes, see above. Each change costs ~50 ms of frozen sticks.
MODE_GAP_S = 0.1
PARAM_INTERVAL_S = 0.5
PARAM_FAST_S = 0.15
SIGNIFICANT = 0.25             # relative change that earns PARAM_FAST_S

# An effect used to be held frozen under a finger already pulling, for up to
# three seconds, on the theory that re-arming mid-pull spoils a break. That
# was added to cure a game whose effects came out swapped, and the swap turned
# out to be a misreading of which effect belonged to which action, so the
# theory never had anything behind it. Removed after it was measured to do
# harm: an automatic weapon alternates a vibration and a break several times a
# second WITH THE TRIGGER HELD DOWN, and freezing the first of them is exactly
# wrong -- the gun lost its rattle and became one long break.

# DualSense effect type 0x00 is not in Flydigi's table, so their relay leaves
# the trigger as it was. But 0x00 is what a zeroed output report carries, and
# what some titles send to mean "no effect" -- leaving the last Lock standing
# there is worse than clearing one that was never set. Ours, not Flydigi's.
DS5_EFFECT_NONE = 0x00

# Three DualSense effects Flydigi's table has no entry for. The LAYOUTS below
# are not guesses: they are what Nielk1's TriggerEffectGenerator writes (MIT,
# gist 6d54cc2c00d2201ccb8c2720ad7538db), the reference public decoding of the
# DualSense effect buffer. Which Apex 4 mode each one should land on is still
# ours, by feel, and not a translation Flydigi vouched for.
#
#   0x22 bow        p[0:2] = (1<<start)|(1<<end); p[2] bits 0-2 strength-1,
#                   bits 3-5 snapForce-1
#   0x23 galloping  p[0:2] = (1<<start)|(1<<end); p[2] bits 0-2 secondFoot,
#                   bits 3-5 firstFoot; p[3] frequency
#   0x27 machine    p[0:2] = (1<<start)|(1<<end); p[2] bits 0-2 amplitudeA,
#                   bits 3-5 amplitudeB; p[3] frequency, p[4] period
#
# Note what these three share with 0x25 and NOT with 0x21: the mask carries
# exactly two bits, the ends of the band, rather than a run of set zones. Both
# shapes read the same through _zones, which is why translate_extra works.
DS5_EFFECT_BOW = 0x22          # resist from start to end zone, then snap
DS5_EFFECT_GALLOPING = 0x23    # two-beat pulse at a frequency
DS5_EFFECT_MACHINE = 0x27      # alternating amplitudes at a frequency
# Where a `race` actually begins to resist, measured on the pad: the effect
# was applied, the trigger pulled slowly until the resistance was felt, and
# the ANALOGUE value at that point read back off the pad -- no guessing at
# percentages by hand. On the left trigger, strength 32:
#
#     stroke   32   64   96  128  160  192  224
#     axis     20   32   72  124  168  208  252   (of 255)
#
# A straight line through those: axis = 1.386 * stroke - 57. So the stroke
# scale is NOT the 0..192 of Flydigi's own UI -- 224 still works and lands at
# 252 -- and it is offset: anything up to about 41 resists from the very
# beginning, and 225 puts the onset at the end of the pull.
#
# Inverting it gives what this module needs, a stroke for a point on the pull:
# stroke = 0.72 * axis + 41. Checked before it was used: zone 5, half the
# pull, asks for stroke 133 and was measured to engage at 132 of 255.
STROKE_AT_START = 41           # resistance from the first millimetre
STROKE_AT_END = 225            # resistance only at the very bottom
ZONES = 10                     # zones the DualSense divides the pull into
FORCE_LEVELS = 8               # force levels one zone can carry
MIN_STROKE = 1                 # Flydigi's own smallest start; see _stroke

# A DualSense has eight force levels; the Apex 4 takes 1..255. Measured on the
# pad, by feel, at a start of 1 and again at the middle of the pull:
#
#     2    weak from the middle, medium from the start
#     32   medium
#     64   firm all the way to the stop
#
# So the useful part of the pad's range is its bottom fiftieth, and the eight
# levels are spread over that. An earlier floor of 32 put the DualSense's
# LIGHTEST level at what the pad reads as medium, and its top at 200, well past
# firm -- every effect came out as a wall with a different start.
FORCE_GAIN = 1.0
FORCE_FLOOR = 2                # what force level 1 of 8 is worth
FORCE_CEIL = 64                # what level 8 is worth: firm, still not a wall
# The clamp after the gain has multiplied, not part of the mapping above. A
# translated force never reaches 255: at 255 the finger cannot pass and nothing
# of the effect can be felt except the wall. Mode 4 is the mode for a hard
# stop, and a game that wants one asks for it.
FORCE_MAX = 200

# A band this short is a notch rather than resistance across the pull.
NARROW_ZONES = 2
# A break's band. Measured: it is the LENGTH of the resistance, not its
# weight -- a band of 20 reads "shorter, same force" against a band of 60 --
# and it carries the give-way along with it. Under about 40 the finger passes
# it unnoticed; Flydigi's own breaks run 36..200 wide.
BREAK_BAND = 60
# Where a mode-3 break gives way, measured on the right trigger. A break
# cannot be stopped on -- the finger lurches when it yields -- so nothing was
# asked of the hand but a slow even pull to the bottom, many times over, and
# the give-way was found in the trace as the jump in speed. Against a control
# with no effect at all, which peaked at 666-1358/s and landed anywhere, a
# break came in at 3100-5900/s and within a few counts of the same place
# every time.
#
#     stroke  20   60  100  140   60   60   60
#     band    60   60   60   60   20  120  200
#     gives   36   84  132  188   66  102  132   (of 255)
#
# Fitted: axis = 1.26 * stroke + 0.37 * band - 17, no point off by more than
# 7 of 255. Checked on a combination held out of the fit: 100+120 was
# predicted at 153 and measured at 148.
#
# That is where a break GIVES WAY. Where it begins to RESIST is the race law,
# 1.383 * stroke - 54, the same one mode 1 obeys -- measured afterwards and
# not guessed. An earlier note here said mode 3's stroke was its own scale and
# could not be read off mode 1's; the bench below says otherwise.
#
# Both laws at once, on the right trigger, break strength 68:
#
#     stroke   36   70  117   76
#     band     60   50   60  201
#     resists   0   17   42   20   % of the pull  (race law)
#     gives    20   35   60   60   % of the pull  (break law)
#     felt     "срыв на 20, натяг короткий" / "35, подлиннее" /
#              "60, сопротивление на срыве" / "все так как ты написал"
#
# So `stroke` places the START of the resistance and `band` stretches it
# forward to the give-way. Both ends of a break can be aimed, which is what
# makes _break_span possible.
BREAK_STROKE_GAIN = 1.26
BREAK_BAND_GAIN = 0.37
BREAK_OFFSET = -17
# Flydigi's own break, and the only one measured to read as a break in a game
# rather than on a bench. Strength is part of why: at 200 the band stops a
# quickly pulled finger before the give-way, leaving a wall. By the law above
# it gives way at 90 of 255, a third of the way down.
PROVEN_BREAK = (70, 50, 68)
# Every break goes out at that strength. A game's force level is deliberately
# NOT mapped onto it: strength 0 and strength 68 came out the same break, so
# there is nothing measured to map onto.
BREAK_FORCE = PROVEN_BREAK[2]
# Resistance arriving all at once reads as an edge wherever it lands, so a
# throttle starts at the very beginning of the pull, where there is no edge.
PEDAL_START = MIN_STROKE

# The two effects a game actually leans on, and the two the general
# translation below handles. Measured over eight minutes of one game: 149
# effects, every one of them 0x21, 0x25 or "off".
DS5_EFFECT_FEEDBACK = 0x21     # resistance across a band of the pull
DS5_EFFECT_WEAPON = 0x25       # resistance that gives way at a point
GENERAL_TYPES = (DS5_EFFECT_FEEDBACK, DS5_EFFECT_WEAPON)

# The rattle. Not translated here -- Flydigi's table has it, and sends it to
# the pad's own mode 2 -- but it is watched, because its presence is the only
# thing in a game's traffic that tells an automatic weapon from a pistol.
DS5_EFFECT_VIBRATION = 0x26
# How long a rattle marks its side as automatic. Measured in one game: while
# an automatic is in hand the game interleaves 0x26 with 0x25 every 3-5 s,
# and six of its eight breaks fell within 5 s of a rattle. The two that did
# not were the first of a burst, before any rattle had been sent -- those get
# the span and are corrected by the next one.
#
# The gap to the nearest rattle is what matters, not the gap between
# rattles. Pistol fire in the same capture sat 10 and 19 s clear of one.
AUTOMATIC_WINDOW_S = 6.0

# The other way to tell a burst from a single shot: ask the FINGER. A 0x25
# arriving while the trigger is already down would be a re-arm during
# sustained fire; one arriving on a released trigger a shot taken from rest.
#
# MEASURED AND REFUTED, in the one game tested. The reasoning assumed the
# game re-arms its break under a held finger. It does not: it swaps the two
# effects AROUND the pull, sending the rattle as the trigger goes down and
# the break as it comes back up.
#
#     effect   arrivals   at 0-1% of pull   median pull on arrival
#     0x26           15                 0                    100%
#     0x25           38                30                      0%
#
# So the detector almost never fires -- 5 breaks of 38 -- and the rest get
# the span, which is the arrangement that measured worst of all: 71% of
# firing time bottomed out against 32% under the rattle rule.
#
# Kept, switchable and off, because that is one game's habit and another may
# genuinely re-arm mid-burst. Not a default, and not to be made one without
# a capture that shows breaks arriving on a held trigger.
HELD_AT = 64                   # of 255, a quarter of the pull


class TriggerEffect:
    """One side's requested effect, as the DualSense describes it."""

    __slots__ = ("side", "type", "params")

    def __init__(self, side, type_, params):
        self.side = side              # "left" | "right"
        self.type = type_
        self.params = params

    def key(self):
        return (self.side, self.type, bytes(self.params))

    def __repr__(self):
        return ("TriggerEffect(%s, type=0x%02X, params=%s)"
                % (self.side, self.type, bytes(self.params).hex(" ")))


def _zones(p):
    """(first, last) zone index of a DualSense zone mask, or None if empty.

    The mask comes in two shapes, and this reads both. 0x21 and 0x26 set a RUN
    of bits, every zone the effect covers; 0x22, 0x23, 0x25 and 0x27 set just
    TWO, `(1 << start) | (1 << end)`. Either way the lowest bit is where the
    band begins and the highest is where it ends, which is all a caller wants.
    """
    mask = (p[0] | (p[1] << 8)) & 0x3FF
    if not mask:
        return None
    return (mask & -mask).bit_length() - 1, mask.bit_length() - 1


def _stroke(zone):
    """The stroke that makes the pad resist from DualSense zone `zone`.

    Zone 0 is the start of the pull and zone 10 its end, so the stroke runs
    between the two points measured above. The old form, zone * 192 / 10,
    put every onset early: zone 5, half the pull, went out as 96 and was
    measured to engage at 72 of 255, a little over a quarter.
    """
    span = STROKE_AT_END - STROKE_AT_START
    return max(MIN_STROKE, round(STROKE_AT_START + span * zone / ZONES))


def _force(three_bits, gain=FORCE_GAIN, floor=FORCE_FLOOR, ceil=FORCE_CEIL):
    """A packed DualSense force on the pad's 1..255.

    Stored as value-1, so the raw 0 is force level 1 of 8 -- the lightest the
    DualSense can ask for, not nothing. The eight levels are spread between
    `floor` and `ceil`, which are where the pad reads light and firm; the gain
    then firms the whole range up without flattening level against level.
    """
    level = (three_bits & 7) + 1
    span = max(0, ceil - floor)
    value = floor + span * (level - 1) / (FORCE_LEVELS - 1)
    return max(1, min(FORCE_MAX, round(value * gain)))


def _levels(p):
    """The ten 3-bit force levels, packed little-endian across params 2..5."""
    packed = p[2] | (p[3] << 8) | (p[4] << 16) | (p[5] << 24)
    return [(packed >> (3 * i)) & 7 for i in range(ZONES)]


def _break(zone, force, band=BREAK_BAND):
    """A break that gives way at the start of DualSense zone `zone`.

    The stroke is solved from the measured law rather than guessed: see
    BREAK_STROKE_GAIN. An earlier version clamped every break to stroke 20,
    on the belief that the pad could not place one past the middle of the
    pull; 140+60 was later measured to give way at 188 of 255, so it can.
    """
    axis = 255.0 * zone / ZONES
    stroke = (axis - BREAK_OFFSET - BREAK_BAND_GAIN * band) / BREAK_STROKE_GAIN
    return legacy.TRIGGER_MODE_RECOIL, [max(MIN_STROKE, min(255,
                                                            round(stroke))),
                                        band, force, 0, 0]


def _break_span(first, last, force):
    """A break resisting from zone `first` and giving way at zone `last`.

    A DualSense weapon effect names both ends of a band, and the pad can hold
    both: `stroke` sets where the resistance starts, by the race law, and the
    band stretches it forward to the give-way.

    The band is solved for, then handed to _break, which solves the stroke
    back from it -- so the GIVE-WAY is what survives a clamp. That is the
    right thing to lose last: on the bench the give-way point was what the
    hand noticed, and a break whose resistance starts a little late still
    breaks in the right place.
    """
    axis = 255.0 * last / ZONES
    band = ((axis - BREAK_STROKE_GAIN * _stroke(first) - BREAK_OFFSET)
            / BREAK_BAND_GAIN)
    return _break(last, force, max(1, min(255, round(band))))


def translate_general(type_, params, gain=FORCE_GAIN,
                      weapon_mode=legacy.TRIGGER_MODE_RECOIL,
                      narrow_break=False, narrow_from_start=False,
                      weapon_span=True):
    """(mode, params[5]) read out of the DualSense's own layout.

    Flydigi's table is a pattern matcher for byte sequences particular games
    emit, with a fallback for everything else, and the fallback is where most
    real traffic lands. Measured on one game over eight minutes, with the
    fallbacks in charge:

      asked: zones 6-9 (stroke 115-192) at force 2 of 8
      sent:  resist from stroke 140 at strength 1 of 255
      asked: zone 7 only (stroke 134-154) at force 1 of 8
      sent:  resist from stroke 1 at strength 1 of 255

    Position came from constants in the branch rather than from the mask, and
    "strength" was a raw byte of the force PACKING rather than a force. So
    this reads the fields for what they are: the band from the zone mask and
    the strength from the levels inside it.

    The MODE comes from the effect's own type, not from the shape of its band.
    0x21 is Feedback, resistance, and becomes a race however narrow it is;
    0x25 is Weapon, resistance that gives way, and becomes a break. A rule
    that read a one-zone 0x21 as a break was tried here and measured wrong
    twice in the same game -- it put a break on the car's throttle both times.
    It survives only behind trigger_narrow_break, off by default.

    Where a narrow 0x21 should START is a second question, and the answer
    here was Flydigi's: see trigger_narrow_from_start.

    The peak force is used, not the mean: the pad has one strength for the
    whole band, and averaging a ramp flattens what gives it its character.

    What a given shape MEANS is a guess about the game, not a fact about the
    protocol -- see trigger_translation in the config.
    """
    p = list(params) + [0] * 10
    zones = _zones(p)
    if type_ == DS5_EFFECT_FEEDBACK:
        if zones is None:
            # An empty mask is the game asking for nothing, not for silence
            # about it: leaving the last effect standing is how a Lock gets
            # stuck on a trigger nobody asked to lock.
            return legacy.TRIGGER_MODE_NORMAL, [0] * 5
        first, last = zones
        peak = max(_levels(p)[first:last + 1])
        narrow = last - first + 1 <= NARROW_ZONES
        if narrow and narrow_break:
            # Off by default, and for good reason: see trigger_narrow_break.
            # A notch is put where the game asked for it, which it can be --
            # an earlier version clamped every break to stroke 20, believing
            # the pad could not place one past the middle of the pull.
            return _break(first, BREAK_FORCE)
        if narrow and narrow_from_start:
            # Flydigi's own reading of a notch on the right: resistance from
            # the beginning of the pull, their race [1, 1]. Judged better
            # than the game's own placement for one car's throttle, which
            # asks for zone 7 and reads as nothing until two thirds down.
            # The game's force is kept; only the position is overridden.
            return legacy.TRIGGER_MODE_RACE, [_stroke(0), _force(peak, gain),
                                              0, 0, 0]
        return legacy.TRIGGER_MODE_RACE, [_stroke(first), _force(peak, gain),
                                          0, 0, 0]
    if type_ == DS5_EFFECT_WEAPON:
        if zones is None:
            return None
        first, last = zones
        # Reading these two bytes as a zone mask was a guess here once; it is
        # not any more. Nielk1's generator writes 0x25 as
        #     startAndStopZones = (1 << startPosition) | (1 << endPosition)
        #     p[0] = low byte, p[1] = high byte, p[2] = strength - 1
        # so `first` IS the game's start zone and `last` IS its end, and p[2]
        # is a plain strength, not a packed row of ten.
        #
        # BOTH ends are used. An earlier version broke at `first` and threw
        # `last` away, which for the one game measured here -- zones 2-6 --
        # gave way at 20% of the pull. That felt like a gun and was shipped,
        # but it is not what was asked for. Four breaks were then put side by
        # side on the bench against that same request:
        #
        #     [ 36,  60, 68]  gives way at 20%, short pull   (what shipped)
        #     [ 70,  50, 68]  gives way at 35%               (Flydigi's own)
        #     [117,  60, 68]  gives way at 60%, resistance only at the break
        #     [ 76, 201, 68]  resists from 20%, gives way at 60%  <- the ask
        #
        # Every one landed where the laws predicted, and the last was chosen
        # by feel over the first. See _break_span.
        #
        # That choice was made on a PISTOL, which fires from a released
        # trigger. An automatic holds the trigger down and re-arms its 0x25
        # several times a second, so the band sits under a finger that is
        # already inside it -- a different question, and the reason the old
        # behaviour is still one setting away: see trigger_weapon_span.
        #
        # Weapon is resistance that GIVES WAY -- a gun's break -- and mode 3
        # is where Flydigi send it. A game is free to use the effect for
        # something that is not a gun, so a wide band becomes a break only if
        # trigger_weapon_mode says so; a notch always does.
        narrow = last - first + 1 <= NARROW_ZONES
        if narrow or weapon_mode == legacy.TRIGGER_MODE_RECOIL:
            if not weapon_span:
                return _break(first, BREAK_FORCE)
            return _break_span(first, last, BREAK_FORCE)
        return legacy.TRIGGER_MODE_RACE, [_stroke(first), _force(p[2], gain),
                                          0, 0, 0]
    return None


# Which parameter carries the strength, per mode. Race and lock put it
# second, sniper and recoil third; normal has none.
STRENGTH_INDEX = {legacy.TRIGGER_MODE_RACE: 1, legacy.TRIGGER_MODE_LOCK: 1,
                  legacy.TRIGGER_MODE_SNIPER: 2, legacy.TRIGGER_MODE_RECOIL: 2}


def scale_strength(mapped, gain):
    """One effect with its strength multiplied, the rest of it untouched.

    Flydigi put nearly every left-trigger state at the same start, 140 of
    192, within strength 1..10 of 255. Measured on the pad, those strengths
    ARE told apart -- 2 reads weak and 32 medium from the same start -- so a
    gain is a trim, not a rescue. What makes the states feel alike is the
    start they share; trigger_translation_left is the setting for that.

    A strength of 0 is left alone, since multiplying it changes nothing. It is
    not a silent effect: Flydigi's left-side 0x25 branch sends one, and the
    pad still breaks on it.
    """
    mode, values = mapped
    index = STRENGTH_INDEX.get(mode)
    if gain == 1.0 or index is None or not values[index]:
        return mapped
    out = list(values)
    out[index] = max(1, min(FORCE_MAX, round(values[index] * gain)))
    return mode, out


def soften_weapon(type_, params, mapped, weapon_mode):
    """A WIDE `weapon` effect as plain resistance instead of a break.

    Off unless trigger_weapon_mode asks for it. Flydigi send 0x25 to a break,
    which is right for a gun; a game that drives something else with it --
    a throttle, a brake -- wants resistance there instead. A notch keeps its
    break either way.

    Flydigi's own start and strength are kept; only the mode changes, and the
    band length falls away with it. Left untouched when their strength is 0,
    which their left-side 0x25 branch does send: there is no resistance to put
    a start under, and mode 3 at strength 0 still breaks, so turning it into a
    race at strength 0 would be a guess either way.
    """
    if type_ != DS5_EFFECT_WEAPON or weapon_mode != legacy.TRIGGER_MODE_RACE:
        return mapped
    mode, values = mapped
    if mode != legacy.TRIGGER_MODE_RECOIL or values[2] < 1:
        return mapped
    zones = _zones(list(params) + [0] * 10)
    if zones is None or zones[1] - zones[0] + 1 <= NARROW_ZONES:
        return mapped
    return legacy.TRIGGER_MODE_RACE, [min(values[0], PEDAL_START), values[2],
                                      0, 0, 0]


def break_narrow(type_, params, mapped, enabled, gain=FORCE_GAIN):
    """A one- or two-zone `feedback` effect as a break.

    Off by default, and a guess about the game rather than about the
    protocol: Flydigi's fallback sends a notch as `race [1, 1]` -- light even
    resistance from the start of the pull, not a free trigger -- which is one
    reading of a notch, and a break is another. Measured in one game, a single
    zone turned out to be the car's throttle, where a break has no business
    being.

    A wide band is never touched: a brake that gives way is not a brake.
    """
    if not enabled or type_ != DS5_EFFECT_FEEDBACK:
        return mapped
    p = list(params) + [0] * 10
    zones = _zones(p)
    if zones is None:
        return mapped
    first, last = zones
    if last - first + 1 > NARROW_ZONES:
        return mapped
    return _break(first, BREAK_FORCE)


def translate_extra(type_, params, gain=FORCE_GAIN):
    """(mode, params[5]) for the effects Flydigi's table skips, else None."""
    p = list(params) + [0] * 10
    zones = _zones(p)
    if zones is None:
        return None
    first, last = zones
    if type_ == DS5_EFFECT_BOW:
        travel = max(1, _stroke(last) - _stroke(first))
        return 3, [_stroke(first), travel, _force(p[2], gain), 0, 0]
    if type_ in (DS5_EFFECT_GALLOPING, DS5_EFFECT_MACHINE):
        # Two force fields either way: galloping's two feet, machine's two
        # alternating amplitudes. The pad has one strength, so the larger.
        strength = _force(max(p[2] & 7, (p[2] >> 3) & 7), gain)
        return 2, [_stroke(first), 1, strength, max(1, p[3]), 0]
    return None


def normal_packet(side):
    return legacy.force_trigger_packet(SIDES[side], legacy.TRIGGER_MODE_NORMAL)


class TriggerRelay:
    def __init__(self, verbose=False, writer=None,
                 param_interval=PARAM_INTERVAL_S, general=True,
                 force_gain=FORCE_GAIN,
                 weapon_mode=legacy.TRIGGER_MODE_RECOIL,
                 narrow_break=False, left_gain=1.0, general_left=None,
                 narrow_from_start=False, weapon_span=True,
                 automatic_narrow=True, automatic_detect="rattle"):
        self.verbose = verbose
        self.writer = writer
        self.param_interval = param_interval
        self.force_gain = force_gain
        self.weapon_mode = weapon_mode
        self.narrow_break = narrow_break
        self.narrow_from_start = narrow_from_start
        self.weapon_span = weapon_span
        self.automatic_narrow = automatic_narrow
        self.automatic_detect = automatic_detect
        self.rattle_at = {}   # side -> when a 0x26 last arrived there
        self.axis = {}        # side -> the pull as it was on the last frame
        self.left_gain = left_gain
        # Read 0x21 and 0x25 out of the DualSense's own fields rather than
        # letting Flydigi's pattern table guess at them. Switchable because
        # "closer to a real DualSense" is settled by feel in a game, not by
        # argument -- see trigger_translation in the config.
        #
        # Per side, because the two sides of Flydigi's table are not of the
        # same quality. The right one pattern-matches in detail and was right
        # here by feel. The left one throws the zone mask away: every 0x21
        # whose mask reaches the last two zones becomes a race from 140 of 192,
        # whatever the game asked for, so a brake over all ten zones and an aim
        # over the top three arrive identical, both starting at about 70% of
        # the pull. translate_general reads the mask and starts where the game
        # said.
        self.general = general
        self.general_left = general if general_left is None else general_left
        self.seen = {}        # side -> last DualSense effect key, skip repeats
        self.wanted = {}      # side -> (mode, packet) the game last asked for
        self.applied = {}     # side -> (mode, packet) last sent to the pad
        self.changed_at = {}  # side -> when applied[side] was first sent
        self.repeats = {}     # side -> pending repeat times for applied[side]
        self.last_write = 0.0
        self.last_change = 0.0

    def _log(self, text):
        if self.verbose:
            print(text)

    def _write(self, device, side, packet):
        if device is None:
            return False
        # Logged at the write rather than at the translation: a translated
        # effect waits its turn and may be overtaken, so the translation log
        # does not say what the pad holds.
        self._log("pad <- %-5s mode %d params %s"
                  % (side, packet[5], list(packet[6:11])))
        # Through the writer thread while the relay runs, so a trigger write
        # never stalls the loop that feeds the game; directly once it is gone.
        if self.writer is not None:
            self.writer.submit("trigger-" + side, packet)
            return True
        try:
            device.write(packet)
        except OSError as exc:
            print("trigger write failed: %s" % exc)
            return False
        return True

    def note_axis(self, side, value):
        """The current pull, every frame. Feeds the `held` detector."""
        self.axis[side] = value

    def _automatic(self, side):
        """Is this side's 0x25 a re-arm during sustained fire?

        Two signals, and they look at different things.

        `rattle` asks the GAME: an automatic interleaves 0x26 with its break
        every few seconds and a pistol never sends one. Measured and played.
        It keys on Sony's own machine-gun effect rather than on one title's
        byte patterns, but it still assumes the game uses it.

        `held` asks the FINGER and assumes nothing about the game, which
        would make it the better rule if its premise held. It does not, in
        the game measured: see HELD_AT. Off by default for that reason.

        `both` takes either signal, so it is the rattle rule plus whatever
        `held` adds -- in that game, five breaks out of thirty-eight that
        arrived mid-pull.
        """
        how = self.automatic_detect
        by_rattle = by_held = False
        if how in ("rattle", "both"):
            last = self.rattle_at.get(side)
            by_rattle = (last is not None
                         and time.monotonic() - last <= AUTOMATIC_WINDOW_S)
        if how in ("held", "both"):
            by_held = self.axis.get(side, 0) >= HELD_AT
        return by_rattle or by_held

    def _span_for(self, side):
        """Should a 0x25 on this side be given the game's whole band?

        Not if it is a burst. A pistol fires from a released trigger and
        crosses the band once, so the span is right for it and was chosen by
        feel. An automatic holds the trigger down and re-arms its 0x25
        several times a second, and the band then sits under a finger
        already inside it: measured over real fire, the span had the trigger
        bottomed out 54% of the time against 32% without it, and the median
        pull sat at 91% against 74%. It was pushing the finger to the floor,
        which is what "сильнее продавливается" described.

        A game sends the SAME 0x25 for both, so the weapon cannot be read off
        that effect. See _automatic for the two ways round that.
        """
        if not self.weapon_span:
            return False
        if not self.automatic_narrow:
            return True
        return not self._automatic(side)

    def handle(self, effects, left_motor=0):
        """Take in the effects of one DualSense output report; pump() sends."""
        for effect in effects:
            key = effect.key()
            if self.seen.get(effect.side) == key:
                continue
            self.seen[effect.side] = key
            if effect.type == DS5_EFFECT_VIBRATION:
                self.rattle_at[effect.side] = time.monotonic()
            if effect.type == DS5_EFFECT_NONE:
                mapped = (legacy.TRIGGER_MODE_NORMAL, [0] * 5)
            else:
                mapped = None
                general = (self.general_left if effect.side == "left"
                           else self.general)
                if general and effect.type in GENERAL_TYPES:
                    mapped = translate_general(effect.type, effect.params,
                                               self.force_gain,
                                               self.weapon_mode,
                                               self.narrow_break,
                                               self.narrow_from_start,
                                               self._span_for(effect.side))
                if mapped is None:
                    mapped = translate_ds5(effect.side, effect.type,
                                           effect.params, left_motor)
                    if mapped is not None:
                        mapped = soften_weapon(effect.type, effect.params,
                                               mapped, self.weapon_mode)
                        mapped = break_narrow(effect.type, effect.params,
                                              mapped, self.narrow_break,
                                              self.force_gain)
                if mapped is None:
                    mapped = translate_extra(effect.type, effect.params,
                                             self.force_gain)
            if mapped is not None and effect.side == "left":
                mapped = scale_strength(mapped, self.left_gain)
            if mapped is None:
                # Logged regardless of verbosity: an unmapped pattern is a game
                # this relay does not cover yet, and the log is how to find out.
                print("%r -> unmapped, trigger unchanged" % (effect,))
                continue
            mode, params = mapped
            packet = legacy.force_trigger_packet(SIDES[effect.side], mode,
                                                 params)
            # The pull at the instant the effect arrived is logged for every
            # effect, not just a weapon: it is the evidence the `held`
            # detector stands or falls on, and it cannot be recovered later.
            self._log("%r -> mode %d params %s, trigger at %d%%"
                      % (effect, mode, params,
                         round(self.axis.get(effect.side, 0) / 2.55)))
            self.wanted[effect.side] = (mode, packet)

    def _change_allowed(self, side, now):
        """May wanted[side] replace what the pad holds, now?"""
        if now - self.last_change < MODE_GAP_S:
            return False
        applied = self.applied.get(side)
        wanted = self.wanted[side]
        if applied is None or applied[0] != wanted[0]:
            return True                          # a new mode: at once
        since = now - self.changed_at.get(side, 0.0)
        if since >= self.param_interval:
            return True
        # Bytes 6..10 are the five mode parameters. A small absolute floor, so
        # that 1 -> 2 at the very bottom of a ramp is not "a doubling".
        big = any(abs(a - b) > max(SIGNIFICANT * max(a, b), 4)
                  for a, b in zip(applied[1][6:11], wanted[1][6:11]))
        return big and since >= min(PARAM_FAST_S, self.param_interval)

    def pump(self, device, now=None):
        """Send what is due, at most one packet per WRITE_GAP_S.

        Called every loop iteration; cheap when there is nothing to do.
        """
        if device is None:
            return
        now = time.monotonic() if now is None else now
        if now - self.last_write < WRITE_GAP_S:
            return
        for side, wanted in self.wanted.items():
            if (self.applied.get(side) != wanted
                    and self._change_allowed(side, now)):
                if self._write(device, side, wanted[1]):
                    self.applied[side] = wanted
                    self.changed_at[side] = self.last_change = now
                    self.last_write = now
                    self.repeats[side] = [now + d for d in SEND_SCHEDULE_S[1:]]
                return
        for side, times in list(self.repeats.items()):
            if times and times[0] <= now:
                if self._write(device, side, self.applied[side][1]):
                    self.last_write = now
                    times.pop(0)
                return

    def note_pull(self, side, value):
        """Log what is on the trigger at the moment it is pulled.

        With `verbose` on, this is how to find out which effect a game uses
        for what: the pad holds the last effect until the game replaces it,
        so neither the game's traffic nor the relay's own log says which one
        a given action met. Only the pull does.
        """
        applied = self.applied.get(side)
        if applied is None:
            self._log("PULL %s to %d, nothing on the trigger" % (side, value))
            return
        self._log("PULL %s to %d, holding mode %d params %s"
                  % (side, value, applied[0], list(applied[1][6:11])))

    def reopened(self):
        """The vendor interface is new: whatever was sent before went nowhere."""
        for side in self.wanted:
            self._log("re-sending %s trigger effect after reconnect" % side)
        self.applied.clear()
        self.repeats.clear()

    def reset(self, device=None):
        """Forget the game's effects, and clear them on the pad if it is there.

        Used on exit: a Lock left engaged outlives the relay, and then nothing
        running knows about it.
        """
        self.seen.clear()
        self.wanted.clear()
        self.applied.clear()
        self.repeats.clear()
        # Synchronous, unlike everything else here: on exit there is no loop
        # left to pump a queue. Same repeat-and-space rule, so a lost packet
        # cannot leave a Lock behind.
        if device is not None:
            for _ in SEND_SCHEDULE_S:
                for side in SIDES:
                    try:
                        device.write(normal_packet(side))
                    except OSError:
                        return
                    time.sleep(WRITE_GAP_S)

