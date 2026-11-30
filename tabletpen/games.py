"""Games tab, PC side: installed Steam / Epic games (tap to launch), launchers, controller batteries,
PC status (CPU, RAM, GPU, laptop battery) and Game Bar capture.

Tablet -> PC  0x0F + JSON  {"a": "games"} (list) | {"a": "game_sub", "on": bool} (status updates)
                           {"a": "launch", "src": "steam"|"epic", "id": ...} | {"a": "open", "what": ...}
                           {"a": "rumble", "slot": 0..3} | {"a": "backup_put" | "backup_get", ...} (see backup.py)
PC -> tablet  0x34 + JSON  {"t": "games", ...} | {"t": "status", ...}
"""
import base64
import ctypes
import glob
import io
import json
import os
import re
import subprocess
import threading
import time
import winreg
import zlib
from ctypes import wintypes as w

from core import log

NO_WINDOW = 0x08000000
SKIP = re.compile(r"redistributable|runtime|proton|soundtrack|dedicated server|sdk|creation kit|benchmark", re.I)


# ---------------------------------------------------------------- installed games
def _steam_root():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return winreg.QueryValueEx(k, "SteamPath")[0].replace("/", "\\")
    except OSError:
        return None


def steam_games():
    root = _steam_root()
    if not root:
        return []
    libs = {os.path.join(root, "steamapps")}
    try:
        vdf = open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore").read()
        for p in re.findall(r'"path"\s+"([^"]+)"', vdf):
            libs.add(os.path.join(p.replace("\\\\", "\\"), "steamapps"))
    except OSError:
        pass
    games = {}
    for lib in libs:
        for f in glob.glob(os.path.join(lib, "appmanifest_*.acf")):
            try:
                t = open(f, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            get = lambda k: (re.search(rf'"{k}"\s+"([^"]*)"', t) or [None, ""])[1]
            appid, name = get("appid"), get("name")
            if not appid or not name or SKIP.search(name) or appid == "228980":
                continue
            games[appid] = {"src": "steam", "id": appid, "name": name, "last": int(get("LastPlayed") or 0),
                            "cover": _steam_cover(root, appid)}
    return list(games.values())


def _steam_cover(root, appid):
    """The artwork the Steam client itself shows (always current): the newest portrait cover in its
    local library cache, else the wide header."""
    base = os.path.join(root, "appcache", "librarycache", appid)
    for names in (("library_capsule.jpg", "library_600x900.jpg"), ("library_header.jpg", "header.jpg")):
        found = [f for n in names for f in glob.glob(os.path.join(base, "**", n), recursive=True)]
        if found:
            return max(found, key=os.path.getmtime)
    return f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_600x900.jpg"


def _epic_covers():
    """{(namespace, catalog item id): tall cover URL} from the Epic launcher's own catalog cache."""
    try:
        items = json.loads(base64.b64decode(open(
            r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Catalog\catcache.bin", "rb").read()))
    except Exception:
        return {}
    out = {}
    for it in items:
        imgs = {k.get("type"): k.get("url") for k in it.get("keyImages", [])}
        url = imgs.get("DieselGameBoxTall") or imgs.get("OfferImageTall") or imgs.get("DieselGameBox")
        if url:
            out[(it.get("namespace"), it.get("id"))] = url
    return out


def cover_bytes(src):
    """Small JPEG for a cover (local file or URL), sized for the tablet grid."""
    from PIL import Image
    from media import http_get
    data = http_get(src, timeout=10) if src.startswith("http") else open(src, "rb").read()
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((360, 540), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def epic_games():
    out = []
    covers = _epic_covers()
    for f in glob.glob(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item"):
        try:
            j = json.load(open(f, encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        if not j.get("bIsApplication", True) or j.get("bIsIncompleteInstall"):
            continue
        name = j.get("DisplayName") or j.get("AppName")
        uid = f"{j.get('CatalogNamespace')}:{j.get('CatalogItemId')}:{j.get('AppName')}"
        out.append({"src": "epic", "id": uid, "name": name, "last": 0,     # (Epic keeps no "last played")
                    "cover": covers.get((j.get("CatalogNamespace"), j.get("CatalogItemId")))})
    return out


def all_games():
    """The whole Steam library (installed + not installed), with play time and last played."""
    import steamlib
    g = steamlib.library()
    for x in g:                            # image key: changes whenever the artwork changes
        c = x.get("cover") or ""
        try:
            stamp = int(os.path.getmtime(c)) if c and not c.startswith("http") else c
        except OSError:
            stamp = c
        x["k"] = "g" + format(zlib.crc32(f"{x['src']}|{x['id']}|{stamp}".encode()), "08x")
    return g


# ---------------------------------------------------------------- Steam Big Picture (toggle)
def big_picture_on():
    from media import windows_of, processes
    u = ctypes.windll.user32
    pids = {p for p, _, e in processes() if e.lower() in ("steam.exe", "steamwebhelper.exe")}
    for h in windows_of(pids):
        b = ctypes.create_unicode_buffer(120)
        u.GetWindowTextW(h, b, 120)
        if "big picture" in b.value.lower():
            return True
    return False


def toggle_big_picture():
    on = big_picture_on()
    os.startfile("steam://close/bigpicture" if on else "steam://open/bigpicture")
    return not on


def launch(src, gid, install=False):
    if src == "steam" and re.fullmatch(r"\d+", str(gid)):
        os.startfile(f"steam://install/{gid}" if install else f"steam://rungameid/{gid}")
    elif src == "epic" and re.fullmatch(r"[\w.\-]+:[\w.\-]+:[\w.\-]+", str(gid)):
        os.startfile("com.epicgames.launcher://apps/" + gid.replace(":", "%3A") + "?action=launch&silent=true")
    else:
        raise ValueError("unknown game")


OPEN = {"steam": "steam://open/main", "bigpicture": "steam://open/bigpicture", "epic": "com.epicgames.launcher://store"}


def open_launcher(what):
    if what in OPEN:
        os.startfile(OPEN[what])


# ---------------------------------------------------------------- controllers (XInput: Xbox & compatible)
class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [("wButtons", w.WORD), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", w.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


class XINPUT_BATTERY(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", w.WORD), ("wRightMotorSpeed", w.WORD)]


try:
    _xi = ctypes.WinDLL("xinput1_4")
except OSError:
    _xi = None

BAT_TYPE = {0: "disconnected", 1: "wired", 2: "battery", 3: "rechargeable", 0xFF: "unknown"}
BAT_LEVEL = {0: 0, 1: 25, 2: 60, 3: 100}          # empty / low / medium / full -> rough %


def xinput_controllers():
    out = []
    if not _xi:
        return out
    for i in range(4):
        st = XINPUT_STATE()
        if _xi.XInputGetState(i, ctypes.byref(st)) != 0:
            continue
        b = XINPUT_BATTERY()
        _xi.XInputGetBatteryInformation(i, 0, ctypes.byref(b))
        kind = BAT_TYPE.get(b.BatteryType, "unknown")
        out.append({"slot": i, "name": f"Controller {i + 1}", "kind": kind,
                    "level": None if kind in ("wired", "unknown", "disconnected") else BAT_LEVEL.get(b.BatteryLevel)})
    return out


def rumble(slot, seconds=0.7):
    if not _xi:
        return
    v = XINPUT_VIBRATION(52000, 52000)
    _xi.XInputSetState(int(slot), ctypes.byref(v))
    time.sleep(seconds)
    _xi.XInputSetState(int(slot), ctypes.byref(XINPUT_VIBRATION(0, 0)))


# ---------------------------------------------------------------- Bluetooth devices that report a battery level
_BT_PS = r"""
$k = '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2'
Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '^BTH' } | ForEach-Object {
  $p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName $k -ErrorAction SilentlyContinue
  if ($p -and $p.Data -ne $null) { [pscustomobject]@{ name = $_.FriendlyName; level = [int]$p.Data } }
} | ConvertTo-Json -Compress
"""
_bt = {"at": 0, "list": [], "busy": False}


def bt_batteries():
    """Cached (refreshed in the background every 60 s: the query takes a few seconds)."""
    if not _bt["busy"] and time.time() - _bt["at"] > 60:
        _bt["busy"] = True

        def work():
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command", _BT_PS], capture_output=True,
                                   text=True, timeout=60, creationflags=NO_WINDOW)
                d = json.loads(r.stdout) if r.stdout.strip() else []
                d = [d] if isinstance(d, dict) else d
                seen, out = set(), []
                for x in d:
                    if x.get("name") and x["name"] not in seen:
                        seen.add(x["name"])
                        out.append({"name": x["name"], "level": x.get("level")})
                _bt["list"] = out
            except Exception as e:
                log(f"[games] bluetooth batteries: {e}")
            finally:
                _bt["at"], _bt["busy"] = time.time(), False
        threading.Thread(target=work, daemon=True).start()
    return _bt["list"]


# ---------------------------------------------------------------- PC status
class FILETIME(ctypes.Structure):
    _fields_ = [("lo", w.DWORD), ("hi", w.DWORD)]


class MEMSTAT(ctypes.Structure):
    _fields_ = [("dwLength", w.DWORD), ("dwMemoryLoad", w.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class POWERSTAT(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", w.DWORD), ("BatteryFullLifeTime", w.DWORD)]


_k32 = ctypes.windll.kernel32
_cpu_prev = None


def _ft(f):
    return (f.hi << 32) | f.lo


def cpu_percent():
    global _cpu_prev
    idle, kern, user = FILETIME(), FILETIME(), FILETIME()
    _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
    cur = (_ft(idle), _ft(kern) + _ft(user))
    prev, _cpu_prev = _cpu_prev, cur
    if not prev or cur[1] == prev[1]:
        return None
    return round(100 * (1 - (cur[0] - prev[0]) / (cur[1] - prev[1])))


def gpu():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                           creationflags=NO_WINDOW)
        n, u, t, mu, mt = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        return {"name": n.replace("NVIDIA GeForce ", ""), "load": int(u), "temp": int(float(t)),
                "mem": round(100 * float(mu) / max(1.0, float(mt)))}
    except Exception:
        return None


def foreground():
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    b = ctypes.create_unicode_buffer(120)
    u.GetWindowTextW(h, b, 120)
    return b.value


def status():
    m = MEMSTAT()
    m.dwLength = ctypes.sizeof(m)
    _k32.GlobalMemoryStatusEx(ctypes.byref(m))
    p = POWERSTAT()
    _k32.GetSystemPowerStatus(ctypes.byref(p))
    bat = None if p.BatteryFlag == 128 or p.BatteryLifePercent == 255 else p.BatteryLifePercent
    out = {"t": "status", "cpu": cpu_percent(), "ram": m.dwMemoryLoad,
            "ramGB": round(m.ullTotalPhys / 2 ** 30), "ramUsedGB": round((m.ullTotalPhys - m.ullAvailPhys) / 2 ** 30, 1),
            "gpu": gpu(), "battery": bat, "charging": p.ACLineStatus == 1,
            "batMinutes": None if p.BatteryLifeTime in (0xFFFFFFFF, 0) else p.BatteryLifeTime // 60,
            "pads": _pads(), "bp": big_picture_on()}
    try:
        from pcinfo import details
        out.update(details())
    except Exception as e:
        log(f"[games] pc details: {e}")
    return out


def _pads():
    try:
        from controllers import all_controllers
        return all_controllers()
    except Exception as e:
        log(f"[games] controllers: {e}")
        return [dict(x, name=f"Controller {x['slot'] + 1}") for x in xinput_controllers()]


# ---------------------------------------------------------------- Game Bar capture (doesn't take you out of the game)
def capture(what):
    from winput import keys
    if what == "clip":
        keys(0x5B, 0x12, 0x47)            # Win+Alt+G: save the last 30 s (Game Bar background recording)
    elif what == "shot":
        keys(0x5B, 0x12, 0x2C)            # Win+Alt+PrtScn: screenshot of the game
