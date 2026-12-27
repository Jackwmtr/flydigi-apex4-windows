#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Print what each of the pad's collections declares, and watch it live.

The Windows counterpart to the Linux kit's `apex4-probe.py` plus
`button-watch.py`. Ranges come from the descriptor rather than from a guess,
which is the whole reason the gamepad collection is read through HidP at all.

Run it with no arguments for a static report; add `watch` to see buttons and
axes change as you press them, which is how a button order gets mapped on a pad
this file has never seen.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apex4ds4 import hidwin, legacy

PAGES = {0x01: "Generic Desktop", 0x02: "Simulation", 0x09: "Button",
         0x0C: "Consumer", 0xFFA0: "Vendor (Flydigi IMU)", 0xFFEE: "Vendor (OTA?)"}

GENERIC_USAGES = {0x30: "X", 0x31: "Y", 0x32: "Z", 0x33: "Rx", 0x34: "Ry",
                  0x35: "Rz", 0x36: "Slider", 0x39: "Hat"}
SIMULATION_USAGES = {0xC4: "Accelerator", 0xC5: "Brake"}


def usage_name(page, usage):
    if page == hidwin.USAGE_PAGE_GENERIC:
        return GENERIC_USAGES.get(usage, "0x%02X" % usage)
    if page == hidwin.USAGE_PAGE_SIMULATION:
        return SIMULATION_USAGES.get(usage, "0x%02X" % usage)
    return "0x%02X" % usage


def describe(device):
    print("\n%s" % device.path)
    print("  usage page 0x%04X (%s), usage 0x%02X"
          % (device.usage_page, PAGES.get(device.usage_page, "?"), device.usage))
    print("  product %r" % device.product_string())
    print("  reports: in %d, out %d, feature %d"
          % (device.caps.InputReportByteLength,
             device.caps.OutputReportByteLength,
             device.caps.FeatureReportByteLength))
    buttons = device.max_usage_list()
    if buttons:
        print("  buttons declared: up to %d at once" % buttons)
    caps = device.value_caps()
    if not caps:
        print("  no declared values (a vendor collection usually has none:")
        print("    its report is opaque to Windows, which is why the IMU has")
        print("    to be decoded by hand)")
        return
    print("  values:")
    for cap in caps:
        label = usage_name(cap.UsagePage, cap.usage)
        extra = ""
        if cap.IsRange:
            label = "%s..%s" % (usage_name(cap.UsagePage, cap.usage),
                                usage_name(cap.UsagePage, cap.usage_max))
        if cap.HasNull:
            extra = "  (has null state -- a hat that reports 'centred')"
        print("    page 0x%04X %-14s logical %6d..%-6d  %2d bits%s"
              % (cap.UsagePage, label, cap.LogicalMin, cap.LogicalMax,
                 cap.BitSize, extra))


def watch(device, seconds):
    print("\nwatching for %.0f s -- press buttons and move sticks\n" % seconds)
    caps = [c for c in device.value_caps()]
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        data = device.read(200)
        if not data:
            continue
        pressed = device.pressed_usages(data)
        values = []
        for cap in caps:
            value = device.usage_value(cap.UsagePage, cap.usage, data)
            if value is not None:
                values.append("%s=%d" % (usage_name(cap.UsagePage, cap.usage), value))
        line = "buttons %-28s %s" % (
            ",".join(str(u) for u in pressed) or "-", "  ".join(values))
        if line != last:
            print("  " + line)
            last = line


def main():
    collections = hidwin.find_collections(legacy.VENDOR_ID, legacy.PRODUCT_ID)
    if not collections:
        print("no collections for %04x:%04x -- pad absent, or hidden by "
              "reWASD/HidHide" % (legacy.VENDOR_ID, legacy.PRODUCT_ID))
        return 1

    opened = [d for devices in collections.values() for d in devices]
    for device in sorted(opened, key=lambda d: d.usage_page):
        describe(device)

    if len(sys.argv) > 1 and sys.argv[1] == "watch":
        seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0
        target = None
        for device in opened:
            if device.usage_page == hidwin.USAGE_PAGE_GENERIC:
                target = device
                break
        if target is None:
            print("\nno Generic Desktop collection to watch")
        else:
            watch(target, seconds)

    for device in opened:
        device.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
