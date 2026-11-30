"""TV tab, PC side: play a Netflix / Prime Video title (picked on the tablet) on the PC, fullscreen –
in the PC's Netflix / Prime Video app when they're installed, else in the default browser.

The Windows Netflix and Prime Video apps are web apps hosted by Microsoft Edge: Edge can open such an app
straight at a page (--app-id … --app-launch-url-for-shortcuts-menu-item=<url>), which is how the title
lands inside the app itself."""
import ctypes
import os
import re
import subprocess
import threading
import time
from urllib.parse import urlparse

from core import log

user32 = ctypes.windll.user32
ALLOWED = re.compile(r"(^|\.)(netflix\.com|primevideo\.com|amazon\.[a-z.]+)$")
NO_WINDOW = 0x08000000


def watch_url(url):
    """The URL the PC should open: Netflix title pages become their /watch page, Prime detail pages play."""
    u = urlparse(url)
    if u.scheme != "https" or not ALLOWED.search(u.hostname or ""):
        raise ValueError("not a Netflix / Prime Video page")
    m = re.search(r"/title/(\d+)", u.path) or re.search(r"[?&]jbv=(\d+)", url)
    if "netflix.com" in u.hostname and m and "/watch/" not in u.path:
        return f"https://www.netflix.com/watch/{m.group(1)}"
    if ("primevideo" in u.hostname or "amazon" in u.hostname) and "autoplay=1" not in url and "/watch" not in u.path:
        return url + ("&" if "?" in url else "?") + "autoplay=1"
    return url


_apps = {}


def installed_app(service):
    """(edge.exe, app id, profile) of the installed Netflix / Prime Video app, or None."""
    if service in _apps:
        return _apps[service]
    name = {"netflix": "4DF9E0F8.Netflix", "prime": "AmazonVideo.PrimeVideo"}[service]
    found = None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"(Get-AppxPackage {name}).InstallLocation"], capture_output=True, text=True,
                           timeout=15, creationflags=NO_WINDOW)
        loc = r.stdout.strip()
        manifest = open(os.path.join(loc, "AppxManifest.xml"), encoding="utf-8", errors="ignore").read() if loc else ""
        app_id = re.search(r"--app-id=([a-p]{32})", manifest)
        prof = re.search(r"profile-directory\?([^;\"]+)", manifest)
        edge = next((p for p in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                                 os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"))
                     if os.path.exists(p)), None)
        if app_id and edge:
            found = (edge, app_id.group(1), prof.group(1) if prof else "Default")
    except Exception as e:
        log(f"[tv] {service} app lookup: {e}")
    _apps[service] = found
    return found


def _title():
    b = ctypes.create_unicode_buffer(200)
    user32.GetWindowTextW(user32.GetForegroundWindow(), b, 200)
    return b.value.lower()


def play(url):
    target = watch_url(url)
    service = "netflix" if "netflix.com" in urlparse(target).hostname else "prime"
    app = installed_app(service)
    if app:
        edge, app_id, prof = app
        subprocess.Popen([edge, f"--profile-directory={prof}", f"--app-id={app_id}",
                          f"--app-launch-url-for-shortcuts-menu-item={target}"], close_fds=True)
        log(f"[tv] playing in the PC's {service} app")
    else:
        os.startfile(target)                               # no app: the default browser
        log(f"[tv] playing in the browser: {urlparse(target).hostname}")

    def fullscreen():                                      # once its window is in front: F11
        from winput import keys
        for _ in range(48):
            time.sleep(0.25)
            t = _title()
            if "netflix" in t or "prime video" in t or "amazon" in t:
                time.sleep(1.5)
                keys(0x7A)
                return
    threading.Thread(target=fullscreen, daemon=True).start()
    return target
