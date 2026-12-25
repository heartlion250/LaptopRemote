"""Laptop Remote: control this computer from a phone on the same Wi-Fi."""
import asyncio, hashlib, hmac, io, ipaddress, json, os, secrets, socket, subprocess, sys, time
import urllib.request, webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WIN = sys.platform == "win32"
ARG = sys.argv[1] if len(sys.argv) > 1 else ""
BACKGROUND = ARG == "--background"
if BACKGROUND:                           # no window: messages go to a small log file
    sys.stdout = sys.stderr = open(Path(__file__).resolve().parent / "remote.log", "w",
                                   encoding="utf-8", errors="replace")
elif sys.stdout:
    sys.stdout.reconfigure(errors="replace")
if WIN:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # real pixels on scaled displays
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()

import mss, qrcode, qrcode.image.svg
from aiohttp import web, WSMsgType
from PIL import Image
from pynput.keyboard import Controller as Keyboard, Key, KeyCode
from pynput.mouse import Button, Controller as Mouse
if WIN:
    from pynput._util.win32 import INPUT, INPUT_union, KEYBDINPUT, SendInput

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("REMOTE_PORT", "8765"))
CODE_FILE = HERE / "code.txt"
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"

keyboard, mouse = Keyboard(), Mouse()
grabber = ThreadPoolExecutor(1)          # screen capture handles belong to one thread
clients, failures = set(), {}

BUTTONS = {"left": Button.left, "right": Button.right, "middle": Button.middle}
MODS = {"ctrl": Key.ctrl, "alt": Key.alt, "shift": Key.shift, "win": Key.cmd}
KEYS = {n: getattr(Key, n) for n in (
    "enter backspace delete esc tab space up down left right home end page_up page_down insert "
    "f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 f11 f12 media_volume_up media_volume_down "
    "media_volume_mute media_play_pause media_next media_previous").split() if hasattr(Key, n)}
# Arabic (101) letters -> the Latin key in the same place, so Ctrl + an Arabic letter works
ARABIC = dict(zip("ضصثقفغعهخحشسيبلاتنمئءؤرىةوزظجدطك", "qwertyuiopasdfghjklzxcvnm,./[]';"))


def load_code():
    code = CODE_FILE.read_text().strip() if CODE_FILE.exists() else ""
    if len(code) < 8:
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        CODE_FILE.write_text(code)
    return code


CODE = load_code()


def lan_ips():
    """Private addresses of this computer, the one used for the network first."""
    ips = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))   # sends nothing, only picks the route
            ips.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        ips += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    ips = [i for i in dict.fromkeys(ips) if is_local(i) and not i.startswith(("127.", "169.254."))]
    return ips or ["127.0.0.1"]


def is_local(ip):
    try:
        a = ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_private or a.is_loopback or a.is_link_local


# ---------- input ----------
def key_for(name):
    if name in KEYS:
        return KEYS[name]
    if len(name) != 1:
        return None
    ch = ARABIC.get(name, name.lower())
    if WIN and ch.isascii() and ch.isalnum():
        return KeyCode.from_vk(ord(ch.upper()))      # independent of the active layout
    return KeyCode.from_char(ch)


def press(name, mods=()):
    k = key_for(name) if name else None
    if name and k is None:
        return
    held = [MODS[m] for m in mods if m in MODS]
    down = []
    try:
        for m in held:
            keyboard.press(m)
            down.append(m)
        if k is not None:
            keyboard.press(k)
            keyboard.release(k)
    finally:
        for m in reversed(down):
            keyboard.release(m)


def send_unicode(ch):
    """Windows: send the character itself, so the active keyboard language doesn't matter."""
    raw = ch.encode("utf-16-le")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    events = [INPUT(INPUT.KEYBOARD, INPUT_union(ki=KEYBDINPUT(
        dwFlags=KEYBDINPUT.UNICODE | up, wScan=u))) for up in (0, KEYBDINPUT.KEYUP) for u in units]
    SendInput(len(events), (INPUT * len(events))(*events), ctypes.sizeof(INPUT))


def type_text(text):
    for ch in text:
        if ch in "\r\n":
            press("enter")
        elif ch == "\t":
            press("tab")
        elif WIN:
            send_unicode(ch)
        else:
            keyboard.press(ch)
            keyboard.release(ch)


# ---------- screen ----------
_sct = None


def monitors():
    global _sct
    if _sct is None:
        _sct = getattr(mss, "MSS", None) or mss.mss
        _sct = _sct()
    return _sct.monitors[1:] or _sct.monitors


def grab(index, width, quality):
    mons = monitors()
    mon = mons[index % len(mons)]
    shot = _sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.BILINEAR)
    digest = hashlib.blake2b(img.tobytes(), digest_size=16).digest()
    return img, digest, mon, len(mons)


def encode(img, quality):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality)
    return out.getvalue()


class Client:
    def __init__(self, ws):
        self.ws, self.mon_index, self.mon, self.count = ws, 0, None, 1
        self.want, self.width, self.quality, self.last = asyncio.Event(), 1280, 55, None
        self.fx = self.fy = self.sx = self.sy = 0.0
        self.held = set()

    async def run(self, f, *a):
        return await asyncio.get_running_loop().run_in_executor(grabber, f, *a)

    async def send_pos(self):
        if self.mon:
            x, y = mouse.position
            m = self.mon
            await self.ws.send_json({"t": "pos", "x": (x - m["left"]) / m["width"],
                                     "y": (y - m["top"]) / m["height"]})

    async def stream(self):
        """Send one frame per request, and only once the picture has changed."""
        while True:
            await self.want.wait()
            self.want.clear()
            started = time.monotonic()
            while True:
                try:
                    img, digest, mon, count = await self.run(
                        grab, self.mon_index, self.width, self.quality)
                except Exception as e:              # lock screen / UAC prompt
                    await self.ws.send_json({"t": "noscreen", "why": type(e).__name__})
                    await asyncio.sleep(1)
                    continue
                if (mon, count) != (self.mon, self.count) or self.last is None:
                    self.mon, self.count = mon, count
                    await self.ws.send_json({"t": "screen", "w": mon["width"], "h": mon["height"],
                                             "n": count, "i": self.mon_index % count})
                await self.send_pos()
                if digest != self.last:
                    self.last = digest
                    await self.ws.send_bytes(await self.run(encode, img, self.quality))
                    break
                await asyncio.sleep(0.1)
            await asyncio.sleep(max(0, 0.05 - (time.monotonic() - started)))

    async def handle(self, d):
        t = d.get("t")
        if t == "move":
            self.fx += float(d["x"]); self.fy += float(d["y"])
            dx, dy = int(self.fx), int(self.fy)
            self.fx -= dx; self.fy -= dy
            if dx or dy:
                mouse.move(dx, dy)
                await self.send_pos()
        elif t == "at" and self.mon:
            m = self.mon
            x, y = (min(max(float(d[k]), 0), 1) for k in "xy")
            mouse.position = (round(m["left"] + x * (m["width"] - 1)),
                              round(m["top"] + y * (m["height"] - 1)))
            await self.send_pos()
        elif t == "click":
            mouse.click(BUTTONS[d.get("b", "left")], min(int(d.get("n", 1)), 3))
        elif t == "down":
            b = BUTTONS[d.get("b", "left")]
            if b not in self.held:
                self.held.add(b); mouse.press(b)
        elif t == "up":
            b = BUTTONS[d.get("b", "left")]
            if b in self.held:
                self.held.discard(b); mouse.release(b)
        elif t == "scroll":
            self.sx += float(d["x"]); self.sy += float(d["y"])
            step = 0.1 if WIN else 1.0              # Windows supports smooth scrolling
            dx, dy = (int(v / step) * step for v in (self.sx, self.sy))
            self.sx -= dx; self.sy -= dy
            if dx or dy:
                mouse.scroll(dx, dy)
        elif t == "text":
            type_text(str(d["s"])[:5000])
        elif t == "key":
            for _ in range(min(int(d.get("n", 1)), 200)):
                press(str(d.get("k", "")), d.get("m", ()))
        elif t == "frame":
            self.width = min(max(int(d.get("w", 1280)), 320), 2560)
            self.quality = min(max(int(d.get("q", 55)), 20), 90)
            if d.get("fresh"):
                self.last = None
            self.want.set()
        elif t == "monitor":
            self.mon_index = (self.mon_index + 1) % self.count
            self.last = None

    def release(self):
        for b in self.held:
            mouse.release(b)
        self.held.clear()


# ---------- web ----------
@web.middleware
async def same_network_only(request, handler):
    if not is_local(request.remote):
        raise web.HTTPForbidden(text="Same Wi-Fi only")
    resp = await handler(request)
    if not resp.prepared:
        resp.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "no-referrer"})
    return resp


async def page(request):
    return web.Response(text=(HERE / "page.html").read_text("utf-8"), content_type="text/html")


def laptop_only(request):
    # The Host check stops DNS rebinding
    if request.remote not in ("127.0.0.1", "::1") or \
            request.host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
        raise web.HTTPForbidden(text="Open this page on the laptop")


def quit_now():
    raise web.GracefulExit()


async def stop(request):
    laptop_only(request)
    if not hmac.compare_digest(request.headers.get("X-Code", "").encode(), CODE.encode()):
        raise web.HTTPForbidden()
    asyncio.get_running_loop().call_later(0.2, quit_now)
    return web.Response(text="stopping")


async def pair(request):
    laptop_only(request)
    cards = ""
    for n, ip in enumerate(lan_ips()):
        url = f"http://{ip}:{PORT}/#{CODE}"
        svg = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2)
        block = (f'<div class="qr">{svg.to_string(encoding="unicode")}</div>'
                 f'<p>أو اكتب في متصفح الموبايل</p><b dir="ltr">http://{ip}:{PORT}</b>')
        cards += block if n == 0 else f"<details><summary>لو ماشتغلش جرّب {ip}</summary>{block}</details>"
    return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="ar" dir="rtl">
<meta charset="utf-8"><title>توصيل الموبايل</title><style>
body{{font:18px/1.7 "Segoe UI",Tahoma,sans-serif;background:#eef1f0;color:#17201e;margin:0;
padding:40px 20px;text-align:center}}h1{{font-size:28px;margin:0}}p{{margin:12px 0 2px;color:#4b5a56}}
.qr{{width:280px;margin:20px auto;background:#fff;border-radius:12px}}.qr svg{{width:100%;height:auto;display:block}}
b{{font-size:22px}}details{{margin-top:28px}}summary{{cursor:pointer}}</style>
<h1>صوّر الكود بكاميرا الموبايل</h1><p>الموبايل لازم يكون على نفس الواي فاي</p>{cards}
<p>كود الدخول</p><b dir="ltr" style="letter-spacing:3px">{CODE}</b></html>""")


async def socket_handler(request):
    origin = request.headers.get("Origin", "")
    if origin.split("://")[-1] != request.host:
        raise web.HTTPForbidden()
    ip = request.remote
    ws = web.WebSocketResponse(heartbeat=10, max_msg_size=65536)
    await ws.prepare(request)
    count, until = failures.get(ip, (0, 0))
    if count >= 5 and time.monotonic() < until:
        await ws.send_json({"t": "wait"})
        await ws.close()
        return ws
    try:
        first = await ws.receive_json(timeout=10)
        good = hmac.compare_digest(str(first.get("code", "")).strip().lower().encode(), CODE.encode())
    except Exception:
        good = False
    if not good:
        failures[ip] = (count + 1 if count < 5 else 1, time.monotonic() + 60)
        if not ws.closed:
            await ws.send_json({"t": "denied"})
            await ws.close()
        return ws
    failures.pop(ip, None)
    client = Client(ws)
    clients.add(ws)
    stay_awake()
    print(f"[+] Phone connected: {ip}", flush=True)
    await ws.send_json({"t": "ok", "name": socket.gethostname()})
    streaming = asyncio.create_task(client.stream())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                await client.handle(json.loads(msg.data))
            except ConnectionError:
                break
            except Exception as e:
                print("[!]", type(e).__name__, e, flush=True)
    finally:
        streaming.cancel()
        client.release()
        clients.discard(ws)
        stay_awake()
        print(f"[-] Phone disconnected: {ip}", flush=True)
    return ws


def stay_awake():
    """Block sleep while the window is open; in the background, only while a phone is connected."""
    if WIN:
        on = clients or not BACKGROUND
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


async def on_start(app):
    stay_awake()
    print(f"\n  Laptop Remote is running\n  Phone address: http://{lan_ips()[0]}:{PORT}\n"
          f"  Code: {CODE}\n\n  Close this window to stop.\n", flush=True)
    if not BACKGROUND:
        show_pair()


async def on_stop(app):
    for ws in list(clients):
        await ws.close()


# ---------- start with Windows ----------
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "LaptopRemote"


def show_pair():
    if not os.environ.get("REMOTE_NO_BROWSER"):
        webbrowser.open(f"http://127.0.0.1:{PORT}/pair")


def running():
    with socket.socket() as c:
        c.settimeout(0.5)
        return c.connect_ex(("127.0.0.1", PORT)) == 0


def wait_until(state, seconds):
    end = time.monotonic() + seconds
    while running() != state:
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def stop_running():
    if not running():
        return True
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/stop", method="POST", data=b"",
                                 headers={"X-Code": CODE})
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).close()
    except OSError:
        return False
    return wait_until(False, 8)


def launch_hidden():
    exe = Path(sys.executable)
    if WIN:                              # python.exe is the one the firewall already allows
        exe = exe.with_name("python.exe")
    subprocess.Popen([str(exe), str(HERE / "server.py"), "--background"], cwd=HERE,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=0x08000000 if WIN else 0)


def autostart(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            exe = Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ,
                              f'"{exe}" "{HERE / "server.py"}" --launch')
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def main():
    if ARG == "--launch":
        return launch_hidden()
    if ARG == "--autostart-off":
        autostart(False)
        print("Autostart is OFF." if stop_running() else
              "Autostart is OFF. Close the Laptop Remote window to stop the tool.")
        return
    if ARG == "--autostart-on":
        if not stop_running():
            print("Close the open Laptop Remote window first, then run this file again.")
            return
        autostart(True)
        launch_hidden()
        if wait_until(True, 20):
            print("Done. Laptop Remote is running and will start with Windows.\n"
                  "You can close this window.")
            show_pair()
        else:
            print("The tool did not start. See remote.log in this folder.")
        return
    if running():
        print("Laptop Remote is already running. Opening the QR page.")
        return None if BACKGROUND else show_pair()
    app = web.Application(middlewares=[same_network_only])
    app.add_routes([web.get("/", page), web.get("/pair", pair), web.get("/ws", socket_handler),
                    web.post("/stop", stop)])
    app.on_startup.append(on_start)
    app.on_shutdown.append(on_stop)
    try:
        web.run_app(app, host="0.0.0.0", port=PORT, print=None)
    except OSError:
        print(f"Port {PORT} is busy. The tool may already be running in another window.")
        sys.exit(1)


if __name__ == "__main__":
    main()
