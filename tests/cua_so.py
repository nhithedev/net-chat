"""Mở ứng dụng Electron thật và điều khiển nó qua cổng gỡ lỗi (Chrome DevTools Protocol). Dùng cho N09."""
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

from chung import GOC, SO, it

CLIENT = os.path.join(GOC, "client")

# Hàm JS chèn vào trang: tìm nút theo chữ (hoặc aria-label) đang hiện, điền ô nhập như người gõ.
JS = """
window.__nut = (t) => [...document.querySelectorAll('button')].filter(b => b.offsetParent !== null && !b.disabled)
  .find(b => b.innerText.trim() === t || b.getAttribute('aria-label') === t
          || [...b.querySelectorAll('span,strong')].some(s => s.innerText.trim() === t));
window.__dien = (sel, v) => { const e = document.querySelector(sel); if (!e) return false;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, v);
  e.dispatchEvent(new Event('input', {bubbles: true})); return true; };
"""


def build_giao_dien():
    """Build lại client/dist nếu mã nguồn giao diện mới hơn bản build."""
    dich = os.path.join(CLIENT, "dist", "index.html")
    moi = max(os.path.getmtime(os.path.join(d, f)) for d, _, fs in os.walk(os.path.join(CLIENT, "src")) for f in fs)
    if not os.path.exists(dich) or os.path.getmtime(dich) < moi:
        r = subprocess.run(["npm", "run", "build"], cwd=CLIENT, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("build giao diện lỗi:\n" + r.stdout + r.stderr)


class CuaSo:
    def __init__(self, cong_server):
        self.cong = it.free_port()
        self.tam = tempfile.mkdtemp()                   # dữ liệu riêng, không đụng tài khoản đang dùng
        self.ho_so = "autotest"
        env = dict(os.environ, NETCHAT_SERVER=f"127.0.0.1:{cong_server}", XDG_CONFIG_HOME=self.tam)
        env.pop("ELECTRON_DEV", None)
        env.pop("ELECTRON_RUN_AS_NODE", None)           # có sẵn khi chạy trong terminal của VS Code
        self.ghi = open(os.path.join(self.tam, "electron.txt"), "w+")
        self.p = subprocess.Popen([os.path.join(CLIENT, "node_modules/electron/dist/electron"),
                                   f"--remote-debugging-port={self.cong}", CLIENT, f"--profile={self.ho_so}"],
                                  env=env, stdout=self.ghi, stderr=subprocess.STDOUT)
        self.n = 0
        try:
            self._noi()
        except Exception:
            self.dong()
            raise

    def _noi(self):
        het = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.cong}/json", timeout=1) as r:
                    trang = [t for t in json.load(r) if t["type"] == "page" and "index.html" in t["url"]]
                if trang:
                    break
            except OSError:
                pass
            if self.p.poll() is not None or time.monotonic() > het:
                self.ghi.seek(0)
                raise RuntimeError("không mở được cửa sổ Electron:\n" + self.ghi.read()[-1500:])
            time.sleep(0.2)
        duong = trang[0]["webSocketDebuggerUrl"].split(str(self.cong), 1)[1]
        self.s = socket.create_connection(("127.0.0.1", self.cong), 10)
        khoa = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {duong} HTTP/1.1\r\nHost: 127.0.0.1:{self.cong}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {khoa}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self.f = self.s.makefile("rb")
        if b"101" not in self.f.readline():
            raise RuntimeError("cổng gỡ lỗi từ chối kết nối")
        while self.f.readline() not in (b"\r\n", b""):
            pass

    def lenh(self, method, **params):
        """Gửi một lệnh tới trang và chờ kết quả."""
        self.n += 1
        d = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        dai = bytes([0x80 | len(d)]) if len(d) < 126 else bytes([0x80 | 126]) + struct.pack(">H", len(d))
        self.s.sendall(b"\x81" + dai + b"\0\0\0\0" + d)
        while True:
            m = json.loads(self._nhan())
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m["result"]

    def _nhan(self):
        tin = b""
        while True:
            b0, b1 = self.f.read(2)
            n = b1 & 127
            if n == 126:
                n, = struct.unpack(">H", self.f.read(2))
            elif n == 127:
                n, = struct.unpack(">Q", self.f.read(8))
            du_lieu = self.f.read(n)
            if b0 & 15 in (0, 1):
                tin += du_lieu
                if b0 & 0x80:
                    return tin

    def js(self, ma):
        r = self.lenh("Runtime.evaluate", expression="(() => {" + JS + "return (" + ma + ")})()", returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    def cho(self, ma, giay=10):
        """Chờ tới khi biểu thức JS đúng. Trả False nếu hết giờ."""
        het = time.monotonic() + giay
        while time.monotonic() < het:
            if self.js(f"!!({ma})"):
                return True
            time.sleep(0.1)
        return False

    def thay(self, chu, giay=10):
        return self.cho(f"document.body.innerText.includes({json.dumps(chu)})", giay)

    def bam(self, chu):
        SO.input(f"bấm “{chu}”")
        if not self.cho(f"__nut({json.dumps(chu)})"):
            raise AssertionError(f"không thấy nút “{chu}”; màn hình đang có:\n{self.js('document.body.innerText')}")
        self.js(f"__nut({json.dumps(chu)}).click()")

    def re_chuot(self, chu, hien):
        """Rê chuột lên nút để mở menu có nút `hien`. Chuột thật của máy có thể chen ngang nên thử vài lần."""
        SO.input(f"rê chuột lên nút “{chu}”")
        if not self.cho(f"__nut({json.dumps(chu)})"):
            raise AssertionError(f"không thấy nút “{chu}”")
        x, y = self.js(f"(r => [r.x + r.width / 2, r.y + r.height / 2])(__nut({json.dumps(chu)}).getBoundingClientRect())")
        for _ in range(10):
            self.lenh("Input.dispatchMouseEvent", type="mouseMoved", x=1, y=1)
            self.lenh("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            if self.cho(f"__nut({json.dumps(hien)})", 1):
                self.js(f"!!(window.__menu = __nut({json.dumps(hien)}))")
                return
        raise AssertionError(f"rê chuột lên “{chu}” nhưng không thấy “{hien}”")

    def dien(self, sel, gia_tri):
        ten = re.search(r'"(.+)"', sel)
        SO.input(f"gõ “{gia_tri}” vào ô {ten[1] if ten else sel}")
        if not self.cho(f"document.querySelector({json.dumps(sel)})"):
            raise AssertionError(f"không thấy ô nhập {sel}")
        self.js(f"__dien({json.dumps(sel)}, {json.dumps(gia_tri)})")

    def chup(self, file):
        with open(file, "wb") as f:
            f.write(base64.b64decode(self.lenh("Page.captureScreenshot", format="png")["data"]))

    def dong(self):
        if hasattr(self, "s"):
            self.s.close()
        self.p.terminate()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.ghi.close()
        shutil.rmtree(self.tam, ignore_errors=True)
        log = os.path.join(CLIENT, f"audit-{self.ho_so}.log")
        if os.path.exists(log):
            os.remove(log)
