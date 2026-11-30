"""Your whole Steam library from the Steam client's own files on this PC (no account / API key needed):

* appcache/appinfo.vdf    – the client's app database (binary): names and types of apps
* appcache/librarycache/  – artwork the client keeps for every app in your library
* userdata/<id>/config/localconfig.vdf – play time and last played, per game
* steamapps/appmanifest_*.acf – what's installed (and its size)
"""
import glob
import os
import re
import struct
import time
import winreg

_cache = {"at": 0, "names": None}


def steam_root():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return winreg.QueryValueEx(k, "SteamPath")[0].replace("/", "\\")
    except OSError:
        return None


# ---------------------------------------------------------------- appinfo.vdf (binary KeyValues)
def _read_appinfo(path):
    """{appid: (name, type)} for every app in the client's database."""
    data = open(path, "rb").read()
    magic, _universe = struct.unpack_from("<II", data, 0)
    pos = 8
    strings = None
    if magic == 0x07564429:                                   # v29: keys live in a string table
        (table_off,) = struct.unpack_from("<q", data, pos)
        pos += 8
        (count,) = struct.unpack_from("<I", data, table_off)
        strings, p = [], table_off + 4
        for _ in range(count):
            e = data.index(b"\0", p)
            strings.append(data[p:e].decode("utf-8", "replace"))
            p = e + 1
    elif magic not in (0x07564428, 0x07564427):
        raise ValueError("unknown appinfo.vdf version")

    def key(p):
        if strings is not None:
            (i,) = struct.unpack_from("<i", data, p)
            return strings[i], p + 4
        e = data.index(b"\0", p)
        return data[p:e].decode("utf-8", "replace"), e + 1

    def kv(p, want, depth, out):
        """Walks one binary KV object; collects common/name and common/type."""
        while True:
            t = data[p]
            p += 1
            if t == 0x08:
                return p
            k, p = key(p)
            if t == 0x00:
                p = kv(p, want, depth + 1, out)
            elif t == 0x01:
                e = data.index(b"\0", p)
                if depth == 2 and want and k in ("name", "type"):
                    out[k] = data[p:e].decode("utf-8", "replace")
                p = e + 1
            elif t in (0x02, 0x03, 0x06):
                p += 4
            elif t == 0x07:
                p += 8
            elif t == 0x0A:
                p += 8
            else:
                raise ValueError(f"kv type {t}")

    apps = {}
    while pos < len(data) - 4:
        (appid,) = struct.unpack_from("<I", data, pos)
        if appid == 0:
            break
        (size,) = struct.unpack_from("<I", data, pos + 4)
        end = pos + 8 + size
        blob = pos + 8 + 4 + 4 + 8 + 20 + 4 + 20                # state, updated, token, sha1, change, binary sha1
        out = {}
        try:
            # the blob is { "appinfo" { "appid" .. "common" { "name" .. "type" .. } } }: common is depth 2
            kv(blob, True, 0, out)
        except Exception:
            pass
        if out.get("name"):
            apps[appid] = (out["name"], (out.get("type") or "").lower())
        pos = end
    return apps


def app_names(root):
    path = os.path.join(root, "appcache", "appinfo.vdf")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if _cache["names"] is None or _cache["at"] != mt:
        _cache["names"], _cache["at"] = _read_appinfo(path), mt
    return _cache["names"]


# ---------------------------------------------------------------- localconfig.vdf (text KeyValues)
def _parse_vdf(text):
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    stack, cur, k = [], {}, None
    for s, brace in tokens:
        if brace == "{":
            new = {}
            cur[k] = new
            stack.append(cur)
            cur, k = new, None
        elif brace == "}":
            cur = stack.pop() if stack else cur
        elif k is None:
            k = s
        else:
            cur[k] = s
            k = None
    return cur


def _ci(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return {}
        d = next((v for kk, v in d.items() if kk.lower() == p.lower()), {})
    return d


def play_stats(root):
    """{appid: {"minutes": int, "last": unix time}} for the most recent Steam user on this PC."""
    users = glob.glob(os.path.join(root, "userdata", "*", "config", "localconfig.vdf"))
    if not users:
        return {}
    cfg = max(users, key=os.path.getmtime)
    try:
        vdf = _parse_vdf(open(cfg, encoding="utf-8", errors="ignore").read())
    except OSError:
        return {}
    apps = _ci(vdf, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    out = {}
    for appid, a in apps.items():
        if appid.isdigit() and isinstance(a, dict):
            out[int(appid)] = {"minutes": int(a.get("Playtime", a.get("playtime", 0)) or 0),
                               "last": int(a.get("LastPlayed", 0) or 0)}
    return out


# ---------------------------------------------------------------- installed
def installed(root):
    libs = {os.path.join(root, "steamapps")}
    try:
        vdf = open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore").read()
        for p in re.findall(r'"path"\s+"([^"]+)"', vdf):
            libs.add(os.path.join(p.replace("\\\\", "\\"), "steamapps"))
    except OSError:
        pass
    out = {}
    for lib in libs:
        for f in glob.glob(os.path.join(lib, "appmanifest_*.acf")):
            try:
                t = open(f, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            get = lambda k: (re.search(rf'"{k}"\s+"([^"]*)"', t) or [None, ""])[1]
            if get("appid").isdigit():
                out[int(get("appid"))] = {"name": get("name"), "size": int(get("SizeOnDisk") or 0),
                                          "last": int(get("LastPlayed") or 0)}
    return out


def cover(root, appid):
    """The newest portrait artwork the client keeps for this app (else the wide header)."""
    base = os.path.join(root, "appcache", "librarycache", str(appid))
    for names in (("library_capsule.jpg", "library_600x900.jpg"), ("library_header.jpg", "header.jpg")):
        found = [f for n in names for f in glob.glob(os.path.join(base, "**", n), recursive=True)]
        if found:
            return max(found, key=os.path.getmtime)
    return None


SKIP = re.compile(r"redistributable|runtime|proton|soundtrack|dedicated server|\bsdk\b|creation kit|benchmark|"
                  r"wallpaper engine editor|demo$", re.I)


def library():
    """Every game in the library: installed ones plus the rest (owned, played or with library artwork)."""
    root = steam_root()
    if not root:
        return []
    names = app_names(root)
    stats = play_stats(root)
    inst = installed(root)
    lib_ids = set()
    for d in glob.glob(os.path.join(root, "appcache", "librarycache", "*")):
        b = os.path.basename(d)
        if b.isdigit():
            lib_ids.add(int(b))
    ids = set(inst) | lib_ids | {a for a, s in stats.items() if s["minutes"] > 0}
    games = []
    for a in ids:
        name, typ = names.get(a, (None, ""))
        if a in inst:
            name = name or inst[a]["name"]
        if not name or (typ and typ != "game") or SKIP.search(name) or a == 228980:
            continue
        if not typ and a not in inst:
            continue                                            # unknown app, not a game we can show
        st = stats.get(a, {})
        last = max(st.get("last", 0), inst.get(a, {}).get("last", 0))
        games.append({"src": "steam", "id": str(a), "name": name, "installed": a in inst,
                      "size": inst.get(a, {}).get("size", 0), "minutes": st.get("minutes", 0), "last": last,
                      "cover": cover(root, a)})
    games.sort(key=lambda g: (-g["minutes"], -g["last"], g["name"].lower()))   # most played first
    return games
