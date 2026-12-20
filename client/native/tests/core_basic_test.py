"""Test cơ bản của lõi mạng C (netchat-core), chạy với server thật và với một "server giả".

Dùng: python3 -I tests/core_basic_test.py <netchat-core> <netchat-server>
Cần DB đang chạy (docker compose up -d db) và server đã build; bản `netchat-server-fast`
(timeout 2s/4s) nằm cạnh bản thường. Kết nối lại + RESUME nằm ở resume_test.py.
"""
import importlib.util
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("resume_test", os.path.join(HERE, "resume_test.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)          # chỉ lấy Core/Server/hằng số; phần test chạy dưới __main__

K_SEND, K_RECV = rt.K_SEND, rt.K_RECV
RUN_ID = rt.RUN_ID
MERGE = os.path.normpath(os.path.join(HERE, "..", "..", "..", "tools", "audit", "merge.py"))
KEY = 3


def caesar(b, k):
    return bytes((x + k) & 0xFF for x in b)


def wire_frame(obj, seq, ack, enc):
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    if enc:
        body = caesar(body, KEY)
    return struct.pack(">III", len(body), seq, ack) + body


class LoggedCore(rt.Core):
    """Core với biến môi trường riêng (các dòng AUDIT đã được rt.Core gom vào self.audit)."""

    def __init__(self, exe, env=None):
        e = dict(os.environ)
        e.update(env or {})
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=e)
        self.buf = b""
        self.n = 0
        self.audit = []


class FakeServer(threading.Thread):
    """Nhận một kết nối, trả HELLO_RES (mã hóa Caesar) rồi ghi lại mọi byte thô nhận được."""

    def __init__(self, conn_id=7, enc="caesar"):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.conn_id, self.enc = conn_id, enc
        self.raw = b""                       # byte thô sau HELLO
        self.hello = None                    # (header, payload rõ)
        self.ready = threading.Event()
        self.conn = None
        self.start()

    def run(self):
        c, _ = self.sock.accept()
        self.conn = c
        buf = b""
        while len(buf) < 12 or len(buf) < 12 + struct.unpack(">I", buf[:4])[0]:
            buf += c.recv(4096)
        n = struct.unpack(">I", buf[:4])[0]
        self.hello = (buf[:12], buf[12:12 + n])
        self.raw = buf[12 + n:]
        c.sendall(wire_frame({"type": "HELLO_RES", "id": "k-1", "ok": True,
                              "data": {"proto": 1, "enc": self.enc, "ping_ms": 60000,
                                       "conn_id": self.conn_id, "max_payload": 65536}}, 1, 1, False))
        self.ready.set()
        c.settimeout(0.2)
        while True:
            try:
                d = c.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            if not d:
                return
            self.raw += d

    def close(self):
        for s in (self.conn, self.sock):
            if s:
                try:
                    s.close()
                except OSError:
                    pass

    def wait_raw(self, n, timeout=3):
        end = time.monotonic() + timeout
        while len(self.raw) < n and time.monotonic() < end:
            time.sleep(0.02)
        return self.raw


class WireTest(unittest.TestCase):
    """Hành vi trên dây, với server giả."""

    def setUp(self):
        self.fs = FakeServer()
        self.addCleanup(self.fs.close)
        self.core = LoggedCore(CORE)
        self.addCleanup(self.core.close)
        self.core.ctrl(cmd="connect", host="127.0.0.1", port=self.fs.port)
        st, _ = self.core.wait_status("open")
        self.assertIsNotNone(st)

    def test_hello_is_plain_and_first(self):
        head, payload = self.fs.hello
        seq, ack = struct.unpack(">II", head[4:12])
        self.assertEqual((seq, ack), (1, 0))
        msg = json.loads(payload)                     # rõ: parse được ngay
        self.assertEqual(msg["type"], "HELLO")
        self.assertEqual(msg["id"], "k-1")
        self.assertIn("caesar", msg["data"]["enc"])

    def test_payload_is_encrypted_after_hello(self):
        self.core.request("ONLINE_LIST")
        raw = self.fs.wait_raw(13)
        n, seq, ack = struct.unpack(">III", raw[:12])
        self.assertEqual((seq, ack), (2, 1))          # khung thứ 2 của core; đã nhận khung 1 của server
        body = raw[12:12 + n]
        self.assertNotIn(b"ONLINE_LIST", body)        # trên dây không còn là chữ rõ
        self.assertEqual(json.loads(caesar(body, -KEY))["type"], "ONLINE_LIST")

    def test_split_and_glued_frames(self):
        f1 = wire_frame({"type": "EVT_USER_ONLINE", "data": {"username": "một"}}, 2, 2, True)
        f2 = wire_frame({"type": "EVT_USER_OFFLINE", "data": {"username": "hai"}}, 3, 2, True)
        f3 = wire_frame({"type": "EVT_USER_ONLINE", "data": {"username": "ba"}}, 4, 2, True)
        c = self.fs.conn
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for part in (f1[:5], f1[5:14], f1[14:]):      # header bị cắt: mới có 5/12 byte, rồi từng mảnh
            c.sendall(part)
            time.sleep(0.05)
        c.sendall(f2 + f3)                            # hai khung dính nhau
        got = []
        for _ in range(3):
            f = self.core.read(3)
            self.assertIsNotNone(f)
            self.assertEqual(f[0], K_RECV)
            got.append(f[1]["data"]["username"])
        self.assertEqual(got, ["một", "hai", "ba"])

    def test_gap_and_dup_are_logged(self):
        c = self.fs.conn
        c.sendall(wire_frame({"type": "EVT_USER_ONLINE", "data": {"username": "a"}}, 2, 2, True))
        c.sendall(wire_frame({"type": "EVT_USER_ONLINE", "data": {"username": "b"}}, 4, 2, True))  # mất seq 3
        c.sendall(wire_frame({"type": "EVT_USER_ONLINE", "data": {"username": "c"}}, 4, 2, True))  # trùng
        users = []
        for _ in range(2):
            users.append(self.core.read(3)[1]["data"]["username"])
        self.assertEqual(users, ["a", "b"])           # khung trùng bị bỏ
        self.assertIsNone(self.core.read(0.5))
        text = "\n".join(self.core.audit)
        self.assertIn("GAP expected=3 got=4 missing=1 !!", text)
        self.assertIn("DUP seq=4 (đã nhận tới 4), bỏ khung !!", text)
        self.assertIn("conn=7 RX seq=2", text)

    def test_oversize_request_gets_error(self):
        rid = self.core.request("MSG_SEND", {"to": "x", "text": "a" * 70000})
        r = self.core.wait_response(rid)
        self.assertIsNotNone(r)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["code"], 8)

    def test_send_when_closed_is_dropped(self):
        self.core.ctrl(cmd="close")
        st, _ = self.core.wait_status("closed")
        self.assertEqual(st["reason"], "client_closed")
        self.core.write(K_SEND, {"type": "ONLINE_LIST", "id": "c-9"})
        time.sleep(0.3)
        self.core.read(0.3)
        self.assertTrue(any(" DROP " in l and l.endswith("!!") for l in self.core.audit), self.core.audit)
        self.assertTrue(any("CLOSE tx_seq=" in l for l in self.core.audit), self.core.audit)

    def test_core_exits_when_stdin_closes(self):
        self.core.p.stdin.close()
        self.assertEqual(self.core.p.wait(5), 0)


class ServerLogger(rt.Server):
    """Server thật ghi log khung vào một file (NETCHAT_LOG)."""

    def __init__(self, exe, port, logfile):
        super().__init__(exe, port)
        self.logfile = logfile

    def start(self):
        os.environ["NETCHAT_LOG"] = self.logfile
        try:
            super().start()
        finally:
            del os.environ["NETCHAT_LOG"]


class RealServerTest(unittest.TestCase):
    def start_server(self, exe=None, logfile=None):
        self.port = rt.free_port()
        if logfile:
            self.srv = ServerLogger(exe or SERVER, self.port, logfile)
        else:
            self.srv = rt.Server(exe or SERVER, self.port)
        self.srv.start()
        self.addCleanup(self.srv.stop)

    def core(self, **env):
        c = LoggedCore(CORE, env)
        self.addCleanup(c.close)
        return c

    def connect(self, c, **kw):
        c.ctrl(cmd="connect", host="127.0.0.1", port=self.port, **kw)
        st, seen = c.wait_status("open")
        self.assertIsNotNone(st, seen)

    def call(self, c, type_, data=None):
        rid = c.request(type_, data)
        r = c.wait_response(rid)
        self.assertIsNotNone(r, f"{type_}: không có phản hồi")
        return r

    def register_login(self, c, user, token=False):
        r = self.call(c, "REGISTER", {"username": user, "password": "123456", "display_name": user.upper()})
        self.assertTrue(r["ok"], r)
        r = self.call(c, "LOGIN", {"username": user, "password": "123456"})
        self.assertTrue(r["ok"], r)
        return r["data"]["token"]

    def wait_event(self, c, type_, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            f = c.read(end - time.monotonic())
            if f and f[0] == K_RECV and f[1].get("type") == type_:
                return f[1]
        self.fail(f"không nhận {type_}")


class AuditLogTest(RealServerTest):
    def test_logs_match_and_merge_finds_removed_line(self):
        d = tempfile.mkdtemp()
        slog, clog = os.path.join(d, "server.log"), os.path.join(d, "client.log")
        self.start_server(logfile=slog)
        c = self.core()
        self.connect(c, log_file=clog)
        user = f"au_{RUN_ID}"
        self.register_login(c, user)
        for _ in range(3):
            self.assertTrue(self.call(c, "ONLINE_LIST")["ok"])
        self.call(c, "LOGOUT")
        c.wait_status("closed")
        c.close()
        self.srv.stop()                                 # đóng file log của server

        r = subprocess.run([sys.executable, "-I", MERGE, slog, clog], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("không có khung nào mất", r.stdout)

        lines = open(clog, encoding="utf-8").read().splitlines()
        self.assertTrue(any("conn=" in l and " TX seq=1 " in l and "type=HELLO" in l for l in lines))
        self.assertTrue(any(" RX seq=1 " in l and "type=HELLO_RES" in l for l in lines))
        self.assertTrue(any("CLOSE tx_seq=" in l for l in lines))
        # luồng AUDIT trên pipe giống file
        self.assertTrue(any("type=LOGIN" in l for l in c.audit), c.audit[:5])

        # xóa tay một dòng RX của ONLINE_LIST_RES -> merge phải báo đúng khung đó
        victim = [i for i, l in enumerate(lines) if " RX " in l and "type=ONLINE_LIST_RES" in l][-1]
        del lines[victim]
        open(clog, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        r = subprocess.run([sys.executable, "-I", MERGE, slog, clog], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"LOST S->C conn=\d+ seq=\d+ type=ONLINE_LIST_RES")


class PingTest(RealServerTest):
    def test_ping_keeps_connection_past_idle_timeout(self):
        fast = SERVER + "-fast"
        self.assertTrue(os.path.exists(fast), fast)
        self.start_server(exe=fast)                     # đóng sau 4 s im lặng, 2 s chưa đăng nhập
        c = self.core(NETCHAT_PING_MS="1000")
        self.connect(c)
        self.register_login(c, f"pg_{RUN_ID}")
        time.sleep(7)                                   # > 4 s: chỉ PING mới giữ được kết nối
        self.assertTrue(self.call(c, "ONLINE_LIST")["ok"])
        self.assertTrue(any("type=PING" in l and " TX " in l for l in c.audit))
        self.assertTrue(any("type=PONG" in l and " RX " in l for l in c.audit))


class ChatTest(RealServerTest):
    def test_direct_chat_and_offline_delivery(self):
        self.start_server()
        a, b = f"ca_{RUN_ID}", f"cb_{RUN_ID}"
        ca, cb = self.core(), self.core()
        self.connect(ca)
        self.connect(cb)
        self.register_login(ca, a)
        self.register_login(cb, b)
        self.wait_event(cb, "EVT_OFFLINE_MSGS")

        self.assertTrue(self.call(ca, "FRIEND_REQUEST", {"to": b})["ok"])
        self.wait_event(cb, "EVT_FRIEND_REQUEST")
        self.assertTrue(self.call(cb, "FRIEND_ACCEPT", {"from": a})["ok"])

        # cả hai online: EVT_MSG tới tay, có dấu tiếng Việt qua mã hóa
        r = self.call(ca, "MSG_SEND", {"to": b, "text": "chào Bình ạ"})
        self.assertTrue(r["ok"] and r["data"]["delivered"], r)
        ev = self.wait_event(cb, "EVT_MSG")
        self.assertEqual(ev["data"]["text"], "chào Bình ạ")

        # b thoát; a nhắn; b vào lại -> nhận tin offline đúng một lần
        self.call(cb, "LOGOUT")
        cb.wait_status("closed")
        r = self.call(ca, "MSG_SEND", {"to": b, "text": "ngủ chưa?"})
        self.assertTrue(r["ok"] and not r["data"]["delivered"], r)
        self.connect(cb)
        r = self.call(cb, "LOGIN", {"username": b, "password": "123456"})
        self.assertTrue(r["ok"], r)
        off = self.wait_event(cb, "EVT_OFFLINE_MSGS")
        msgs = off["data"]["messages"]
        self.assertEqual([m["text"] for m in msgs], ["ngủ chưa?"])
        r = self.call(cb, "OFFLINE_ACK", {"up_to_msg_id": msgs[-1]["msg_id"]})
        self.assertTrue(r["ok"], r)


class UserSearchTest(RealServerTest):
    def test_search_finds_offline_users_through_core(self):
        self.start_server()
        prefix = f"us_{RUN_ID}"                          # riêng test này: các test khác cũng tạo user mang RUN_ID
        a, b, c = f"{prefix}_a", f"{prefix}_b", f"{prefix}_c"
        ca, cb, cc = self.core(), self.core(), self.core()
        for core in (ca, cb, cc):
            self.connect(core)
        self.register_login(ca, a)
        self.register_login(cb, b)
        self.register_login(cc, c)
        self.call(cb, "LOGOUT")                          # b offline nhưng vẫn là tài khoản đã đăng ký
        cb.wait_status("closed")
        self.assertTrue(self.call(ca, "FRIEND_REQUEST", {"to": c})["ok"])

        r = self.call(ca, "USER_SEARCH", {"query": prefix, "limit": 10, "offset": 0})
        self.assertTrue(r["ok"], r)
        by_name = {u["username"]: u for u in r["data"]["users"]}
        self.assertEqual(sorted(by_name), [b, c])        # không có chính a
        self.assertEqual(r["data"]["total"], 2)
        self.assertEqual((by_name[b]["online"], by_name[b]["relation"]), (False, "none"))
        self.assertEqual((by_name[c]["online"], by_name[c]["relation"]), (True, "pending_out"))
        self.assertEqual(by_name[b]["display_name"], b.upper())

        # phân trang và lỗi đi qua lõi đúng như server trả
        r = self.call(ca, "USER_SEARCH", {"query": prefix, "limit": 1, "offset": 1})
        self.assertEqual(([u["username"] for u in r["data"]["users"]], r["data"]["total"]), ([c], 2))
        r = self.call(ca, "USER_SEARCH", {"query": "x", "limit": 0})
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["code"], 1)


if __name__ == "__main__":
    CORE, SERVER = sys.argv.pop(1), sys.argv.pop(1)
    unittest.main(verbosity=2)
