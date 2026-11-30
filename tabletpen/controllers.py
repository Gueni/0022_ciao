"""Game controllers connected to the PC: what they are (PS5 DualSense, PS4 DualShock, Xbox, Switch Pro,
other), how they're connected and their battery.

* Xbox / XInput pads: Windows' XInput battery info (and they can be made to vibrate).
* PlayStation pads report their battery inside their own input reports: read one report from the HID
  device (shared, read-only – games keep working) and decode it.
"""
import ctypes
import time
from ctypes import wintypes as w

hid = ctypes.WinDLL("hid")
setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("guid", GUID), ("flags", w.DWORD), ("reserved", ctypes.c_size_t)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", w.ULONG), ("VendorID", w.USHORT), ("ProductID", w.USHORT), ("Version", w.USHORT)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", w.USHORT), ("UsagePage", w.USHORT), ("InputReportByteLength", w.USHORT),
                ("OutputReportByteLength", w.USHORT), ("FeatureReportByteLength", w.USHORT),
                ("Reserved", w.USHORT * 17), ("rest", w.USHORT * 10)]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", w.DWORD),
                ("OffsetHigh", w.DWORD), ("hEvent", w.HANDLE)]


setupapi.SetupDiGetClassDevsW.restype = w.HANDLE
setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), w.LPCWSTR, w.HWND, w.DWORD]
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID), w.DWORD,
                                                 ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [w.HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                      ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]
k32.CreateFileW.restype = w.HANDLE
k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
k32.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.POINTER(OVERLAPPED)]
k32.GetOverlappedResultEx.argtypes = [w.HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(w.DWORD), w.DWORD, w.BOOL]
k32.CancelIoEx.argtypes = [w.HANDLE, ctypes.POINTER(OVERLAPPED)]
k32.CloseHandle.argtypes = [w.HANDLE]
k32.CreateEventW.restype = w.HANDLE
hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
hid.HidD_GetProductString.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidD_GetFeature.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
_bat_cache = {}          # device path -> (time, level, charging)
INVALID = w.HANDLE(-1).value

# vendor, product -> (kind, display name)
KNOWN = {
    (0x054C, 0x0CE6): ("ps5", "DualSense (PS5)"), (0x054C, 0x0DF2): ("ps5", "DualSense Edge (PS5)"),
    (0x054C, 0x05C4): ("ps4", "DualShock 4 (PS4)"), (0x054C, 0x09CC): ("ps4", "DualShock 4 (PS4)"),
    (0x054C, 0x0BA0): ("ps4", "DualShock 4 (PS4, wireless adapter)"),
    (0x057E, 0x2009): ("switch", "Switch Pro Controller"),
    (0x057E, 0x2006): ("switch", "Joy-Con (L)"), (0x057E, 0x2007): ("switch", "Joy-Con (R)"),
}


def _hid_paths():
    g = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(g))
    h = setupapi.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)
    out = []
    i = 0
    while True:
        d = SP_DEVICE_INTERFACE_DATA()
        d.cbSize = ctypes.sizeof(d)
        if not setupapi.SetupDiEnumDeviceInterfaces(h, None, ctypes.byref(g), i, ctypes.byref(d)):
            break
        i += 1
        need = w.DWORD()
        setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(d), None, 0, ctypes.byref(need), None)
        buf = ctypes.create_string_buffer(need.value)
        ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = 8
        if setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(d), buf, need, None, None):
            out.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
    setupapi.SetupDiDestroyDeviceInfoList(h)
    return out


def _read_report(handle, size, timeout_ms=250):
    buf = ctypes.create_string_buffer(size)
    ov = OVERLAPPED()
    ov.hEvent = k32.CreateEventW(None, True, False, None)
    try:
        k32.ReadFile(handle, buf, size, None, ctypes.byref(ov))
        n = w.DWORD()
        if k32.GetOverlappedResultEx(handle, ctypes.byref(ov), ctypes.byref(n), timeout_ms, False):
            return buf.raw[:n.value]
        k32.CancelIoEx(handle, ctypes.byref(ov))
        return None
    finally:
        k32.CloseHandle(ov.hEvent)


def _ps_battery(kind, rep, bluetooth):
    """(percent, charging) from one DualShock 4 / DualSense input report, or (None, None)."""
    if not rep:
        return None, None
    rid = rep[0]
    if kind == "ps4":
        i = 30 if rid == 0x01 else 32 if rid == 0x11 else None
        if i is None or len(rep) <= i:
            return None, None
        b = rep[i]
        cable = bool(b & 0x10)
        lvl = b & 0x0F
        return (min(100, lvl * 10) if cable else min(100, lvl * 10 + 5)), cable and lvl < 11
    if kind == "ps5":
        i = 53 if rid == 0x01 and not bluetooth else 54 if rid == 0x31 else None
        if i is None or len(rep) <= i:
            return None, None
        b = rep[i]
        lvl, status = b & 0x0F, b >> 4
        return min(100, lvl * 10 + 5), status == 1
    return None, None


def _ps_level(path, kind, hnd, caps, bt):
    """Battery of a PlayStation pad (cached 30 s). Over Bluetooth a freshly connected pad sends basic
    reports without the battery; reading its calibration once switches it to full reports (exactly what
    Steam does when it's open – games keep working)."""
    c = _bat_cache.get(path)
    if c and time.time() - c[0] < 30:
        return c[1], c[2]
    full = 0x31 if kind == "ps5" else 0x11
    level = charging = None
    switched = False
    for _ in range(60):
        rep = _read_report(hnd, caps.InputReportByteLength, 300)
        if not rep:
            break
        if not bt or rep[0] == full:
            level, charging = _ps_battery(kind, rep, bt)
            break
        if not switched and caps.FeatureReportByteLength:
            switched = True
            fbuf = ctypes.create_string_buffer(caps.FeatureReportByteLength)
            fbuf[0] = 0x05 if kind == "ps5" else 0x02
            h2 = k32.CreateFileW(path, 0xC0000000, 3, None, 3, 0, None)
            if h2 and h2 != INVALID:
                hid.HidD_GetFeature(h2, fbuf, caps.FeatureReportByteLength)
                k32.CloseHandle(h2)
    _bat_cache[path] = (time.time(), level, charging)
    return level, charging


def hid_controllers():
    seen, out = set(), []
    for path in _hid_paths():
        hnd = k32.CreateFileW(path, 0x80000000, 3, None, 3, 0x40000000, None)   # read, shared, overlapped
        if not hnd or hnd == INVALID:
            hnd = k32.CreateFileW(path, 0, 3, None, 3, 0x40000000, None)       # attributes only
            if not hnd or hnd == INVALID:
                continue
        try:
            a = HIDD_ATTRIBUTES()
            a.Size = ctypes.sizeof(a)
            if not hid.HidD_GetAttributes(hnd, ctypes.byref(a)):
                continue
            pp = ctypes.c_void_p()
            caps = HIDP_CAPS()
            if hid.HidD_GetPreparsedData(hnd, ctypes.byref(pp)):
                hid.HidP_GetCaps(pp, ctypes.byref(caps))
                hid.HidD_FreePreparsedData(pp)
            gamepad = caps.UsagePage == 1 and caps.Usage in (4, 5)
            key = (a.VendorID, a.ProductID)
            if not gamepad and key not in KNOWN:
                continue
            bt = "{00001124" in path.lower() or "bth" in path.lower()
            ident = (key, path.split("#")[1] if "#" in path else path)
            if ident in seen:
                continue
            seen.add(ident)
            kind, name = KNOWN.get(key, (None, None))
            if not name:
                sbuf = ctypes.create_unicode_buffer(128)
                hid.HidD_GetProductString(hnd, sbuf, 256)
                name = sbuf.value or "Game controller"
                kind = "xbox" if a.VendorID == 0x045E else "generic"
            level, charging = (None, None)
            if kind in ("ps4", "ps5") and caps.InputReportByteLength:
                level, charging = _ps_level(path, kind, hnd, caps, bt)
            out.append({"kind": kind, "name": name, "conn": "Bluetooth" if bt else "USB",
                        "level": level, "charging": charging, "vid": a.VendorID, "pid": a.ProductID})
        finally:
            k32.CloseHandle(hnd)
    return out


def all_controllers():
    """HID controllers plus XInput (Xbox) slots, without listing an Xbox pad twice."""
    from games import xinput_controllers
    hidc = hid_controllers()
    xi = xinput_controllers()
    out = [c for c in hidc if c["kind"] != "xbox"]
    xbox_hid = [c for c in hidc if c["kind"] == "xbox"]
    for i, x in enumerate(xi):
        conn = xbox_hid[i]["conn"] if i < len(xbox_hid) else ("USB" if x["kind"] == "wired" else "Wireless")
        out.append({"kind": "xbox", "name": f"Xbox controller {x['slot'] + 1}", "conn": conn,
                    "level": x["level"], "charging": None, "slot": x["slot"], "wired": x["kind"] == "wired"})
    for c in xbox_hid[len(xi):]:                     # Xbox pads Windows doesn't map to XInput (rare)
        out.append(c)
    return out
