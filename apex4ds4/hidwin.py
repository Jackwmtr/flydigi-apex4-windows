# SPDX-License-Identifier: MIT
"""Windows HID access: enumerate, open, overlapped read, write, descriptor parsing.

This is the Windows counterpart to the Linux original's two input paths. On Linux
those were `hidraw` for the vendor stream and `evdev` for the ordinary gamepad
node; here both are HID device interfaces reached through `CreateFileW`, and the
kernel's evdev decoding is replaced by the `HidP_*` family, which parses a report
against the device's own descriptor.

Reads are overlapped on purpose. The vendor interface streams at 1000 Hz, and a
blocking `ReadFile` in the same thread as everything else would either stall the
output or force a thread per interface; an event handle lets one loop wait on
several devices and still wake up on a timer.

No dependencies: ctypes only.
"""
import ctypes
import ctypes.wintypes as w

setupapi = ctypes.WinDLL("setupapi")
hid = ctypes.WinDLL("hid")
k32 = ctypes.WinDLL("kernel32")

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x01
FILE_SHARE_WRITE = 0x02
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10

ERROR_IO_PENDING = 997
ERROR_IO_INCOMPLETE = 996
WAIT_TIMEOUT = 0x102
WAIT_OBJECT_0 = 0

HIDP_STATUS_SUCCESS = 0x00110000

# Report types for the HidP_* family.
HidP_Input, HidP_Output, HidP_Feature = 0, 1, 2

# The usage pages this project cares about.
USAGE_PAGE_GENERIC = 0x01
USAGE_PAGE_BUTTON = 0x09
USAGE_PAGE_SIMULATION = 0x02
USAGE_PAGE_CONSUMER = 0x0C
USAGE_PAGE_FLYDIGI_VENDOR = 0xFFA0

# Generic Desktop usages, the same axes the Linux note describes as arriving as
# ABS_X/ABS_Y/ABS_Z/ABS_RZ.
USAGE_X, USAGE_Y, USAGE_Z = 0x30, 0x31, 0x32
USAGE_RX, USAGE_RY, USAGE_RZ = 0x33, 0x34, 0x35
USAGE_HAT = 0x39
USAGE_GAMEPAD = 0x05

# Simulation usages for the analogue triggers (ABS_BRAKE / ABS_GAS on Linux).
USAGE_BRAKE, USAGE_ACCELERATOR = 0xC5, 0xC4


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("InterfaceClassGuid", GUID),
                ("Flags", w.DWORD), ("Reserved", ctypes.c_size_t)]


class SP_DEVINFO_DATA(ctypes.Structure):
    """The device BEHIND an interface, which is what HidHide addresses.

    An interface path and a device instance id are not the same thing and
    HidHide only honours the second: a list entry holding the interface's
    symbolic link was measured here to hide nothing at all while every status
    the tool prints said it was working.
    """
    _fields_ = [("cbSize", w.DWORD), ("ClassGuid", GUID),
                ("DevInst", w.DWORD), ("Reserved", ctypes.c_size_t)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", w.ULONG), ("VendorID", w.USHORT),
                ("ProductID", w.USHORT), ("VersionNumber", w.USHORT)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", w.USHORT), ("UsagePage", w.USHORT),
                ("InputReportByteLength", w.USHORT),
                ("OutputReportByteLength", w.USHORT),
                ("FeatureReportByteLength", w.USHORT),
                ("Reserved", w.USHORT * 17),
                ("NumberLinkCollectionNodes", w.USHORT),
                ("NumberInputButtonCaps", w.USHORT),
                ("NumberInputValueCaps", w.USHORT),
                ("NumberInputDataIndices", w.USHORT),
                ("NumberOutputButtonCaps", w.USHORT),
                ("NumberOutputValueCaps", w.USHORT),
                ("NumberOutputDataIndices", w.USHORT),
                ("NumberFeatureButtonCaps", w.USHORT),
                ("NumberFeatureValueCaps", w.USHORT),
                ("NumberFeatureDataIndices", w.USHORT)]


class HIDP_VALUE_CAPS(ctypes.Structure):
    """One declared value (an axis) in the report descriptor.

    `LogicalMin`/`LogicalMax` are the point of this structure: they are the exact
    Windows equivalent of the `EVIOCGABS` call the Linux version insists on, and
    for the same reason. The Apex 4 reports sticks as 0..255 through its dongle
    and -128..127 over Bluetooth, so a hard-coded neutral of 128 pins the sticks
    to a corner on one of the two. The range has to be read, never assumed.
    """
    _fields_ = [("UsagePage", w.USHORT), ("ReportID", ctypes.c_ubyte),
                ("IsAlias", ctypes.c_ubyte), ("BitField", w.USHORT),
                ("LinkCollection", w.USHORT), ("LinkUsage", w.USHORT),
                ("LinkUsagePage", w.USHORT), ("IsRange", ctypes.c_ubyte),
                ("IsStringRange", ctypes.c_ubyte),
                ("IsDesignatorRange", ctypes.c_ubyte),
                ("IsAbsolute", ctypes.c_ubyte), ("HasNull", ctypes.c_ubyte),
                ("Reserved", ctypes.c_ubyte), ("BitSize", w.USHORT),
                ("ReportCount", w.USHORT), ("Reserved2", w.USHORT * 5),
                ("UnitsExp", w.ULONG), ("Units", w.ULONG),
                ("LogicalMin", w.LONG), ("LogicalMax", w.LONG),
                ("PhysicalMin", w.LONG), ("PhysicalMax", w.LONG),
                # The Range/NotRange union, as eight USHORTs. For a non-range
                # value, element 0 is the usage; for a range, 0 and 1 are the
                # minimum and maximum.
                ("U", w.USHORT * 8)]

    @property
    def usage(self):
        return self.U[0]

    @property
    def usage_max(self):
        return self.U[1] if self.IsRange else self.U[0]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", w.DWORD), ("OffsetHigh", w.DWORD), ("hEvent", w.HANDLE)]


def _bind():
    setupapi.SetupDiGetClassDevsW.restype = w.HANDLE
    setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), w.LPCWSTR,
                                              w.HWND, w.DWORD]
    setupapi.SetupDiEnumDeviceInterfaces.restype = w.BOOL
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        w.HANDLE, w.LPVOID, ctypes.POINTER(GUID), w.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = w.BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        w.HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), w.LPVOID, w.DWORD,
        ctypes.POINTER(w.DWORD), w.LPVOID]
    setupapi.SetupDiDestroyDeviceInfoList.restype = w.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]
    setupapi.SetupDiGetDeviceInstanceIdW.restype = w.BOOL
    setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
        w.HANDLE, ctypes.POINTER(SP_DEVINFO_DATA), w.LPWSTR, w.DWORD,
        ctypes.POINTER(w.DWORD)]

    k32.CreateFileW.restype = w.HANDLE
    k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD,
                                w.DWORD, w.HANDLE]
    k32.CloseHandle.restype = w.BOOL
    k32.CloseHandle.argtypes = [w.HANDLE]
    k32.ReadFile.restype = w.BOOL
    k32.ReadFile.argtypes = [w.HANDLE, w.LPVOID, w.DWORD,
                             ctypes.POINTER(w.DWORD), ctypes.POINTER(OVERLAPPED)]
    k32.WriteFile.restype = w.BOOL
    k32.WriteFile.argtypes = [w.HANDLE, w.LPVOID, w.DWORD,
                              ctypes.POINTER(w.DWORD), ctypes.POINTER(OVERLAPPED)]
    k32.CreateEventW.restype = w.HANDLE
    k32.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
    k32.WaitForSingleObject.restype = w.DWORD
    k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k32.WaitForMultipleObjects.restype = w.DWORD
    k32.WaitForMultipleObjects.argtypes = [w.DWORD, w.LPVOID, w.BOOL, w.DWORD]
    k32.GetOverlappedResult.restype = w.BOOL
    k32.GetOverlappedResult.argtypes = [w.HANDLE, ctypes.POINTER(OVERLAPPED),
                                        ctypes.POINTER(w.DWORD), w.BOOL]
    k32.CancelIo.restype = w.BOOL
    k32.CancelIo.argtypes = [w.HANDLE]

    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    hid.HidD_GetAttributes.restype = w.BOOL
    hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    hid.HidD_GetPreparsedData.restype = w.BOOL
    hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    hid.HidD_FreePreparsedData.restype = w.BOOL
    hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hid.HidD_GetProductString.restype = w.BOOL
    hid.HidD_GetProductString.argtypes = [w.HANDLE, w.LPVOID, w.ULONG]
    hid.HidD_SetNumInputBuffers.restype = w.BOOL
    hid.HidD_SetNumInputBuffers.argtypes = [w.HANDLE, w.ULONG]
    hid.HidP_GetCaps.restype = ctypes.c_long
    hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    hid.HidP_GetValueCaps.restype = ctypes.c_long
    hid.HidP_GetValueCaps.argtypes = [ctypes.c_int, ctypes.POINTER(HIDP_VALUE_CAPS),
                                      ctypes.POINTER(w.USHORT), ctypes.c_void_p]
    hid.HidP_GetUsageValue.restype = ctypes.c_long
    hid.HidP_GetUsageValue.argtypes = [ctypes.c_int, w.USHORT, w.USHORT, w.USHORT,
                                       ctypes.POINTER(w.ULONG), ctypes.c_void_p,
                                       ctypes.c_char_p, w.ULONG]
    hid.HidP_GetUsages.restype = ctypes.c_long
    hid.HidP_GetUsages.argtypes = [ctypes.c_int, w.USHORT, w.USHORT,
                                   ctypes.POINTER(w.USHORT), ctypes.POINTER(w.ULONG),
                                   ctypes.c_void_p, ctypes.c_char_p, w.ULONG]
    hid.HidP_MaxUsageListLength.restype = w.ULONG
    hid.HidP_MaxUsageListLength.argtypes = [ctypes.c_int, w.USHORT, ctypes.c_void_p]


_bind()


def interfaces():
    """Every present HID interface as (interface path, device instance id).

    Both are needed and they are not interchangeable. Opening a device takes
    the interface path; HidHide takes the instance id. The instance id is
    asked of Windows rather than derived from the path by swapping separators
    -- that transform happens to work today, and is the sort of thing that
    quietly stops working on a device that nests its collections.
    """
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    info = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None,
                                         DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if info == INVALID_HANDLE_VALUE:
        return []
    out, index = [], 0
    detail_header = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
    try:
        while True:
            data = SP_DEVICE_INTERFACE_DATA()
            data.cbSize = ctypes.sizeof(data)
            if not setupapi.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid),
                                                        index, ctypes.byref(data)):
                break
            index += 1
            need = w.DWORD()
            setupapi.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(data), None,
                                                      0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = detail_header
            node = SP_DEVINFO_DATA()
            node.cbSize = ctypes.sizeof(node)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                    info, ctypes.byref(data), buf, need, None, ctypes.byref(node)):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + ctypes.sizeof(w.DWORD))
            instance = ctypes.create_unicode_buffer(512)
            got = w.DWORD()
            if not setupapi.SetupDiGetDeviceInstanceIdW(
                    info, ctypes.byref(node), instance, ctypes.sizeof(instance),
                    ctypes.byref(got)):
                out.append((path, ""))
            else:
                out.append((path, instance.value))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(info)
    return out


def interface_paths():
    """Every present HID device interface path on the system."""
    return [path for path, _ in interfaces()]


def instance_ids(vendor_id, product_id):
    """Device instance ids of one device's HID interfaces, as HidHide wants.

    Matched on the interface path, which carries the ids in plain text, so
    nothing has to be opened. That matters: a collection that is already
    hidden, already open exclusively, or disabled cannot be opened at all,
    and those are exactly the ones worth asking about.
    """
    want = ("vid_%04x" % vendor_id, "pid_%04x" % product_id)
    out = []
    for path, instance in interfaces():
        lowered = path.lower()
        if all(piece in lowered for piece in want) and instance:
            out.append(instance)
    return sorted(set(out))


class HidError(OSError):
    pass


class HidDevice:
    """One opened HID collection, with its descriptor already parsed."""

    def __init__(self, path, write=False, overlapped=True):
        self.path = path
        self.handle = None
        self.preparsed = ctypes.c_void_p()
        self._event = None
        self._ov = None
        self._pending = False

        access = GENERIC_READ | (GENERIC_WRITE if write else 0)
        flags = FILE_FLAG_OVERLAPPED if overlapped else 0
        handle = k32.CreateFileW(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                 None, OPEN_EXISTING, flags, None)
        if handle == INVALID_HANDLE_VALUE:
            raise HidError(k32.GetLastError(), "cannot open %s" % path)
        self.handle = handle

        if not hid.HidD_GetPreparsedData(handle, ctypes.byref(self.preparsed)):
            self.close()
            raise HidError(k32.GetLastError(), "no preparsed data for %s" % path)

        self.caps = HIDP_CAPS()
        if hid.HidP_GetCaps(self.preparsed, ctypes.byref(self.caps)) != HIDP_STATUS_SUCCESS:
            self.close()
            raise HidError(0, "HidP_GetCaps failed for %s" % path)

        self.attrs = HIDD_ATTRIBUTES()
        self.attrs.Size = ctypes.sizeof(self.attrs)
        hid.HidD_GetAttributes(handle, ctypes.byref(self.attrs))

        # A deeper input queue than the default 32. At 1000 Hz a scheduling hiccup
        # of 32 ms would otherwise drop reports, and dropped IMU samples show up
        # as a jerk in aim rather than as an error anywhere.
        hid.HidD_SetNumInputBuffers(handle, 512)

        if overlapped:
            self._event = k32.CreateEventW(None, True, False, None)
            self._ov = OVERLAPPED()
            self._ov.hEvent = self._event
        self._buf = ctypes.create_string_buffer(max(self.caps.InputReportByteLength, 1))

    # -- identity -----------------------------------------------------------

    @property
    def vendor_id(self):
        return self.attrs.VendorID

    @property
    def product_id(self):
        return self.attrs.ProductID

    @property
    def usage_page(self):
        return self.caps.UsagePage

    @property
    def usage(self):
        return self.caps.Usage

    def product_string(self):
        buf = ctypes.create_unicode_buffer(256)
        if hid.HidD_GetProductString(self.handle, buf, ctypes.sizeof(buf)):
            return buf.value
        return ""

    # -- descriptor ---------------------------------------------------------

    def value_caps(self):
        """Every declared input value, so axis ranges come from the device."""
        count = w.USHORT(self.caps.NumberInputValueCaps)
        if not count.value:
            return []
        array = (HIDP_VALUE_CAPS * count.value)()
        status = hid.HidP_GetValueCaps(HidP_Input, array, ctypes.byref(count),
                                       self.preparsed)
        if status != HIDP_STATUS_SUCCESS:
            return []
        return list(array[:count.value])

    def max_usage_list(self, usage_page=USAGE_PAGE_BUTTON):
        return hid.HidP_MaxUsageListLength(HidP_Input, usage_page, self.preparsed)

    # -- report decoding ----------------------------------------------------

    def usage_value(self, usage_page, usage, report):
        """One axis out of a report, as the descriptor declares it."""
        value = w.ULONG()
        status = hid.HidP_GetUsageValue(HidP_Input, usage_page, 0, usage,
                                        ctypes.byref(value), self.preparsed,
                                        report, len(report))
        if status != HIDP_STATUS_SUCCESS:
            return None
        return value.value

    def pressed_usages(self, report, usage_page=USAGE_PAGE_BUTTON):
        """The usages currently down, which for a gamepad means its buttons."""
        length = w.ULONG(self.max_usage_list(usage_page))
        if not length.value:
            return ()
        array = (w.USHORT * length.value)()
        status = hid.HidP_GetUsages(HidP_Input, usage_page, 0, array,
                                    ctypes.byref(length), self.preparsed,
                                    report, len(report))
        if status != HIDP_STATUS_SUCCESS:
            return ()
        return tuple(array[:length.value])

    # -- io -----------------------------------------------------------------

    def start_read(self):
        """Queue an overlapped read if none is outstanding."""
        if self._pending:
            return
        read = w.DWORD()
        ok = k32.ReadFile(self.handle, self._buf, self.caps.InputReportByteLength,
                          ctypes.byref(read), ctypes.byref(self._ov))
        if ok:
            # Completed synchronously; the event is signalled either way.
            self._pending = True
            return
        err = k32.GetLastError()
        if err == ERROR_IO_PENDING:
            self._pending = True
            return
        raise HidError(err, "ReadFile failed on %s" % self.path)

    def finish_read(self, wait_ms=0):
        """Collect a queued read. Returns bytes, or None if it is not ready."""
        if not self._pending:
            return None
        if k32.WaitForSingleObject(self._event, wait_ms) != WAIT_OBJECT_0:
            return None
        read = w.DWORD()
        if not k32.GetOverlappedResult(self.handle, ctypes.byref(self._ov),
                                       ctypes.byref(read), False):
            err = k32.GetLastError()
            if err == ERROR_IO_INCOMPLETE:
                return None
            self._pending = False
            raise HidError(err, "GetOverlappedResult failed on %s" % self.path)
        self._pending = False
        return self._buf.raw[:read.value]

    def read(self, timeout_ms=100):
        """Blocking-ish read of one report: queue, wait, collect."""
        self.start_read()
        return self.finish_read(timeout_ms)

    @property
    def event(self):
        return self._event

    def write(self, payload):
        """Send an output report. `payload` must start with the report id."""
        size = self.caps.OutputReportByteLength or len(payload)
        buf = ctypes.create_string_buffer(bytes(payload).ljust(size, b"\0"), size)
        written = w.DWORD()
        ov = OVERLAPPED()
        ov.hEvent = k32.CreateEventW(None, True, False, None)
        try:
            ok = k32.WriteFile(self.handle, buf, size, ctypes.byref(written),
                               ctypes.byref(ov))
            if not ok:
                err = k32.GetLastError()
                if err != ERROR_IO_PENDING:
                    raise HidError(err, "WriteFile failed on %s" % self.path)
                if k32.WaitForSingleObject(ov.hEvent, 1000) != WAIT_OBJECT_0:
                    k32.CancelIo(self.handle)
                    raise HidError(0, "write timed out on %s" % self.path)
                if not k32.GetOverlappedResult(self.handle, ctypes.byref(ov),
                                               ctypes.byref(written), False):
                    raise HidError(k32.GetLastError(),
                                   "write result failed on %s" % self.path)
            return written.value
        finally:
            k32.CloseHandle(ov.hEvent)

    def close(self):
        if self._pending and self.handle:
            k32.CancelIo(self.handle)
            self._pending = False
        if self.preparsed:
            hid.HidD_FreePreparsedData(self.preparsed)
            self.preparsed = ctypes.c_void_p()
        if self._event:
            k32.CloseHandle(self._event)
            self._event = None
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def find_collections(vendor_id, product_id):
    """Open every collection of one device, keyed by usage page.

    Matching is by vendor and product id and then by **usage page**, never by
    product string: the same pad calls itself "Flydigi VADER3" on the dongle and
    "Flydigi APEX 4" over a cable, which the Linux notes flag explicitly. All
    four of its interfaces share the ids, so the usage page is what separates
    the vendor collection from the gamepad one.
    """
    found = {}
    for path in interface_paths():
        lowered = path.lower()
        if ("vid_%04x" % vendor_id) not in lowered:
            continue
        if ("pid_%04x" % product_id) not in lowered:
            continue
        try:
            device = HidDevice(path, write=True)
        except HidError:
            try:
                device = HidDevice(path, write=False)
            except HidError:
                # The mouse collection refuses to open at all: Windows keeps
                # system mice exclusive. Nothing here needs it.
                continue
        found.setdefault(device.usage_page, []).append(device)
    return found
