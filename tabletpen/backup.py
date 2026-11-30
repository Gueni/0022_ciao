"""Backup of the tablet app's data (score sheets, history, player names, settings) on the PC – in Google
Drive for desktop when it's there (so it's in the cloud too), else OneDrive, plus TabletPen's own folder.
A new or reinstalled tablet gets everything back the next time it connects.

Tablet -> PC  0x0F {"a": "backup_put", "at": ms, "data": {key: value}}
              0x0F {"a": "backup_get", "at": ms of the tablet's own data (0 = empty)}
PC -> tablet  0x35 + JSON {"at": ms, "data": {...}}   only when the PC's copy is newer
"""
import ctypes
import json
import os
import string
import time

from core import DATA_DIR, log

NAME = "tablet_backup.json"


def _google_drive():
    """The 'My Drive' folder of Google Drive for desktop: mirrored to the user folder, or streamed as a drive."""
    import glob
    mirror = [p for p in glob.glob(os.path.join(os.path.expanduser("~"), "My Drive*")) if os.path.isdir(p)]
    if mirror:
        return mirror[0]
    k32 = ctypes.windll.kernel32
    for d in string.ascii_uppercase:
        root = f"{d}:\\"
        if not os.path.exists(root):
            continue
        name = ctypes.create_unicode_buffer(64)
        k32.GetVolumeInformationW(root, name, 64, None, None, None, None, 0)
        if name.value.lower() == "google drive":
            for sub in ("My Drive", "Meine Ablage", "Mon Drive"):
                if os.path.isdir(root + sub):
                    return root + sub
    return None


def places():
    """Where copies go: the cloud folder first (if any), then TabletPen's own folder."""
    out = []
    cloud = _google_drive() or (os.environ.get("OneDrive") if os.path.isdir(os.environ.get("OneDrive", "") or "-") else None)
    if cloud:
        out.append(os.path.join(cloud, "TabletPen"))
    out.append(DATA_DIR)
    return out


def load():
    """The newest copy found: (at, data) or (0, None)."""
    best = (0, None)
    for d in places():
        try:
            with open(os.path.join(d, NAME), encoding="utf-8") as f:
                j = json.load(f)
            if int(j.get("at", 0)) > best[0]:
                best = (int(j["at"]), j.get("data"))
        except Exception:
            pass
    return best


def save(at, data):
    blob = json.dumps({"at": int(at), "saved": time.strftime("%Y-%m-%d %H:%M:%S"), "data": data},
                      ensure_ascii=False, indent=1)
    written = []
    for d in places():
        try:
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, NAME)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(blob)
            if os.path.exists(p):
                os.replace(p, p + ".previous")             # keep the one before, just in case
            os.replace(tmp, p)
            written.append(d)
        except Exception as e:
            log(f"[backup] {d}: {e}")
    return written
