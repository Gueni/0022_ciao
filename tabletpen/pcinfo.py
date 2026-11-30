"""More about the PC for the Games tab's PC page: CPU model, drives, display, Wi-Fi, uptime, GPU details
and the apps using the most CPU / memory right now. All local, no extra packages."""
import ctypes
import os
import re
import shutil
import string
import subprocess
import time
import winreg
from ctypes import wintypes as w

NO_WINDOW = 0x08000000
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi")
user32 = ctypes.windll.user32
_cache = {}


def _cached(key, seconds, fn):
    c = _cache.get(key)
    if c and time.time() - c[0] < seconds:
        return c[1]
    try:
        v = fn()
    except Exception:
        v = None
    _cache[key] = (time.time(), v)
    return v


def cpu_model():
    def get():
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
            mhz = winreg.QueryValueEx(k, "~MHz")[0]
        name = re.sub(r"\s+", " ", re.sub(r"\(R\)|\(TM\)|CPU|Processor|\d+th Gen", "", name)).strip()
        return {"name": name, "cores": os.cpu_count(), "ghz": round(mhz / 1000, 1)}
    return _cached("cpu", 3600, get)


def drives():
    out = []
    for d in string.ascii_uppercase:
        root = f"{d}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) != 3:          # fixed drives only
            continue
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        out.append({"d": d, "total": round(u.total / 2 ** 30), "free": round(u.free / 2 ** 30),
                    "used": round(100 * u.used / max(1, u.total))})
    return out


def display():
    class DEVMODE(ctypes.Structure):
        _fields_ = [("n", w.WCHAR * 32), ("a", w.WORD), ("b", w.WORD), ("size", w.WORD), ("extra", w.WORD),
                    ("fields", w.DWORD), ("pos", ctypes.c_long * 2), ("o", w.DWORD), ("fo", w.DWORD),
                    ("s", ctypes.c_short * 5), ("form", w.WCHAR * 32), ("lp", w.WORD), ("bpp", w.DWORD),
                    ("w", w.DWORD), ("h", w.DWORD), ("flags", w.DWORD), ("hz", w.DWORD), ("rest", w.DWORD * 8)]
    dm = DEVMODE()
    dm.size = ctypes.sizeof(dm)
    user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
    return {"w": dm.w, "h": dm.h, "hz": dm.hz}


def wifi():
    def get():
        r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=5,
                           creationflags=NO_WINDOW, encoding="utf-8", errors="ignore")
        ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", r.stdout, re.M)
        sig = re.search(r"^\s*Signal\s*:\s*(\d+)%", r.stdout, re.M)
        rate = re.search(r"^\s*Receive rate \(Mbps\)\s*:\s*([\d.]+)", r.stdout, re.M)
        if not ssid:
            return None
        return {"ssid": ssid.group(1).strip(), "signal": int(sig.group(1)) if sig else None,
                "mbps": float(rate.group(1)) if rate else None}
    return _cached("wifi", 10, get)


def gpu_more():
    def get():
        r = subprocess.run(["nvidia-smi", "--query-gpu=power.draw,clocks.gr,clocks.mem,memory.used,memory.total,"
                            "fan.speed,driver_version", "--format=csv,noheader,nounits"], capture_output=True,
                           text=True, timeout=4, creationflags=NO_WINDOW)
        p, cg, cm, mu, mt, fan, drv = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        num = lambda v: None if v in ("[N/A]", "N/A", "[Not Supported]", "") else float(v)
        return {"watts": num(p), "clock": num(cg), "memclock": num(cm), "vramUsed": num(mu), "vramTotal": num(mt),
                "fan": num(fan), "driver": drv}
    return _cached("gpu", 2, get)


def uptime():
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    return int(k32.GetTickCount64() // 1000)


# ---------------------------------------------------------------- busiest apps
class FILETIME(ctypes.Structure):
    _fields_ = [("lo", w.DWORD), ("hi", w.DWORD)]


class PMC(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t), ("PrivateUsage", ctypes.c_size_t)]


k32.OpenProcess.restype = w.HANDLE
k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
k32.CloseHandle.argtypes = [w.HANDLE]
_prev = {"t": None, "cpu": {}}
NICE = {"msedge": "Edge", "brave": "Brave", "chrome": "Chrome", "code": "VS Code", "explorer": "Explorer",
        "steam": "Steam", "steamwebhelper": "Steam", "spotify": "Spotify", "discord": "Discord",
        "tabletpen": "TabletPen", "python": "Python", "py": "Python", "pythonw": "Python",
        "msmpeng": "Defender", "dwm": "Windows (desktop)", "system": "Windows (system)"}


def top_apps(n=5):
    """The apps (processes grouped by name) using the most CPU since the last call, and the most memory."""
    from media import processes
    now = time.perf_counter()
    cpu_now, mem = {}, {}
    for pid, _, exe in processes():
        if pid in (0, 4):
            continue
        h = k32.OpenProcess(0x1000 | 0x0010, False, pid)        # QUERY_LIMITED_INFORMATION | VM_READ
        if not h:
            continue
        try:
            c, e, kt, ut = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            if k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
                cpu_now[pid] = (exe, ((kt.hi << 32) | kt.lo) + ((ut.hi << 32) | ut.lo))
            m = PMC()
            m.cb = ctypes.sizeof(m)
            if psapi.GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
                name = exe.rsplit(".", 1)[0].lower()
                mem[name] = mem.get(name, 0) + m.PrivateUsage
        finally:
            k32.CloseHandle(h)
    cpu = {}
    if _prev["t"]:
        dt = (now - _prev["t"]) * 1e7 * (os.cpu_count() or 1)
        for pid, (exe, t) in cpu_now.items():
            old = _prev["cpu"].get(pid)
            if old and old[0] == exe and t >= old[1]:
                name = exe.rsplit(".", 1)[0].lower()
                cpu[name] = cpu.get(name, 0) + (t - old[1]) / dt * 100
    _prev["t"], _prev["cpu"] = now, cpu_now
    label = lambda k: NICE.get(k, k[:1].upper() + k[1:])
    by_cpu = sorted(cpu.items(), key=lambda kv: -kv[1])[:n]
    by_mem = sorted(mem.items(), key=lambda kv: -kv[1])[:n]
    return {"cpu": [{"name": label(k), "pct": round(v, 1)} for k, v in by_cpu if v >= 0.1],
            "mem": [{"name": label(k), "gb": round(v / 2 ** 30, 2)} for k, v in by_mem]}


def details():
    return {"cpuInfo": cpu_model(), "drives": _cached("drives", 30, drives), "display": _cached("disp", 30, display),
            "wifi": wifi(), "gpuMore": gpu_more(), "uptime": uptime(), "top": top_apps()}
