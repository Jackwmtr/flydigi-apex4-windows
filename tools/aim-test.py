#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Watch gyro aiming live, with no game in the way.

The point of this tool is to split one question into two. When aiming goes
the wrong way in a game, either the relay is producing the wrong sign or the
game is doing something of its own with the pad -- and from inside the game
those two look identical. Here there is no game: what is printed is exactly
what the virtual DualSense will be told, so a sign that is right here and
wrong in the game is the game's doing.

    py -3 tools\\aim-test.py

Turn the pad right. RIGHT should light up and the bar should fill to the
right. Tilt it nose-up: UP. If a direction is reversed, invert that axis in
gyro_aim_map and run this again.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import aim as aim_mod, config, legacy  # noqa: E402


def bar(value, width=21):
    """A -1..+1 value as a bar with the centre marked."""
    middle = width // 2
    cells = ["-"] * width
    cells[middle] = "|"
    position = int(round(middle + value * middle))
    cells[max(0, min(width - 1, position))] = "#"
    return "".join(cells)


def main():
    settings, source = config.load()
    print("settings from %s" % (source or "the defaults"))
    # This tool is about the conversion, so run it even if the relay is off.
    if str(settings.get("gyro_aim", "off")).lower() == "off":
        settings = dict(settings, gyro_aim="stick")
        print("gyro_aim is off in the config; showing what stick mode would do")
    aim = aim_mod.GyroAim(settings)
    print("map=%s  full scale=%.0f deg/s  deadzone=%.1f deg/s  "
          "game deadzone=%.0f%%"
          % (settings.get("gyro_aim_map", "yaw,-pitch"), aim.full_scale,
             aim.deadzone, aim.stick_deadzone * 100))
    print("the activator button is ignored here, so nothing has to be held")
    print("turn the pad right -> RIGHT; tilt it nose-up -> UP.  Ctrl+C to stop\n")

    pad = legacy.find_vendor_device()
    if pad is None:
        raise SystemExit("no Apex 4 found -- is it on, and is the dongle in?")
    try:
        last = 0.0
        while True:
            # Drain the 1000 Hz stream and keep the newest frame, as the
            # relay does; reading one at a time would fall behind at once.
            reading = None
            while True:
                data = pad.read(0)
                if not data:
                    break
                if legacy.is_input(data) and legacy.command_echo(data) is None:
                    reading = legacy.Reading(data)
            if reading is None:
                time.sleep(0.002)
                continue
            now = time.monotonic()
            if now - last < 0.05:        # 20 Hz is plenty to read by eye
                continue
            last = now
            horizontal, vertical = aim.rates(reading)
            dx, dy = aim._deflection(horizontal, vertical)
            names = []
            if dx > 1:
                names.append("RIGHT")
            elif dx < -1:
                names.append("LEFT")
            if dy < -1:
                names.append("UP")
            elif dy > 1:
                names.append("DOWN")
            sys.stdout.write(
                "\rX %s %+7.1f d/s   Y %s %+7.1f d/s   %-12s"
                % (bar(dx / 127.0), horizontal,
                   bar(dy / 127.0), vertical, " ".join(names)))
            sys.stdout.flush()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        try:
            pad.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
