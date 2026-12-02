"""The PC's sound outputs (speakers, headphones, TV over HDMI, Bluetooth…) and switching the default one.

Plain Windows Core Audio through ctypes – no extra packages:
* IMMDeviceEnumerator lists the active playback devices and tells the default one
* IPolicyConfig (what the Windows sound settings use) makes a device the default, for every role
"""
import ctypes
from ctypes import POINTER, byref, c_uint, c_void_p, c_wchar_p, HRESULT, WINFUNCTYPE

ole32 = ctypes.OleDLL("ole32")


class GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]

    def __init__(self, s):
        super().__init__()
        ole32.CLSIDFromString(c_wchar_p("{" + s + "}"), byref(self))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint32)]


CLSID_MMDeviceEnumerator = GUID("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")
CLSID_PolicyConfig = GUID("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
IID_IPolicyConfig = GUID("F8679F50-850A-41CF-9C72-430F290290C8")
PKEY_FriendlyName = PROPERTYKEY(GUID("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
PKEY_DeviceDesc = PROPERTYKEY(GUID("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 2)
E_RENDER, ACTIVE = 0, 1


def _call(obj, index, *args, argtypes=()):
    """Calls method `index` of a COM interface pointer's vtable."""
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fn = WINFUNCTYPE(HRESULT, c_void_p, *argtypes)(vtbl[index])
    return fn(obj, *args)


def _release(obj):
    if obj:
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        WINFUNCTYPE(c_uint, c_void_p)(vtbl[2])(obj)


def _create(clsid, iid):
    p = c_void_p()
    ole32.CoCreateInstance(byref(clsid), None, 1 | 4, byref(iid), byref(p))   # CLSCTX_INPROC | LOCAL
    return p


def _init():
    try:
        ole32.CoInitializeEx(None, 0)          # this worker thread; "already initialized" is fine
    except OSError:
        pass


def _string_prop(store, key):
    pv = (ctypes.c_byte * 24)()
    try:
        _call(store, 5, byref(key), byref(pv), argtypes=(c_void_p, c_void_p))      # GetValue
        if ctypes.c_uint16.from_buffer(pv).value == 31:                            # VT_LPWSTR
            return ctypes.wstring_at(ctypes.c_void_p.from_buffer(pv, 8).value)
        return ""
    finally:
        ole32.PropVariantClear(byref(pv))


def _dev_id(dev):
    s = c_wchar_p()
    _call(dev, 5, byref(s), argtypes=(c_void_p,))                                  # GetId
    v = s.value
    ole32.CoTaskMemFree(s)
    return v


def outputs():
    """[{"id", "name", "kind", "default"}] for every active playback device."""
    _init()
    en = _create(CLSID_MMDeviceEnumerator, IID_IMMDeviceEnumerator)
    out, default_id = [], None
    try:
        d = c_void_p()
        try:
            _call(en, 4, E_RENDER, 0, byref(d), argtypes=(c_uint, c_uint, c_void_p))  # GetDefaultAudioEndpoint
            default_id = _dev_id(d)
        except OSError:
            pass
        finally:
            _release(d)
        col = c_void_p()
        _call(en, 3, E_RENDER, ACTIVE, byref(col), argtypes=(c_uint, c_uint, c_void_p))  # EnumAudioEndpoints
        try:
            n = c_uint()
            _call(col, 3, byref(n), argtypes=(c_void_p,))                           # GetCount
            for i in range(n.value):
                dev, store = c_void_p(), c_void_p()
                try:
                    _call(col, 4, i, byref(dev), argtypes=(c_uint, c_void_p))       # Item
                    did = _dev_id(dev)
                    _call(dev, 4, 0, byref(store), argtypes=(c_uint, c_void_p))     # OpenPropertyStore(STGM_READ)
                    name = _string_prop(store, PKEY_FriendlyName) or did
                    desc = _string_prop(store, PKEY_DeviceDesc)
                    out.append({"id": did, "name": name, "kind": _kind(name + " " + desc), "default": did == default_id})
                finally:
                    _release(store)
                    _release(dev)
        finally:
            _release(col)
    finally:
        _release(en)
    out.sort(key=lambda o: (not o["default"], o["name"].lower()))
    return out


def _kind(text):
    t = text.lower()
    if any(k in t for k in ("headphone", "headset", "kopfh", "casque", "airpods", "buds", "hands-free")):
        return "headphones"
    if any(k in t for k in ("hdmi", "display", "tv", "nvidia high definition", "monitor")):
        return "tv"
    if "bluetooth" in t:
        return "bluetooth"
    return "speakers"


def set_output(dev_id):
    """Makes this device the default for everything (games, media and calls)."""
    _init()
    pc = _create(CLSID_PolicyConfig, IID_IPolicyConfig)
    try:
        for role in (0, 1, 2):                                                     # console, multimedia, comms
            _call(pc, 13, c_wchar_p(dev_id), role, argtypes=(c_wchar_p, c_uint))    # SetDefaultEndpoint
    finally:
        _release(pc)
    return next((o["name"] for o in outputs() if o["id"] == dev_id), "")


if __name__ == "__main__":
    for o in outputs():
        print(("* " if o["default"] else "  ") + o["name"], "|", o["kind"])
