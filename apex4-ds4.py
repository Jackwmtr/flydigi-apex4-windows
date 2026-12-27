#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Flydigi Apex 4 -> virtual PlayStation pad on Windows, with the gyroscope.

    py -3 apex4-ds4.py                 run the relay
    py -3 apex4-ds4.py --backend ds4   fall back to a DualShock 4 via ViGEmBus
    py -3 apex4-ds4.py --dump          decode and print, create no device
    py -3 apex4-ds4.py --check         diagnose the whole chain, change nothing
    py -3 apex4-ds4.py --write-config  write the settings file, then edit it
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apex4ds4 import config, legacy, logfile, relay, vigem, viiper


def check(config_path=None, overrides=None):
    """Report which link in the chain is broken, rather than 'it failed'."""
    problems = 0

    print("1. the pad")
    collections = {}
    try:
        from apex4ds4 import hidwin
        collections = hidwin.find_collections(legacy.VENDOR_ID, legacy.PRODUCT_ID)
    except OSError as exc:
        print("   enumeration failed: %s" % exc)
    if not collections:
        print("   NOT FOUND (%04x:%04x)" % (legacy.VENDOR_ID, legacy.PRODUCT_ID))
        print("   Is the pad on? Is it in its HID mode rather than XInput?")
        problems += 1
    else:
        pages = ", ".join("0x%04X" % page for page in sorted(collections))
        print("   found, usage pages: %s" % pages)
        if legacy.VENDOR_USAGE_PAGE not in collections:
            print("   the vendor collection 0xFFA0 is MISSING -- no gyroscope.")
            print("   Something is hiding it. reWASD hides a pad whenever one")
            print("   of its profiles is applied, and its driver keeps hiding")
            print("   it after the window is closed; HidHide does the same by")
            print("   design. Un-apply the profile, or allow this program in")
            print("   HidHide's list.")
            problems += 1
        for devices in collections.values():
            for device in devices:
                device.close()

    print("\n2. the vendor stream")
    device = legacy.find_vendor_device()
    if device is None:
        print("   cannot open it")
        problems += 1
    else:
        info = legacy.read_device_info(device)
        if info is None:
            print("   opened, but command 236 got no reply")
            problems += 1
        else:
            print("   device type %d (%s), %s, battery %d/5, firmware %s"
                  % (info["device_type"],
                     "Apex 4" if info["device_type"] == legacy.DEVICE_TYPE_APEX4
                     else "NOT an Apex 4 -- the scales here would lie",
                     info["connection"], info["battery_level"],
                     ".".join(str(v) for v in info["firmware"])))
            if info["connection"] == "bluetooth":
                print("   OVER BLUETOOTH THERE IS NO GYROSCOPE AND NO RUMBLE.")
                print("   The pad exposes no vendor interface that way, and it")
                print("   only transmits when an input changes, so rotation")
                print("   alone sends nothing at all. Use the dongle or a cable.")
                problems += 1

        gravity, frames = 0.0, 0
        import time
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            data = device.read(100)
            if data and legacy.is_input(data):
                reading = legacy.Reading(data)
                gravity += sum(a * a for a in reading.accel_g) ** 0.5
                frames += 1
        if frames:
            print("   %d frames in 1 s; gravity reads %.2f g (want 1.00)"
                  % (frames, gravity / frames))
            if abs(gravity / frames - 1.0) > 0.1:
                print("   that is off by more than 10%% -- wrong model?")
                problems += 1
        else:
            print("   no frames arrived in a second")
            problems += 1
        device.close()

    print("\n3. the measured button map")
    settings, source = config.load(config_path)
    settings.update(overrides or {})
    mapped = settings.get("button_bits") or {}
    if not mapped:
        print("   MISSING. The pad's ordinary gamepad collection sends nothing")
        print("   on Windows, so every button comes out of the vendor report,")
        print("   and that report has no descriptor to read an order off.")
        print("   Run: py -3 tools\\map-buttons.py")
        problems += 1
    else:
        want = ("up", "right", "down", "left", "a", "b", "x", "y", "l1", "r1",
                "select", "start", "m1", "m2", "m3", "m4")
        missing = [name for name in want if name not in mapped]
        print("   %d inputs mapped%s"
              % (len(mapped), " (from %s)" % source if source else ""))
        if missing:
            print("   not mapped: %s" % ", ".join(missing))

    backend = str(settings.get("backend", "ds5")).lower()
    print("\n4. the virtual pad (backend: %s)" % backend)

    if backend == "ds5":
        if not viiper.driver_present():
            print("   the usbip-win2 driver is NOT running. It is what")
            print("   attaches VIIPER's device to this machine; without it")
            print("   the pad is created but nothing sees it.")
            print("   Install it: .\\install.ps1 -InstallUsbIp  (then reboot)")
            print("   Or fall back: --backend ds4")
            problems += 1
        else:
            print("   usbip-win2 is running")
            try:
                edge = bool(settings.get("ds5_edge", True))
                pad = viiper.VirtualDS5(edge=edge)
                pad.submit()
                pad.close()
                print("   a virtual %s came up and went away again"
                      % ("DualSense Edge" if edge else "DualSense"))
            except Exception as exc:
                print("   FAILED: %s" % exc)
                problems += 1
    else:
        try:
            pad = vigem.VirtualDS4()
            pad.submit()
            pad.close()
            print("   a virtual DualShock 4 came up and went away again")
        except Exception as exc:
            print("   FAILED: %s" % exc)
            print("   Install ViGEmBus: "
                  "https://github.com/nefarius/ViGEmBus/releases")
            problems += 1

    print("\n%s" % ("all four links are good" if not problems
                    else "%d problem(s) above" % problems))
    return 1 if problems else 0


def dump(seconds):
    device = legacy.find_vendor_device()
    if device is None:
        print("no vendor collection found")
        return 1
    import time
    end = time.monotonic() + seconds
    last = 0.0
    while time.monotonic() < end:
        data = device.read(200)
        if not data or not legacy.is_input(data):
            continue
        now = time.monotonic()
        if now - last < 0.1:
            continue
        last = now
        reading = legacy.Reading(data)
        print("gyro %7.1f %7.1f %7.1f   accel %6.3f %6.3f %6.3f   "
              "L2 %3d R2 %3d  paddles %s %s"
              % (reading.gyro_deg_s + reading.accel_g
                 + (reading.l2, reading.r2,
                    "".join("X" if p else "." for p in reading.paddles),
                    "HOME" if reading.home else "")))
    device.close()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="diagnose the chain and exit")
    parser.add_argument("--dump", nargs="?", type=float, const=10.0,
                        metavar="SECONDS",
                        help="decode and print, create no virtual device")
    parser.add_argument("--write-config", action="store_true",
                        help="write the settings file and exit")
    parser.add_argument("--config", metavar="PATH", help="use this settings file")
    parser.add_argument("--backend", choices=relay.BACKENDS,
                        help="ds5: DualSense Edge via VIIPER (needs "
                             "usbip-win2). ds4: DualShock 4 via ViGEmBus")
    parser.add_argument("--no-edge", action="store_true",
                        help="ds5 only: present a plain DualSense, not an Edge")
    parser.add_argument("--gyro-aim", choices=("off", "stick", "mouse"),
                        help="aim with the gyro here instead of in Steam "
                             "Input, which would cost the adaptive triggers")
    parser.add_argument("--gyro-aim-button", metavar="NAME",
                        help='hold this to aim: l2, r2, m1..m4, or "none"')
    parser.add_argument("--gyro-aim-map", metavar="H,V",
                        help='which gyro axes aim, as "horizontal,vertical". '
                             'A leading minus inverts, e.g. "-yaw,-pitch"')
    parser.add_argument("--gyro-aim-deg-s", type=float, metavar="RATE",
                        help="stick mode: the turn rate that deflects the "
                             "stick fully. LOWER is more sensitive. Tune it "
                             "from here rather than editing the config")
    parser.add_argument("--gyro-aim-sens", type=float, metavar="COUNTS",
                        help="mouse mode: mouse counts per degree turned")
    parser.add_argument("--gyro-aim-game-deadzone", type=float,
                        metavar="FRACTION",
                        help="stick mode: the game's own stick deadzone, "
                             "0..1. The gyro is lifted clear of it. Raise it "
                             "if small movements still do nothing")
    parser.add_argument("--rate", type=int, metavar="HZ",
                        help="output report rate")
    parser.add_argument("--paddles", metavar="A,B,C,D",
                        help="what the four back paddles do, left to right")
    parser.add_argument("--gyro-map", metavar="AXES",
                        help='e.g. "pitch,yaw,-roll"; a minus inverts that axis')
    parser.add_argument("--accel-map", metavar="AXES", help='e.g. "-x,z,y"')
    parser.add_argument("--no-hide", action="store_true",
                        help="do not check that HidHide is hiding the "
                             "physical pad, and do not fix it when running "
                             "elevated")
    parser.add_argument("--no-log", action="store_true",
                        help="do not mirror the output into a log file")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if args.write_config:
        target, written = config.write_default(args.config)
        print("%s %s" % ("wrote" if written else "already exists:", target))
        return 0
    if args.check:
        overrides = {}
        if args.backend:
            overrides["backend"] = args.backend
        if args.no_edge:
            overrides["ds5_edge"] = False
        return check(args.config, overrides)
    if args.dump is not None:
        return dump(args.dump)

    settings, source = config.load(args.config)
    if args.backend:
        settings["backend"] = args.backend
    if args.no_edge:
        settings["ds5_edge"] = False
    if args.gyro_aim:
        settings["gyro_aim"] = args.gyro_aim
    if args.gyro_aim_button:
        settings["gyro_aim_button"] = args.gyro_aim_button
    if args.gyro_aim_map:
        settings["gyro_aim_map"] = args.gyro_aim_map
    if args.gyro_aim_deg_s:
        settings["gyro_aim_stick_deg_s"] = args.gyro_aim_deg_s
    if args.gyro_aim_sens:
        settings["gyro_aim_mouse_sens"] = args.gyro_aim_sens
    if args.gyro_aim_game_deadzone is not None:
        settings["gyro_aim_stick_deadzone"] = args.gyro_aim_game_deadzone
    if args.no_hide:
        settings["hide_pad"] = False
    if args.rate:
        settings["rate_hz"] = args.rate
    if args.paddles:
        settings["paddles"] = [p.strip() for p in args.paddles.split(",")]
    if args.gyro_map:
        settings["gyro_map"] = args.gyro_map
    if args.accel_map:
        settings["accel_map"] = args.accel_map
    if args.verbose:
        settings["verbose"] = True
    if args.no_log:
        settings["log_file"] = False

    # Before the first print, so the log holds the whole run including which
    # settings file was used -- that line is half the diagnosis when someone
    # swears a setting is set.
    log_path = logfile.resolve(settings.get("log_file", True),
                               config.directory())
    if logfile.start(log_path) is not None:
        print("logging to %s" % log_path)
    if source:
        print("settings from %s" % source)

    return relay.Relay(settings).run()


if __name__ == "__main__":
    code = main()
    # libVIIPER is Go, and the Go runtime keeps threads that still want stdout
    # while CPython finalises. That race aborts the interpreter with a lock
    # error AFTER a clean run, which looks exactly like a crash and is not one.
    # By here the device is removed and the server is stopped, so there is
    # nothing left to unwind.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code or 0)
