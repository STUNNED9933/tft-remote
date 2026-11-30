"""Engine for TFT Remote: screen matching, clicking, watcher and phone web server."""

import ctypes
import glob
import hashlib
import html
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

import cv2
import numpy as np

FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "TFTRemote")
IS_WIN = sys.platform.startswith("win")
os.makedirs(CONFIG_DIR, exist_ok=True)

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------

RELEASES_URL = "https://github.com/STUNNED9933/tft-remote/releases/latest"
ANDROID_PACKAGE = "dev.tftremote"
DISCOVERY_PORT = 8766
PC_NAME = socket.gethostname()

DEFAULTS = {"paired": False, "auto_accept": False, "auto_delay": 2.0,
            "threshold": 0.8, "port": 8765}


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(os.path.join(CONFIG_DIR, "settings.json"), encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    try:
        with open(os.path.join(CONFIG_DIR, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass


def load_token(renew=False):
    path = os.path.join(CONFIG_DIR, "token")
    if not renew:
        try:
            with open(path, encoding="utf-8") as f:
                t = f.read().strip()
                if t:
                    return t
        except OSError:
            pass
    t = secrets.token_urlsafe(9)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(t)
    except OSError:
        pass
    return t

# ----------------------------------------------------------------------------
# Button pictures
# ----------------------------------------------------------------------------

USER_ACCEPT = os.path.join(CONFIG_DIR, "accept.png")


def template_source():
    """'custom' if the user captured their own, 'builtin' if bundled, else None."""
    if os.path.exists(USER_ACCEPT):
        return "custom"
    if glob.glob(os.path.join(BUNDLE_DIR, "assets", "accept*.png")):
        return "builtin"
    return None


def load_templates(prefix="accept"):
    """User's own capture wins; otherwise the pictures built into the app."""
    for folder in (CONFIG_DIR, os.path.join(BUNDLE_DIR, "assets")):
        out = []
        for path in sorted(glob.glob(os.path.join(folder, f"{prefix}*.png"))):
            img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                out.append((path, img))
        if out:
            return out
    return []


def save_user_template(bgr_or_gray):
    for old in glob.glob(os.path.join(CONFIG_DIR, "accept*.png")):
        os.remove(old)
    ok, buf = cv2.imencode(".png", bgr_or_gray)
    if ok:
        buf.tofile(USER_ACCEPT)


def remove_user_template():
    for old in glob.glob(os.path.join(CONFIG_DIR, "accept*.png")):
        os.remove(old)

# ----------------------------------------------------------------------------
# Screen, matching, clicking
# ----------------------------------------------------------------------------

def set_dpi_aware():
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


SEARCH_DOWNSCALE = 0.5
SCALES = [round(0.5 * (1.12 ** i), 3) for i in range(14)]  # 0.5x .. ~2.2x


class Matcher:
    """Finds a button at any screen resolution (1080p, 1440p, 4K, laptops)."""

    def __init__(self, templates):
        self.templates = templates
        self.good_scale = None
        self.last_scale = None

    def _try(self, small, s, best):
        f = s * SEARCH_DOWNSCALE
        sh, sw = small.shape
        for _, tpl in self.templates:
            t = cv2.resize(tpl, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            h, w = t.shape
            if h > sh or w > sw or h < 8 or w < 12:
                continue
            res = cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(res)
            if score > best[0]:
                cx = (loc[0] + w / 2) / SEARCH_DOWNSCALE
                cy = (loc[1] + h / 2) / SEARCH_DOWNSCALE
                best = (float(score), (int(cx), int(cy)), s)
        return best

    def find(self, screen_gray, threshold=0.8):
        small = cv2.resize(screen_gray, None, fx=SEARCH_DOWNSCALE, fy=SEARCH_DOWNSCALE,
                           interpolation=cv2.INTER_AREA)
        best = (0.0, None, None)
        if self.good_scale is not None:
            best = self._try(small, self.good_scale, best)
            if best[0] >= threshold:
                self.last_scale = best[2]
                return best[0], best[1]
        for s in SCALES:
            best = self._try(small, s, best)
        if best[2] is not None:
            for k in (0.94, 0.96, 0.98, 1.02, 1.04, 1.06):
                best = self._try(small, round(best[2] * k, 3), best)
        if best[0] >= threshold:
            self.good_scale = best[2]
        self.last_scale = best[2]
        return best[0], best[1]

    def size_at(self, scale):
        h = max(t.shape[0] for _, t in self.templates)
        w = max(t.shape[1] for _, t in self.templates)
        return int(w * scale), int(h * scale)


class Screen:
    """Grabs all monitors as one image. Use from one thread only."""

    def __init__(self):
        import mss
        self.sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()

    def grab(self):
        mon = self.sct.monitors[0]
        raw = np.array(self.sct.grab(mon))
        return cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY), raw, mon["left"], mon["top"]


def grab_screen_bgr():
    """One-off full screenshot (BGR) from any thread."""
    s = Screen()
    _, raw, _, _ = s.grab()
    return cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)


def click(x, y):
    if not IS_WIN:
        raise RuntimeError("Clicking only works on Windows")
    from ctypes import wintypes
    u = ctypes.windll.user32
    old = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(old))
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.05)
    u.SetCursorPos(old.x, old.y)


def key_pressed(vk):
    """True if the key is currently held (global, works while TFT is focused)."""
    if not IS_WIN:
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


TFT_PROCESS_PREFIX = "TFTClient"


def tft_pids():
    """Process IDs of the running TFT client (empty set if closed, None if unknown)."""
    if not IS_WIN:
        return None
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {TFT_PROCESS_PREFIX}*",
                              "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=5,
                             creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
    except Exception:
        return None
    pids = set()
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower().startswith(TFT_PROCESS_PREFIX.lower()):
            try:
                pids.add(int(parts[1]))
            except ValueError:
                pass
    return pids


def tft_running():
    pids = tft_pids()
    return None if pids is None else bool(pids)


class TftWindows:
    """Limits detection to the TFT client's own window.

    A match only counts if (1) it's inside a TFT window and (2) the pixel under
    it really belongs to TFT. So a picture of the button in Discord, an image
    viewer or a browser is ignored, even if it's on top of TFT.
    """

    def __init__(self):
        self.pids = set()
        self._checked = 0.0

    def refresh(self):
        if time.time() - self._checked > 3:
            self._checked = time.time()
            p = tft_pids()
            self.pids = p if p is not None else set()

    def rects(self):
        """[(left, top, right, bottom)] of visible TFT windows, in screen pixels."""
        if not IS_WIN or not self.pids:
            return []
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _):
            if u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd):
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in self.pids:
                    r = wintypes.RECT()
                    u.GetWindowRect(hwnd, ctypes.byref(r))
                    if r.right - r.left > 200 and r.bottom - r.top > 150:
                        found.append((r.left, r.top, r.right, r.bottom))
            return True

        u.EnumWindows(cb, 0)
        return found

    def owns_point(self, x, y):
        """True if the window showing at (x, y) is TFT's (not something on top of it)."""
        if not IS_WIN:
            return True
        from ctypes import wintypes
        u = ctypes.windll.user32
        hwnd = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        root = u.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(root, ctypes.byref(pid))
        return pid.value in self.pids

# ----------------------------------------------------------------------------
# Watcher
# ----------------------------------------------------------------------------

class Watcher:
    def __init__(self, settings, screen_factory=Screen, clicker=click, windows="auto"):
        self.settings = settings
        # Only look inside TFT's window (Windows). None = whole screen (used in tests).
        self.windows = (TftWindows() if IS_WIN else None) if windows == "auto" else windows
        self._ignored_at = 0.0
        self.screen_factory = screen_factory
        self.clicker = clicker
        self.lock = threading.Lock()
        self.events = []
        self.requests = []
        self.state = {"phase": "starting", "score": 0.0, "screenOk": True}
        self.phone_seen = 0.0
        self.paused = False
        self.reload_templates()
        self._hits = 0
        self._popped_at = None
        self._last_click = 0.0
        self._clicks_this_pop = 0
        self._clicked_at = 0.0

    # settings shortcuts
    auto_accept = property(lambda self: self.settings["auto_accept"])
    auto_delay = property(lambda self: self.settings["auto_delay"])
    threshold = property(lambda self: self.settings["threshold"])

    def set_auto(self, on):
        self.settings["auto_accept"] = bool(on)
        save_settings(self.settings)
        self.log(f"Auto-accept {'ON' if on else 'OFF'}")

    def reload_templates(self):
        t = load_templates("accept")
        d = load_templates("decline")
        with self.lock:
            self.accept = Matcher(t) if t else None
            self.decline = Matcher(d) if d else None

    def log(self, msg):
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            self.events = ([f"{stamp}  {msg}"] + self.events)[:30]

    def request(self, action):
        with self.lock:
            self.requests.append(action)

    def snapshot(self):
        with self.lock:
            s = dict(self.state)
            s.update(autoAccept=self.auto_accept, autoDelay=self.auto_delay,
                     hasDecline=bool(self.decline), events=list(self.events), pc=PC_NAME,
                     phoneConnected=time.time() - self.phone_seen < 5)
            if self._popped_at:
                s["poppedFor"] = round(time.time() - self._popped_at, 1)
            return s

    def _click_at(self, pos, ox, oy, why):
        self.clicker(pos[0] + ox, pos[1] + oy)
        self._last_click = self._clicked_at = time.time()
        self._clicks_this_pop += 1
        self.log(f"Clicked {why}")

    def _region(self, gray, ox, oy):
        """Part of the screen to search: TFT's window. Returns (img, rx, ry) or None."""
        if self.windows is None:
            return gray, 0, 0
        self.windows.refresh()
        rects = self.windows.rects()
        if not rects:
            return None
        h, w = gray.shape
        l = max(0, min(r[0] for r in rects) - ox)
        t = max(0, min(r[1] for r in rects) - oy)
        r_ = min(w, max(r[2] for r in rects) - ox)
        b = min(h, max(r[3] for r in rects) - oy)
        if r_ - l < 20 or b - t < 20:
            return None
        return gray[t:b, l:r_], l, t

    def _locate(self, matcher, region, ox, oy):
        """Find a button in the region; only counts if it's really TFT showing there.

        If the best match is a picture on top of TFT (Discord, image viewer...),
        blank it out and look again, so the real button underneath is still found.
        """
        img, rx, ry = region
        for _ in range(4):
            score, pos = matcher.find(img, self.threshold)
            if pos is None or score < self.threshold:
                return score, None
            full = (pos[0] + rx, pos[1] + ry)
            if self.windows is None or self.windows.owns_point(full[0] + ox, full[1] + oy):
                return score, full
            if time.time() - self._ignored_at > 30:
                self.log("Ignored a picture of the button that isn't in TFT")
            self._ignored_at = time.time()
            w, h = matcher.size_at(matcher.last_scale or 1.0)
            img = img.copy() if img is region[0] else img
            x0, y0 = max(0, pos[0] - w // 2 - 4), max(0, pos[1] - h // 2 - 4)
            img[y0:pos[1] + h // 2 + 4, x0:pos[0] + w // 2 + 4] = int(img.mean())
            matcher.good_scale = None  # the remembered size came from the fake one
        return 0.0, None

    def step(self, screen):
        if self.paused or not self.accept:
            with self.lock:
                self.state = {"phase": "paused" if self.paused else "noButton",
                              "score": 0.0, "screenOk": True}
            return
        gray, _, ox, oy = screen.grab()
        screen_ok = bool(gray.max() > 10)
        region = self._region(gray, ox, oy)
        if region is None:  # TFT closed or minimised: nothing to accept
            self._hits = 0
            if self._popped_at is not None:
                self._popped_at = None
                self.log("Accept button gone")
            with self.lock:
                self.requests = []
                self.state = {"phase": "noTft", "score": 0.0, "screenOk": screen_ok}
            return

        score, pos = self._locate(self.accept, region, ox, oy)
        self._hits = self._hits + 1 if pos is not None and score >= self.threshold else 0
        popped = self._hits >= 2

        if popped and self._popped_at is None:
            self._popped_at = time.time()
            self._clicks_this_pop = 0
            self.log(f"Queue popped! (match {score:.2f})")
        if not popped and self._popped_at is not None and self._hits == 0:
            self._popped_at = None
            self.log("Accept button gone")

        with self.lock:
            reqs, self.requests = self.requests, []
        now = time.time()
        for action in reqs:
            if action == "accept":
                if popped and now - self._last_click > 0.5:
                    self._click_at(pos, ox, oy, "ACCEPT (phone)")
                else:
                    self.log("Accept pressed, but no queue pop on screen")
            elif action == "decline":
                dscore, dpos = self._locate(self.decline, region, ox, oy) if self.decline else (0, None)
                if dpos is not None and dscore >= self.threshold:
                    self._click_at(dpos, ox, oy, "DECLINE (phone)")
                else:
                    self.log("Decline button not found on screen")

        if (self.auto_accept and popped and now - self._popped_at >= self.auto_delay
                and now - self._last_click > 1.5 and self._clicks_this_pop < 3):
            self._click_at(pos, ox, oy, "ACCEPT (auto)")

        phase = "popped" if popped else ("clicked" if now - self._clicked_at < 20 else "watching")
        with self.lock:
            self.state = {"phase": phase, "score": round(score, 2), "screenOk": screen_ok}

    def run(self):
        screen = None
        while screen is None:
            try:
                screen = self.screen_factory()
            except Exception as e:
                self.log(f"Can't capture the screen yet ({e}); retrying")
                time.sleep(5)
        self.log("Watching the screen for the Accept button")
        while True:
            try:
                self.step(screen)
            except Exception as e:
                self.log(f"Error: {e}")
                time.sleep(2)
            time.sleep(0.4)

# ----------------------------------------------------------------------------
# Phone web server
# ----------------------------------------------------------------------------

PAIR_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>TFT Remote</title>
<style>body{margin:0;background:#0b0f1a;color:#e8ecf5;font:17px/1.5 system-ui,sans-serif;padding:28px 20px}
h1{color:#d9a441;font-size:20px;letter-spacing:.04em;margin:0 0 18px}
.card{background:#151b2b;border:1px solid #232c42;border-radius:18px;padding:20px;margin-bottom:14px}
a.b{display:block;text-align:center;text-decoration:none;font-weight:700;border-radius:14px;padding:18px;margin-top:12px}
.gold{background:#d9a441;color:#1a1306;font-size:20px}.ghost{border:1px solid #232c42;color:#e8ecf5}
.m{color:#8a93a8;font-size:15px}.hide{display:none}</style></head><body>
<h1>TFT REMOTE</h1>
<div id="android">
 <div class="card"><b>Step 1</b> &middot; Install the app<div class="m">Skip this if it's already installed.</div>
  <a class="b ghost" href="__APK__">Download the app</a>
  <div class="m" style="margin-top:10px">Open the downloaded file and tap <b>Install</b>.
  If your phone asks, allow installing from your browser.</div></div>
 <div class="card"><b>Step 2</b> &middot; Connect it to this PC
  <a class="b gold" href="__INTENT__">Open TFT Remote</a>
  <div class="m" style="margin-top:10px">Your phone remembers this PC from now on.</div></div>
</div>
<div id="other" class="hide"><div class="card">The app is for Android phones.
 On an iPhone, use the web version instead (keep the page open to get alerts).
 <a class="b gold" href="__WEB__">Open web version</a></div></div>
<p class="m" style="text-align:center"><a href="__WEB__" style="color:#8a93a8">Use the web version instead</a></p>
<script>if(!/Android/i.test(navigator.userAgent)){document.getElementById('android').className='hide';
document.getElementById('other').className='';}</script></body></html>"""


def apk_path():
    p = os.path.join(BUNDLE_DIR, "TFTRemote.apk")
    return p if os.path.exists(p) else None


def make_handler(watcher, token, page_html):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _authed(self, qs):
            got = (qs.get("t") or [""])[0] or self.headers.get("X-Token", "")
            return secrets.compare_digest(got, token)

        def _send(self, code, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _pair_page(self):
            host_port = self.headers.get("Host", "")
            host, _, port = host_port.partition(":")
            t = quote(token)
            web = f"/?t={t}"
            apk = f"/app.apk?t={t}" if apk_path() else RELEASES_URL
            fallback = f"http://{host_port}{apk}" if apk_path() else RELEASES_URL
            intent = (f"intent://pair?host={quote(host)}&port={quote(port or '8765')}&t={t}"
                      f"#Intent;scheme=tftremote;package={ANDROID_PACKAGE};"
                      f"S.browser_fallback_url={quote(fallback, safe='')};end")
            page = (PAIR_PAGE.replace("__APK__", html.escape(apk))
                    .replace("__INTENT__", html.escape(intent))
                    .replace("__WEB__", html.escape(web)))
            return self._send(200, page.encode(), "text/html; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            if not self._authed(parse_qs(url.query)):
                return self._send(403, b"Wrong or missing link. Scan the QR code in the TFT Remote app.",
                                  "text/plain")
            watcher.phone_seen = time.time()
            if url.path == "/":
                return self._send(200, page_html.encode(), "text/html; charset=utf-8")
            if url.path == "/pair":
                return self._pair_page()
            if url.path == "/app.apk":
                p = apk_path()
                if not p:
                    return self._send(404, b"App not bundled. Get it from " + RELEASES_URL.encode(),
                                      "text/plain")
                with open(p, "rb") as f:
                    data = f.read()
                return self._send(200, data, "application/vnd.android.package-archive",
                                  {"Content-Disposition": 'attachment; filename="TFTRemote.apk"'})
            if url.path == "/api/status":
                return self._send(200, watcher.snapshot())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            url = urlparse(self.path)
            if not self._authed(parse_qs(url.query)):
                return self._send(403, {"error": "bad token"})
            watcher.phone_seen = time.time()
            if url.path in ("/api/accept", "/api/decline"):
                watcher.request(url.path.rsplit("/", 1)[1])
            elif url.path == "/api/auto":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                watcher.set_auto(body.get("on"))
            else:
                return self._send(404, {"error": "not found"})
            self._send(200, {"ok": True})

    return Handler


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # no packets sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def start_server(watcher, token, first_port=8765):
    """Starts the phone server in the background. Returns (server, port)."""
    with open(os.path.join(BUNDLE_DIR, "phone.html"), encoding="utf-8") as f:
        page = f.read()
    handler = make_handler(watcher, token, page)
    for port in range(first_port, first_port + 20):
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", port), handler)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("No free port. Is TFT Remote already open?")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def pair_link(token, port):
    return f"http://{lan_ip()}:{port}/pair?t={token}"


def token_id(token):
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def start_discovery(token, http_port, udp_port=DISCOVERY_PORT):
    """Answers the phone app's "where are you?" broadcast, so it finds this PC
    again when the PC's IP address changes. Never reveals the token."""
    want = f"TFTREMOTE? {token_id(token)}"

    def run():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", udp_port))
        except OSError:
            return
        while True:
            try:
                data, addr = s.recvfrom(256)
                if data.decode("utf-8", "ignore").strip() == want:
                    s.sendto(f"TFTREMOTE! {http_port}".encode(), addr)
            except OSError:
                time.sleep(1)

    threading.Thread(target=run, daemon=True).start()

# ----------------------------------------------------------------------------
# Windows helpers: firewall fix, start with Windows
# ----------------------------------------------------------------------------

def fix_firewall():
    """Removes any rule blocking this app and allows it on all networks (asks for admin)."""
    if not IS_WIN:
        return False
    prog = sys.executable
    cmd = (f'/c netsh advfirewall firewall delete rule name=all program="{prog}" >nul 2>&1 & '
           f'netsh advfirewall firewall add rule name="TFT Remote" dir=in action=allow '
           f'program="{prog}" enable=yes profile=any >nul')
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd, None, 0)
    return r > 32  # > 32 means it started (the user accepted the admin prompt)


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_supported():
    return IS_WIN and FROZEN


def get_autostart():
    if not autostart_supported():
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "TFT Remote")
            return True
    except OSError:
        return False


def set_autostart(on):
    if not autostart_supported():
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "TFT Remote", 0, winreg.REG_SZ, f'"{sys.executable}" --minimized')
        else:
            try:
                winreg.DeleteValue(k, "TFT Remote")
            except OSError:
                pass
