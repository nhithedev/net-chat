"""Test tích hợp: chạy server thật, nói chuyện bằng socket TCP thô.

Dùng: python3 -I tests/integration.py <server> [<server-timeout-ngắn>]
Mỗi test tự mở kết nối riêng, tự kiểm tra. Server được chạy trên cổng trống.
"""
import json
import os
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

RUN_ID = "%05x" % (int(time.time() * 1000) & 0xFFFFF)


def uname(base):
    """Username duy nhất mỗi lần chạy (user nằm lại trong DB); tối đa 20 ký tự."""
    return (base + "_" + RUN_ID)[:20]


SERVER = None
SERVER_FAST = None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, exe):
        self.port = free_port()
        # Log ra file (không phải pipe): pipe đầy sẽ làm server bị chặn ở fprintf.
        self.logfile = tempfile.TemporaryFile()
        self.framelog_path = tempfile.mktemp(suffix=".log")     # NETCHAT_LOG
        self.proc = subprocess.Popen([exe, str(self.port)],
                                     stdout=subprocess.DEVNULL,
                                     stderr=self.logfile,
                                     env=dict(os.environ, NETCHAT_LOG=self.framelog_path))
        for _ in range(100):                      # chờ server nghe cổng
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server không khởi động được")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.logfile.seek(0)
        self.log = self.logfile.read().decode()
        self.logfile.close()
        with open(self.framelog_path, encoding="utf-8") as f:
            self.framelog = f.read()
        os.remove(self.framelog_path)
        # Tắt bằng SIGTERM phải thoát sạch (mã 0) và không có báo cáo sanitizer.
        problems = [l for l in self.log.splitlines()
                    if "Sanitizer" in l or "runtime error" in l or "SUMMARY" in l]
        if self.proc.returncode != 0 or problems:
            raise AssertionError(
                f"server thoát mã {self.proc.returncode}; log:\n"
                + "\n".join(problems[:10] or self.log.splitlines()[-10:]))


def run_psql(test, sql):
    """Chạy một câu SQL trong container PostgreSQL (netchat-db) để dựng tình huống mà
    giao thức không tạo được. Trong WSL, `docker` của Docker Desktop có thể chỉ là file giả
    báo "could not be found" (chưa bật WSL integration) trong khi `docker.exe` vẫn chạy được,
    nên thử lần lượt cả hai; không cái nào chạy được thì bỏ qua test thay vì báo lỗi."""
    errors = []
    for exe in ("docker", "docker.exe"):
        try:
            subprocess.run([exe, "exec", "netchat-db", "psql", "-U", "chat", "-d", "chat",
                            "-v", "ON_ERROR_STOP=1", "-c", sql],
                           check=True, capture_output=True, timeout=30)
            return
        except (OSError, subprocess.SubprocessError) as e:
            errors.append(f"{exe}: {e}")
    test.skipTest("không chạy được psql trong container netchat-db (%s)" % "; ".join(errors))


HEADER = struct.Struct(">III")          # length, seq, ack (protocol-v2 mục 2)
CAESAR_KEY = 3


def caesar_encode(data):
    return bytes((b + CAESAR_KEY) & 0xFF for b in data)


def caesar_decode(data):
    return bytes((b - CAESAR_KEY) & 0xFF for b in data)


def to_bytes(obj):
    return obj if isinstance(obj, bytes) else json.dumps(
        obj, ensure_ascii=False, separators=(",", ":")).encode()


class Client:
    def __init__(self, port, rcvbuf=None):
        self.sock = socket.socket()
        if rcvbuf:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.sock.settimeout(5)
        self.sock.connect(("127.0.0.1", port))
        self.buf = b""
        self.tx_seq = 0          # seq của khung cuối đã dựng
        self.rx_seq = 0          # seq của khung cuối nhận được (điền vào ack khi gửi)
        self.last_hdr = None     # (seq, ack) của khung vừa nhận
        self.cipher = False      # bật sau HELLO nếu server chọn caesar

    def frame(self, obj, *, seq=None, ack=None):
        """Dựng 1 khung: seq tự tăng, ack = seq cuối đã nhận; mã hóa nếu đã bật."""
        data = to_bytes(obj)
        if self.cipher:
            data = caesar_encode(data)
        if seq is None:
            self.tx_seq += 1
            seq = self.tx_seq
        return HEADER.pack(len(data), seq, self.rx_seq if ack is None else ack) + data

    def send(self, data):
        self.sock.sendall(data)

    def send_msg(self, obj):
        self.send(self.frame(obj))

    def hello(self, enc=("caesar",), **extra):
        """HELLO một mình (dạng rõ), chờ HELLO_RES rồi bật mã hóa nếu được chọn."""
        data = {"proto": 1, "client": "test/0.1", "enc": list(enc)}
        data.update(extra)
        self.send_msg({"type": "HELLO", "id": "k-1", "data": data})
        res = self.recv_msg()
        if res and res.get("ok"):
            self.cipher = res["data"]["enc"] == "caesar"
        return res

    def _pop(self):
        """Lấy 1 message đã có đủ trong buffer, không thì None."""
        if len(self.buf) < HEADER.size:
            return None
        n, seq, ack = HEADER.unpack(self.buf[:HEADER.size])
        if len(self.buf) < HEADER.size + n:
            return None
        payload = self.buf[HEADER.size:HEADER.size + n]
        self.buf = self.buf[HEADER.size + n:]
        self.rx_seq, self.last_hdr = seq, (seq, ack)
        if self.cipher:
            payload = caesar_decode(payload)
        return json.loads(payload.decode())

    def recv_msg(self):
        """Một message JSON; None nếu server đã đóng (EOF sạch)."""
        while True:
            m = self._pop()
            if m is not None:
                return m
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk

    def drain(self):
        """Đọc hết những gì đang có sẵn, không chờ. Trả (danh sách msg, eof)."""
        msgs, eof = [], False
        while select.select([self.sock], [], [], 0)[0]:
            try:
                chunk = self.sock.recv(65536)
            except ConnectionResetError:
                eof = True
                break
            if not chunk:
                eof = True
                break
            self.buf += chunk
        while (m := self._pop()) is not None:
            msgs.append(m)
        return msgs, eof

    def expect_closed(self, timeout=5):
        self.sock.settimeout(timeout)
        try:
            while True:
                if self.sock.recv(65536) == b"":
                    return True
        except ConnectionResetError:
            return True
        except socket.timeout:
            return False

    def close(self):
        self.sock.close()


class NetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server(SERVER)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        if "-v" in sys.argv:
            print(cls.srv.log)

    def client(self, **kw):
        c = Client(self.srv.port, **kw)
        self.addCleanup(c.close)
        return c

    # ---- cơ bản ----------------------------------------------------------
    def test_ping_pong_echoes_id(self):
        c = self.client()
        c.send_msg({"type": "PING", "id": "c-1"})
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": "c-1"})

    def test_wire_bytes_match_protocol_example(self):
        # Ví dụ mục 2: đúng các byte này trên dây (PING seq=5 ack=4). Đây là khung
        # đầu tiên nên seq nhảy cóc: server ghi GAP nhưng vẫn xử lý và trả PONG.
        c = self.client()
        c.send(bytes.fromhex("0000001A0000000500000004")
               + b'{"type":"PING","id":"k-1"}')
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": "k-1"})
        self.assertEqual(c.last_hdr, (1, 5))      # khung đầu server gửi: seq=1, ack=5

    def test_server_fills_seq_and_ack(self):
        c = self.client()
        for i in range(1, 4):
            c.send_msg({"type": "PING", "id": f"p{i}"})
            c.recv_msg()
            self.assertEqual(c.last_hdr, (i, i))  # seq tăng 1, ack = khung đã nhận

    def test_duplicate_seq_is_dropped(self):
        c = self.client()
        c.send(c.frame({"type": "PING", "id": "a"}, seq=1)
               + c.frame({"type": "PING", "id": "dup"}, seq=1)   # trùng: bỏ
               + c.frame({"type": "PING", "id": "c"}, seq=2))
        self.assertEqual([c.recv_msg()["id"], c.recv_msg()["id"]], ["a", "c"])

    # ---- framing ----------------------------------------------------------
    def test_header_split_byte_by_byte(self):
        c = self.client()
        data = c.frame({"type": "PING", "id": "c-2"})
        for i in range(len(data)):
            c.send(data[i:i + 1])
            time.sleep(0.005)
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": "c-2"})

    def test_many_frames_in_one_send(self):
        c = self.client()
        c.send(b"".join(c.frame({"type": "PING", "id": f"c-{i}"})
                        for i in range(10)))
        got = [c.recv_msg()["id"] for _ in range(10)]
        self.assertEqual(got, [f"c-{i}" for i in range(10)])

    def test_frame_split_across_sends(self):
        c = self.client()
        a, b = c.frame({"type": "PING", "id": "A"}), c.frame({"type": "PING", "id": "B"})
        data = a + b
        cut = len(a) + 5                          # mới nhận 5/12 byte header của khung 2
        c.send(data[:cut])
        self.assertEqual(c.recv_msg()["id"], "A")
        time.sleep(0.05)
        c.send(data[cut:])
        self.assertEqual(c.recv_msg()["id"], "B")

    def test_max_size_payload_accepted(self):
        c = self.client()
        base = {"type": "PING", "id": "big", "data": {"pad": ""}}
        overhead = len(json.dumps(base, separators=(",", ":")))
        base["data"]["pad"] = "x" * (65536 - overhead)
        raw = json.dumps(base, separators=(",", ":")).encode()
        self.assertEqual(len(raw), 65536)
        c.send(c.frame(raw))
        self.assertEqual(c.recv_msg()["id"], "big")

    def test_zero_length_is_protocol_error_and_closes(self):
        c = self.client()
        c.send(HEADER.pack(0, 1, 0))
        r = c.recv_msg()
        self.assertEqual(r["error"]["code"], 10)
        self.assertTrue(c.expect_closed())

    def test_oversize_length_is_protocol_error_and_closes(self):
        c = self.client()
        c.send(HEADER.pack(65537, 1, 0))
        r = c.recv_msg()
        self.assertEqual(r["error"]["code"], 10)
        self.assertTrue(c.expect_closed())

    def test_garbage_stream_closes_without_crash(self):
        c = self.client()
        c.send(b"GET / HTTP/1.1\r\n\r\n")         # "GET " = length khổng lồ
        self.assertEqual(c.recv_msg()["error"]["code"], 10)
        self.assertTrue(c.expect_closed())
        d = self.client()                         # server vẫn sống
        d.send_msg({"type": "PING", "id": "ok"})
        self.assertEqual(d.recv_msg()["id"], "ok")

    # ---- HELLO và mã hóa Caesar -------------------------------------------
    def test_hello_negotiates_caesar(self):
        c = self.client()
        r = c.hello(ping_ms=1000)
        self.assertEqual((r["type"], r["id"], r["ok"]), ("HELLO_RES", "k-1", True))
        d = r["data"]
        self.assertEqual((d["proto"], d["enc"], d["ping_ms"], d["max_payload"]),
                         (1, "caesar", 1000, 65536))
        self.assertIsInstance(d["conn_id"], int)
        self.assertTrue(c.cipher)
        # từ đây hai chiều đều mã hóa; tiếng Việt và emoji đi nguyên vẹn
        c.send_msg({"type": "PING", "id": "xin chào Bình 😀"})
        self.assertEqual(c.recv_msg()["id"], "xin chào Bình 😀")

    def test_encrypted_bytes_on_the_wire(self):
        # Byte thật trên dây: payload dịch +3 (header vẫn rõ). Gửi tay payload đã mã
        # hóa, rồi đọc thẳng byte trả về mà không giải mã.
        c = self.client()
        c.hello()
        plain = b'{"type":"PING","id":"k-2"}'
        c.send(HEADER.pack(len(plain), c.tx_seq + 1, c.rx_seq) + caesar_encode(plain))
        buf = b""
        while len(buf) < HEADER.size or len(buf) < HEADER.size + HEADER.unpack(buf[:12])[0]:
            buf += c.sock.recv(4096)
        n = HEADER.unpack(buf[:12])[0]
        wire = buf[12:12 + n]
        self.assertNotIn(b"PONG", wire)                      # không đọc được trên dây
        self.assertEqual(caesar_decode(wire), b'{"type":"PONG","id":"k-2"}')

    def test_plain_frame_after_cipher_is_rejected_not_misread(self):
        c = self.client()
        c.hello()
        c.send(HEADER.pack(26, c.tx_seq + 1, c.rx_seq) + b'{"type":"PING","id":"k-3"}')
        r = c.recv_msg()                                  # server giải mã rác -> JSON hỏng
        self.assertEqual(r["error"]["code"], 1)

    def test_hello_without_enc_stays_plain(self):
        c = self.client()
        r = c.hello(enc=())
        self.assertEqual(r["data"]["enc"], "none")
        self.assertFalse(c.cipher)
        c.send_msg({"type": "PING", "id": "plain"})
        self.assertEqual(c.recv_msg()["id"], "plain")

    def test_hello_unknown_algorithm_falls_back_to_none(self):
        c = self.client()
        self.assertEqual(c.hello(enc=("aes256",))["data"]["enc"], "none")

    def test_hello_twice_rejected(self):
        c = self.client()
        c.hello()
        c.send_msg({"type": "HELLO", "id": "k-9", "data": {"enc": ["caesar"]}})
        r = c.recv_msg()
        self.assertEqual((r["ok"], r["error"]["code"]), (False, 1))

    def test_hello_ping_ms_is_clamped_and_validated(self):
        self.assertEqual(self.client().hello(ping_ms=10)["data"]["ping_ms"], 500)
        self.assertEqual(self.client().hello(ping_ms=999999)["data"]["ping_ms"], 60000)
        self.assertEqual(self.client().hello()["data"]["ping_ms"], 20000)
        r = self.client().hello(ping_ms="nhanh")
        self.assertEqual(r["error"]["code"], 1)
        c = self.client()                                 # "enc" phải là mảng chuỗi
        c.send_msg({"type": "HELLO", "id": "k-1", "data": {"enc": "caesar"}})
        self.assertEqual(c.recv_msg()["error"]["code"], 1)
        c = self.client()
        c.send_msg({"type": "HELLO", "id": "k-1", "data": {"enc": [1, 2]}})
        self.assertEqual(c.recv_msg()["error"]["code"], 1)

    def test_encryption_is_per_connection(self):
        a, b = self.client(), self.client()
        a.hello()                                         # a mã hóa, b không
        b.send_msg({"type": "PING", "id": "b"})
        a.send_msg({"type": "PING", "id": "a"})
        self.assertEqual(b.recv_msg()["id"], "b")
        self.assertEqual(a.recv_msg()["id"], "a")

    # ---- message ----------------------------------------------------------
    def test_invalid_json_keeps_connection(self):
        c = self.client()
        c.send(c.frame(b"{not json"))
        self.assertEqual(c.recv_msg()["error"]["code"], 1)
        c.send_msg({"type": "PING", "id": "after"})
        self.assertEqual(c.recv_msg()["id"], "after")

    def test_unknown_type(self):
        c = self.client()
        c.send_msg({"type": "NOPE", "id": "c-7"})
        r = c.recv_msg()
        self.assertEqual((r["id"], r["ok"], r["error"]["code"]), ("c-7", False, 1))

    def test_missing_id(self):
        c = self.client()
        c.send_msg({"type": "LOGIN", "data": {}})
        r = c.recv_msg()
        self.assertEqual(r["error"]["code"], 1)
        self.assertNotIn("id", r)

    def test_auth_required_before_login(self):
        c = self.client()
        c.send_msg({"type": "FRIEND_LIST", "id": "c-3"})
        r = c.recv_msg()
        self.assertEqual((r["type"], r["id"], r["error"]["code"]),
                         ("FRIEND_LIST_RES", "c-3", 2))

    def test_ping_with_data_and_without_id(self):
        c = self.client()
        c.send_msg({"type": "PING", "data": {"t": 1}})
        self.assertEqual(c.recv_msg(), {"type": "PONG"})

    def test_pong_from_client_is_ignored(self):
        c = self.client()
        c.send_msg({"type": "PONG"})
        c.send_msg({"type": "PING", "id": "x"})
        self.assertEqual(c.recv_msg()["id"], "x")  # không có phản hồi cho PONG

    def test_utf8_roundtrip_not_needed_but_unicode_id_ok(self):
        c = self.client()
        c.send_msg({"type": "PING", "id": "xin chào Bình 😀"})
        self.assertEqual(c.recv_msg()["id"], "xin chào Bình 😀")

    def test_rate_limit(self):
        c = self.client()
        c.send(b"".join(c.frame({"type": "PING", "id": str(i)})
                        for i in range(80)))
        codes = []
        for _ in range(80):
            r = c.recv_msg()
            codes.append(r.get("error", {}).get("code", 0))
        self.assertIn(9, codes)                   # có ERR_RATE_LIMIT
        self.assertGreaterEqual(codes.count(0), 20)

    # ---- kết nối ----------------------------------------------------------
    def test_abrupt_close_mid_frame_does_not_break_server(self):
        c = self.client()
        c.send(HEADER.pack(100, 1, 0) + b"{\"typ")  # khung dở rồi bỏ
        c.close()
        time.sleep(0.1)
        d = self.client()
        d.send_msg({"type": "PING", "id": "alive"})
        self.assertEqual(d.recv_msg()["id"], "alive")

    def test_many_concurrent_connections(self):
        clients = [self.client() for _ in range(300)]
        for i, c in enumerate(clients):
            c.send_msg({"type": "PING", "id": f"n{i}"})
        for i, c in enumerate(clients):
            self.assertEqual(c.recv_msg()["id"], f"n{i}")

    def test_connect_disconnect_churn(self):
        for _ in range(200):
            c = Client(self.srv.port)
            c.send_msg({"type": "PING", "id": "q"})
            c.recv_msg()
            c.close()
        d = self.client()
        d.send_msg({"type": "PING", "id": "end"})
        self.assertEqual(d.recv_msg()["id"], "end")

    def test_slow_reader_gets_disconnected(self):
        # Client không đọc, server cứ bị hỏi -> hàng đợi gửi vượt 1 MB -> đóng.
        # Để tránh bị kernel nuốt hết, client thu nhỏ bộ đệm nhận.
        c = self.client(rcvbuf=4096)
        c.sock.settimeout(0.5)
        closed = False
        try:
            for _ in range(60000):
                c.sock.sendall(c.frame({"type": "PING", "id": "s" * 2000}))  # seq khác nhau
        except (socket.timeout, BrokenPipeError, ConnectionResetError):
            closed = True
        # dù sendall có kẹt hay không, kết nối phải bị server cắt
        c.sock.settimeout(10)
        drained = 0
        try:
            while True:
                chunk = c.sock.recv(1 << 16)
                if not chunk:
                    closed = True
                    break
                drained += len(chunk)
        except ConnectionResetError:
            closed = True
        self.assertTrue(closed)
        # server vẫn phục vụ người khác
        d = self.client()
        d.send_msg({"type": "PING", "id": "fine"})
        self.assertEqual(d.recv_msg()["id"], "fine")

    def test_large_responses_fully_delivered_via_epollout(self):
        # Client thu nhỏ bộ đệm nhận và chưa đọc: server phải ghi dở, giữ phần
        # còn lại trong hàng đợi, rồi gửi nốt khi socket ghi được (EPOLLOUT).
        # 12 x ~60 KB = ~720 KB, dưới giới hạn hàng đợi 1 MB.
        c = self.client(rcvbuf=4096)
        n = 12
        for i in range(n):
            pad = chr(ord("a") + i) * 60000
            c.send_msg({"type": "PING", "id": f"{i}:{pad}"})
        time.sleep(1.0)                           # để hàng đợi phía server đầy
        for i in range(n):
            r = c.recv_msg()
            self.assertEqual(r["type"], "PONG")
            self.assertEqual(r["id"], f"{i}:" + chr(ord("a") + i) * 60000)


class AuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(SERVER)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def client(self):
        c = Client(self.server.port)
        self.addCleanup(c.close)
        return c

    def call(self, c, type_, data, id_="c-1"):
        c.send_msg({"type": type_, "id": id_, "data": data})
        return c.recv_msg()

    def register(self, c, user, pw="123456", name="Tên"):
        return self.call(c, "REGISTER", {"username": user, "password": pw,
                                         "display_name": name})

    def test_register_then_login(self):
        c = self.client()
        r = self.register(c, uname("an_test"), name="Ân")
        self.assertEqual((r["type"], r["id"], r["ok"]), ("REGISTER_RES", "c-1", True))
        r = self.call(c, "LOGIN", {"username": uname("an_test").upper(), "password": "123456"}, "c-2")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["data"]["username"], uname("an_test"))
        self.assertEqual(r["data"]["display_name"], "Ân")
        self.assertRegex(r["data"]["token"], r"^[0-9a-f]{64}$")
        evt = c.recv_msg()
        self.assertEqual(evt, {"type": "EVT_OFFLINE_MSGS", "data": {"messages": []}})
        # đã xác thực: lệnh cần đăng nhập không còn ERR_NOT_AUTHENTICATED
        c.send_msg({"type": "ONLINE_LIST", "id": "c-3"})
        self.assertTrue(c.recv_msg()["ok"])

    def test_register_duplicate(self):
        c = self.client()
        self.assertTrue(self.register(c, uname("dup_user"))["ok"])
        r = self.register(c, uname("dup_user").upper())
        self.assertEqual(r["error"]["code"], 6)

    def test_register_validation(self):
        c = self.client()
        bad = [
            dict(user="ab"), dict(user="a" * 21), dict(user="co dau"),
            dict(user="hợp_lệ"), dict(user="okuser", pw="12345"),
            dict(user="okuser", pw="x" * 65), dict(user="okuser", name=""),
            dict(user="okuser", name="x" * 31),
        ]
        for kw in bad:
            r = self.register(c, **kw)
            self.assertEqual(r["error"]["code"], 1, kw)
        r = self.call(c, "REGISTER", {"username": "okuser"})
        self.assertEqual(r["error"]["code"], 1)

    def test_login_errors(self):
        c = self.client()
        self.register(c, uname("err_user"))
        r = self.call(c, "LOGIN", {"username": uname("nobody"), "password": "123456"})
        self.assertEqual(r["error"]["code"], 1001)
        r = self.call(c, "LOGIN", {"username": uname("err_user"), "password": "wrong!!"})
        self.assertEqual(r["error"]["code"], 1002)
        r = self.call(c, "LOGIN", {"username": uname("err_user")})
        self.assertEqual(r["error"]["code"], 1)

    def test_login_elsewhere_kicks_old_connection(self):
        a, b = self.client(), self.client()
        self.register(a, uname("kick_user"))
        self.assertTrue(self.call(a, "LOGIN", {"username": uname("kick_user"),
                                               "password": "123456"})["ok"])
        a.recv_msg()  # EVT_OFFLINE_MSGS
        self.assertTrue(self.call(b, "LOGIN", {"username": uname("kick_user"),
                                               "password": "123456"})["ok"])
        r = a.recv_msg()
        self.assertEqual(r, {"type": "EVT_KICKED", "data": {"reason": "login_elsewhere"}})
        a.expect_closed()
        # kết nối mới vẫn dùng được sau khi kết nối cũ đóng
        b.recv_msg()
        b.send_msg({"type": "ONLINE_LIST", "id": "c-9"})
        self.assertTrue(b.recv_msg()["ok"])

    def login(self, c, user, pw="123456"):
        self.register(c, user)
        r = self.call(c, "LOGIN", {"username": user, "password": pw}, "c-2")
        self.assertTrue(r["ok"], r)
        self.assertEqual(c.recv_msg()["type"], "EVT_OFFLINE_MSGS")
        return r["data"]["token"]

    def test_resume_with_token(self):
        a = self.client()
        token = self.login(a, uname("res_user"))
        a.close()                               # rớt mạng
        b = self.client()
        r = self.call(b, "RESUME", {"token": token}, "r-1")
        self.assertEqual((r["type"], r["id"], r["ok"]), ("RESUME_RES", "r-1", True), r)
        self.assertEqual(r["data"]["username"], uname("res_user"))
        self.assertEqual(r["data"]["display_name"], "Tên")
        self.assertEqual(b.recv_msg()["type"], "EVT_OFFLINE_MSGS")
        # đã xác thực thật: lệnh cần đăng nhập không còn ERR_NOT_AUTHENTICATED
        b.send_msg({"type": "ONLINE_LIST", "id": "r-2"})
        self.assertTrue(b.recv_msg()["ok"])
        # token dùng lại được cho lần rớt mạng sau
        b.close()
        c = self.client()
        self.assertTrue(self.call(c, "RESUME", {"token": token}, "r-3")["ok"])

    def test_resume_bad_token(self):
        c = self.client()
        for tok in ("0" * 64, "xyz", "A" * 64):
            r = self.call(c, "RESUME", {"token": tok}, "r-1")
            self.assertEqual((r["ok"], r["error"]["code"]), (False, 1003), tok)
        r = self.call(c, "RESUME", {}, "r-2")
        self.assertEqual(r["error"]["code"], 1)

    def test_resume_expired_token(self):
        a = self.client()
        token = self.login(a, uname("exp_user"))
        a.close()
        time.sleep(0.3)
        # giả lập hết 60 giây: sửa thẳng hạn trong DB
        run_psql(self, f"UPDATE sessions SET expires_at = now() - interval '1 second' "
                       f"WHERE token = '{token}'")
        b = self.client()
        r = self.call(b, "RESUME", {"token": token}, "r-1")
        self.assertEqual(r["error"]["code"], 1003)

    def test_resume_while_authenticated_rejected(self):
        a = self.client()
        token = self.login(a, uname("res_twice"))
        r = self.call(a, "RESUME", {"token": token}, "r-1")
        self.assertEqual(r["error"]["code"], 1)

    def test_resume_kicks_other_connection(self):
        a = self.client()
        token = self.login(a, uname("res_kick"))
        b = self.client()
        self.assertTrue(self.call(b, "RESUME", {"token": token}, "r-1")["ok"])
        self.assertEqual(a.recv_msg(), {"type": "EVT_KICKED", "data": {"reason": "login_elsewhere"}})

    def test_resume_notifies_friends(self):
        an, binh = self.client(), self.client()
        an_name, binh_name = uname("res_an"), uname("res_binh")
        token = self.login(an, an_name)
        self.login(binh, binh_name)
        self.call(an, "FRIEND_REQUEST", {"to": binh_name}, "f-1")
        self.assertEqual(binh.recv_msg()["type"], "EVT_FRIEND_REQUEST")
        self.call(binh, "FRIEND_ACCEPT", {"from": an_name}, "f-2")
        self.assertEqual(an.recv_msg()["type"], "EVT_FRIEND_ACCEPTED")
        an.close()
        evt = binh.recv_msg()
        self.assertEqual((evt["type"], evt["data"]["username"]), ("EVT_USER_OFFLINE", an_name))
        an2 = self.client()
        self.assertTrue(self.call(an2, "RESUME", {"token": token}, "r-1")["ok"])
        evt = binh.recv_msg()
        self.assertEqual((evt["type"], evt["data"]["username"]), ("EVT_USER_ONLINE", an_name))

    def test_logout_revokes_token_and_closes(self):
        an, binh = self.client(), self.client()
        an_name, binh_name = uname("lo_an"), uname("lo_binh")
        token = self.login(an, an_name)
        self.login(binh, binh_name)
        self.call(an, "FRIEND_REQUEST", {"to": binh_name}, "f-1")
        binh.recv_msg()
        self.call(binh, "FRIEND_ACCEPT", {"from": an_name}, "f-2")
        an.recv_msg()
        r = self.call(an, "LOGOUT", {}, "o-1")
        self.assertEqual((r["type"], r["id"], r["ok"]), ("LOGOUT_RES", "o-1", True))
        self.assertTrue(an.expect_closed())
        evt = binh.recv_msg()
        self.assertEqual((evt["type"], evt["data"]["username"]), ("EVT_USER_OFFLINE", an_name))
        # token đã hủy: không RESUME được
        c = self.client()
        r = self.call(c, "RESUME", {"token": token}, "r-1")
        self.assertEqual(r["error"]["code"], 1003)
        # đăng nhập lại bình thường
        r = self.call(c, "LOGIN", {"username": an_name, "password": "123456"}, "l-1")
        self.assertTrue(r["ok"], r)

    def test_logout_requires_login(self):
        c = self.client()
        r = self.call(c, "LOGOUT", {}, "o-1")
        self.assertEqual(r["error"]["code"], 2)

    def test_second_login_on_same_connection_rejected(self):
        c = self.client()
        self.register(c, uname("twice_user"))
        self.call(c, "LOGIN", {"username": uname("twice_user"), "password": "123456"})
        c.recv_msg()
        r = self.call(c, "LOGIN", {"username": uname("twice_user"), "password": "123456"})
        self.assertEqual(r["error"]["code"], 1)


class ChatCase(unittest.TestCase):
    """Nền chung: một server, nhiều kết nối đã đăng nhập, gọi request và chờ event."""

    @classmethod
    def setUpClass(cls):
        cls.server = Server(SERVER)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def login(self, user, register=True):
        c = Client(self.server.port)
        self.addCleanup(c.close)
        c.events = []
        if register:
            self.call(c, "REGISTER", username=user, password="123456", display_name=user)
        self.assertTrue(self.call(c, "LOGIN", username=user, password="123456")["ok"])
        return c

    def call(self, c, type_, **data):
        c.send_msg({"type": type_, "id": "f-1", "data": data})
        while True:
            m = c.recv_msg()
            if m.get("id") == "f-1":
                return m
            c.events.append(m)

    def code(self, c, type_, **data):
        res = self.call(c, type_, **data)
        return 0 if res["ok"] else res["error"]["code"]

    def event(self, c, type_):
        while True:
            for i, m in enumerate(c.events):
                if m["type"] == type_:
                    return c.events.pop(i)["data"]
            c.events.append(c.recv_msg())

    def make_friends(self, ca, a, cb, b):
        self.assertEqual(self.code(ca, "FRIEND_REQUEST", to=b), 0)
        self.assertEqual(self.event(cb, "EVT_FRIEND_REQUEST")["from"], a)
        self.assertEqual(self.code(cb, "FRIEND_ACCEPT", **{"from": a}), 0)
        self.assertEqual(self.event(ca, "EVT_FRIEND_ACCEPTED")["username"], b)


class FriendChatTest(ChatCase):
    """ONLINE_LIST, bạn bè và chat 1-1 giữa hai kết nối thật."""

    def setUp(self):
        FriendChatTest.seq = getattr(FriendChatTest, "seq", 0) + 1
        self.a = ("fa%d_%s" % (self.seq, RUN_ID))[:20]
        self.b = ("fb%d_%s" % (self.seq, RUN_ID))[:20]
        self.ca, self.cb = self.login(self.a), self.login(self.b)

    def befriend(self):
        self.make_friends(self.ca, self.a, self.cb, self.b)

    def test_online_list(self):
        users = [u["username"] for u in self.call(self.ca, "ONLINE_LIST")["data"]["users"]]
        self.assertIn(self.a, users)
        self.assertIn(self.b, users)

    def test_friend_request_errors(self):
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to=self.a), 1)
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to="khong_ton_tai"), 7)
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to=self.b), 0)
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to=self.b), 6)
        pending = self.call(self.cb, "FRIEND_LIST")["data"]
        self.assertEqual(pending["pending_in"], [self.a])

    def test_reject_then_request_again(self):
        self.code(self.ca, "FRIEND_REQUEST", to=self.b)
        self.assertEqual(self.code(self.cb, "FRIEND_REJECT", **{"from": self.a}), 0)
        self.assertEqual(self.event(self.ca, "EVT_FRIEND_REJECTED")["username"], self.b)
        self.assertEqual(self.code(self.cb, "FRIEND_ACCEPT", **{"from": self.a}), 7)
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to=self.b), 0)

    def test_friend_list_and_remove(self):
        self.befriend()
        friends = self.call(self.ca, "FRIEND_LIST")["data"]["friends"]
        self.assertEqual(friends, [{"username": self.b, "display_name": self.b, "online": True}])
        self.assertEqual(self.code(self.ca, "FRIEND_REMOVE", username=self.b), 0)
        self.assertEqual(self.event(self.cb, "EVT_FRIEND_REMOVED")["username"], self.a)
        self.assertEqual(self.code(self.ca, "FRIEND_REMOVE", username=self.b), 7)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="hi"), 0)  # hủy kết bạn không chặn nhắn tin

    def test_chat_with_stranger(self):
        # Chưa kết bạn vẫn nhắn và mở lịch sử được; người không tồn tại thì NOT_FOUND.
        sent = self.call(self.ca, "MSG_SEND", to=self.b, text="chào người lạ")["data"]
        self.assertTrue(sent["delivered"])
        self.assertEqual(self.event(self.cb, "EVT_MSG")["text"], "chào người lạ")
        history = self.call(self.cb, "CHAT_OPEN", **{"with": self.a})["data"]["history"]
        self.assertEqual([m["msg_id"] for m in history], [sent["msg_id"]])
        self.assertEqual(self.code(self.ca, "MSG_SEND", to="khong_ton_tai", text="hi"), 7)
        self.assertEqual(self.code(self.ca, "CHAT_OPEN", **{"with": "khong_ton_tai"}), 7)

    def test_chat_online_and_history(self):
        self.befriend()
        sent = self.call(self.ca, "MSG_SEND", to=self.b, text="xin chào")["data"]
        self.assertTrue(sent["delivered"])
        self.assertEqual(self.event(self.cb, "EVT_MSG")["text"], "xin chào")
        history = self.call(self.cb, "CHAT_OPEN", **{"with": self.a})["data"]["history"]
        self.assertEqual([m["msg_id"] for m in history], [sent["msg_id"]])
        self.assertEqual(self.code(self.cb, "CHAT_CLOSE", **{"with": self.a}), 0)

    def test_chat_offline_peer(self):
        self.befriend()
        self.call(self.ca, "CHAT_OPEN", **{"with": self.b})
        self.call(self.cb, "LOGOUT")
        self.assertEqual(self.event(self.ca, "EVT_PEER_DISCONNECTED")["username"], self.b)
        self.assertFalse(self.call(self.ca, "MSG_SEND", to=self.b, text="sau")["data"]["delivered"])
        again = self.login(self.b, register=False)
        history = self.call(again, "CHAT_OPEN", **{"with": self.a})["data"]["history"]
        self.assertEqual(history[-1]["text"], "sau")

    def test_stranger_peer_disconnected(self):
        # Không phải bạn: không có EVT_USER_OFFLINE, nhưng đang mở chat với nhau thì vẫn biết bên kia rớt.
        self.call(self.ca, "CHAT_OPEN", **{"with": self.b})
        self.call(self.cb, "CHAT_OPEN", **{"with": self.a})
        self.call(self.cb, "LOGOUT")
        self.assertEqual(self.event(self.ca, "EVT_PEER_DISCONNECTED")["username"], self.b)
        self.assertEqual([m for m in self.ca.events if m["type"] == "EVT_USER_OFFLINE"], [])

    def test_stranger_not_chatting_gets_nothing(self):
        # Chưa mở chat với nhau thì người lạ không nhận event nào khi bên kia rớt.
        self.call(self.cb, "LOGOUT")
        self.call(self.ca, "FRIEND_LIST")
        self.assertEqual([m["type"] for m in self.ca.events if m["type"] != "EVT_OFFLINE_MSGS"], [])

    def sync(self, c):
        """Một request chạy xong thì mọi event server đã xếp trước đó cho c cũng đã tới."""
        self.call(c, "FRIEND_LIST")

    def test_chat_close_stops_chat_on_both_sides(self):
        self.befriend()
        self.call(self.ca, "CHAT_OPEN", **{"with": self.b})
        self.call(self.cb, "CHAT_OPEN", **{"with": self.a})
        self.assertEqual(self.code(self.ca, "CHAT_CLOSE", **{"with": self.b}), 0)
        self.assertEqual(self.event(self.cb, "EVT_CHAT_CLOSED")["username"], self.a)
        # Bên kia đã dừng chat nên đóng lại lần nữa không báo lại.
        self.assertEqual(self.code(self.ca, "CHAT_CLOSE", **{"with": self.b}), 0)
        self.sync(self.cb)
        self.assertEqual([m for m in self.cb.events if m["type"] == "EVT_CHAT_CLOSED"], [])
        # a thoát sau khi chat đã dừng: b chỉ thấy bạn offline, không có EVT_PEER_DISCONNECTED.
        self.call(self.ca, "LOGOUT")
        self.assertEqual(self.event(self.cb, "EVT_USER_OFFLINE")["username"], self.a)
        self.sync(self.cb)
        self.assertEqual([m for m in self.cb.events if m["type"] == "EVT_PEER_DISCONNECTED"], [])

    def test_message_limits(self):
        self.befriend()
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text=""), 1)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="x" * 4000), 0)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="x" * 4001), 8)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="ộ" * 2000), 8)


class UserSearchTest(ChatCase):
    """USER_SEARCH: tìm trong mọi user đã đăng ký (kể cả offline), kèm online và quan hệ."""

    def setUp(self):
        # Mỗi test một tiền tố riêng ("s<n>_<RUN_ID>") để tìm theo đó không lẫn user của test khác
        # hay của lần chạy trước (user và quan hệ bạn bè nằm lại trong DB).
        UserSearchTest.n = getattr(UserSearchTest, "n", 0) + 1
        self.kw = "s%d_%s" % (self.n, RUN_ID)
        self.me, self.ann, self.bob, self.cat = ("%s_%s" % (self.kw, s) for s in ("me", "ann", "bob", "cat"))
        self.cme, self.cann = self.login(self.me), self.login(self.ann)
        cbob = self.login(self.bob)                # đã đăng ký rồi ngắt kết nối: offline nhưng vẫn tìm thấy
        self.call(cbob, "LOGOUT")
        self.assertTrue(cbob.expect_closed())
        self.ccat = self.login(self.cat)

    def search(self, query=None, **extra):
        if query is not None:
            extra["query"] = query
        res = self.call(self.cme, "USER_SEARCH", **extra)
        self.assertTrue(res["ok"], res)
        return res["data"]

    def names(self, query, **extra):
        return [u["username"] for u in self.search(query, **extra)["users"]]

    def test_finds_offline_users_and_excludes_self(self):
        data = self.search(self.kw)
        self.assertEqual([u["username"] for u in data["users"]], [self.ann, self.bob, self.cat])
        self.assertEqual(data["total"], 3)
        self.assertEqual({u["username"]: u["online"] for u in data["users"]},
                         {self.ann: True, self.bob: False, self.cat: True})
        self.assertEqual(data["users"][0]["display_name"], self.ann)

    def test_relation(self):
        self.make_friends(self.cme, self.me, self.cann, self.ann)
        self.assertEqual(self.code(self.cme, "FRIEND_REQUEST", to=self.bob), 0)
        self.assertEqual(self.code(self.ccat, "FRIEND_REQUEST", to=self.me), 0)
        rel = {u["username"]: u["relation"] for u in self.search(self.kw)["users"]}
        self.assertEqual(rel, {self.ann: "friend", self.bob: "pending_out", self.cat: "pending_in"})

    def test_case_insensitive_and_display_name(self):
        self.assertEqual(self.names(self.kw.upper() + "_ANN"), [self.ann])
        other = Client(self.server.port)
        self.addCleanup(other.close)
        name = "%s_zed" % self.kw
        self.call(other, "REGISTER", username=name, password="123456", display_name="Trần Quỳnh Chi")
        self.assertIn(name, self.names("quỳnh"))
        self.assertIn(name, self.names("TRẦN QUỲNH"))

    def test_ordering_exact_then_prefix_then_name(self):
        # "aaa" đứng trước "ann" theo chữ cái nhưng chỉ khớp qua display_name; "annex" khớp tiền tố.
        other = Client(self.server.port)
        self.addCleanup(other.close)
        aaa, annex = "%s_aaa" % self.kw, "%s_annex" % self.kw
        self.call(other, "REGISTER", username=aaa, password="123456", display_name=self.ann)
        self.call(other, "REGISTER", username=annex, password="123456", display_name="annex")
        self.assertEqual(self.names(self.ann), [self.ann, annex, aaa])
        self.assertEqual(self.names(self.kw + "_b"), [self.bob])

    def test_paging(self):
        first = self.search(self.kw, limit=2)
        self.assertEqual(([u["username"] for u in first["users"]], first["total"]), ([self.ann, self.bob], 3))
        second = self.search(self.kw, limit=2, offset=2)
        self.assertEqual(([u["username"] for u in second["users"]], second["total"]), ([self.cat], 3))
        beyond = self.search(self.kw, offset=100)
        self.assertEqual((beyond["users"], beyond["total"]), ([], 3))

    def test_like_wildcards_are_literal(self):
        self.assertEqual(self.search(self.kw[:2] + "%")["total"], 0)
        self.assertEqual(self.search("%")["total"], 0)
        self.assertEqual(self.search("\\")["total"], 0)
        self.assertEqual(self.search(self.kw[:-1] + "_")["total"], 0)           # "_" không phải ký tự đại diện

    def test_defaults_and_empty_query(self):
        data = self.search()                      # không tham số: mọi user, tối đa 20
        self.assertTrue(data["total"] >= 3)
        self.assertEqual(len(data["users"]), min(20, data["total"]))
        self.assertNotIn(self.me, [u["username"] for u in data["users"]])
        self.assertEqual(self.search("")["total"], data["total"])

    def test_bad_requests(self):
        for bad in ({"query": 5}, {"query": "x" * 31}, {"query": "ộ" * 31},     # 30 ký tự, không phải byte
                    {"limit": 0}, {"limit": 51}, {"limit": "5"}, {"offset": -1}, {"offset": 1.5}):
            self.assertEqual(self.code(self.cme, "USER_SEARCH", **bad), 1, bad)
        self.assertEqual(self.code(self.cme, "USER_SEARCH", query="ộ" * 30, limit=50), 0)

    def test_requires_login(self):
        c = Client(self.server.port)
        self.addCleanup(c.close)
        self.assertEqual(self.code(c, "USER_SEARCH", query="a"), 2)


class OfflineTest(ChatCase):
    """Tin 1-1 gửi lúc người nhận offline: EVT_OFFLINE_MSGS và OFFLINE_ACK."""

    def setUp(self):
        OfflineTest.n = getattr(OfflineTest, "n", 0) + 1
        self.a = ("oa%d_%s" % (self.n, RUN_ID))[:20]
        self.b = ("ob%d_%s" % (self.n, RUN_ID))[:20]
        self.ca, self.cb = self.login(self.a), self.login(self.b)
        self.make_friends(self.ca, self.a, self.cb, self.b)

    def test_offline_delivered_at_least_once_until_acked(self):
        self.call(self.cb, "LOGOUT")
        sent = [self.call(self.ca, "MSG_SEND", to=self.b, text="tin %d" % i)["data"] for i in range(2)]
        self.assertFalse(any(s["delivered"] for s in sent))

        # Đăng nhập lại: nhận cả hai, nhưng chưa ACK nên lần sau vẫn nhận lại.
        again = self.login(self.b, register=False)
        msgs = self.event(again, "EVT_OFFLINE_MSGS")["messages"]
        self.assertEqual([m["msg_id"] for m in msgs], [s["msg_id"] for s in sent])
        self.assertEqual(msgs[0]["kind"], "direct")
        self.assertEqual((msgs[0]["from"], msgs[0]["text"]), (self.a, "tin 0"))
        again.close()

        third = self.login(self.b, register=False)
        msgs = self.event(third, "EVT_OFFLINE_MSGS")["messages"]
        self.assertEqual(len(msgs), 2)
        self.assertEqual(self.code(third, "OFFLINE_ACK", up_to_msg_id=msgs[-1]["msg_id"]), 0)
        third.close()

        fourth = self.login(self.b, register=False)
        self.assertEqual(self.event(fourth, "EVT_OFFLINE_MSGS")["messages"], [])

    def test_offline_batch_is_capped_to_one_frame(self):
        # 18 tin x 4000 byte không vừa một khung 65536 byte: batch phải được cắt, phần còn
        # lại đến ở batch kế sau OFFLINE_ACK, không tin nào bị mất hay đứng chờ mãi.
        self.call(self.cb, "LOGOUT")
        ids = []
        for i in range(18):
            if i == 9:
                time.sleep(1.1)                   # chia hai nhịp để không chạm 20 message/giây
            r = self.call(self.ca, "MSG_SEND", to=self.b, text=str(i % 10) * 4000)
            ids.append(r["data"]["msg_id"])
        again = self.login(self.b, register=False)
        got = self.event(again, "EVT_OFFLINE_MSGS")["messages"]
        self.assertTrue(0 < len(got) < 18)
        while len(got) < 18:
            self.assertEqual(self.code(again, "OFFLINE_ACK", up_to_msg_id=got[-1]["msg_id"]), 0)
            batch = self.event(again, "EVT_OFFLINE_MSGS")["messages"]
            self.assertTrue(batch)
            got += batch
        self.assertEqual([m["msg_id"] for m in got], ids)

    def test_ack_only_covers_the_batch_that_was_sent(self):
        self.call(self.cb, "LOGOUT")
        first = self.call(self.ca, "MSG_SEND", to=self.b, text="một")["data"]
        again = self.login(self.b, register=False)
        self.assertEqual(len(self.event(again, "EVT_OFFLINE_MSGS")["messages"]), 1)
        later = self.call(self.ca, "MSG_SEND", to=self.b, text="hai")["data"]   # b đang online
        self.assertTrue(later["delivered"])
        self.assertEqual(self.code(again, "OFFLINE_ACK", up_to_msg_id=10 ** 15), 0)
        again.close()
        # Mốc ACK quá lớn bị cắt về batch đã gửi: tin "một" đã giao, tin "hai" đã giao lúc online.
        last = self.login(self.b, register=False)
        self.assertEqual(self.event(last, "EVT_OFFLINE_MSGS")["messages"], [])
        self.assertEqual(self.code(last, "OFFLINE_ACK", up_to_msg_id=-1), 1)


class GroupTest(ChatCase):
    """Nhóm chat: tạo, mời, vào, đuổi, rời, nhắn, tin offline của nhóm."""

    def setUp(self):
        GroupTest.n = getattr(GroupTest, "n", 0) + 1
        self.a, self.b, self.c = [("g%s%d_%s" % (x, self.n, RUN_ID))[:20] for x in "abc"]
        self.ca, self.cb, self.cc = self.login(self.a), self.login(self.b), self.login(self.c)
        self.make_friends(self.ca, self.a, self.cb, self.b)    # c không phải bạn của ai

    def new_group(self, name="nhóm thử"):
        r = self.call(self.ca, "GROUP_CREATE", name=name)
        self.assertTrue(r["ok"])
        return r["data"]["group_id"]

    def join_b(self, gid):
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.b), 0)
        self.assertEqual(self.event(self.cb, "EVT_GROUP_INVITE")["group_id"], gid)
        members = self.call(self.cb, "GROUP_ACCEPT", group_id=gid)["data"]["members"]
        self.assertEqual([m["username"] for m in members], [self.a, self.b])
        self.assertEqual(self.event(self.ca, "EVT_GROUP_JOINED"), {"group_id": gid, "username": self.b})

    def test_create_validation(self):
        self.assertEqual(self.code(self.ca, "GROUP_CREATE", name=""), 1)
        self.assertEqual(self.code(self.ca, "GROUP_CREATE", name="x" * 41), 1)
        self.assertEqual(self.code(self.ca, "GROUP_CREATE", name="x" * 40), 0)

    def test_invite_rules(self):
        gid = self.new_group()
        self.assertEqual(self.code(self.cb, "GROUP_INVITE", group_id=gid, username=self.a), 5)  # b chưa vào nhóm
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.c), 4)  # không phải bạn
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username="khong_ton_tai"), 7)
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.b), 0)
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.b), 6)  # đã mời rồi
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=10 ** 12, username=self.b), 5)
        lst = self.call(self.cb, "GROUP_LIST")["data"]
        self.assertEqual(lst["groups"], [])
        self.assertEqual(lst["invites"], [{"group_id": gid, "name": "nhóm thử", "from": self.a}])

    def test_decline_then_invite_again(self):
        gid = self.new_group()
        self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.b)
        self.assertEqual(self.code(self.cb, "GROUP_DECLINE", group_id=gid), 0)
        self.assertEqual(self.code(self.cb, "GROUP_DECLINE", group_id=gid), 7)
        self.assertEqual(self.code(self.cb, "GROUP_ACCEPT", group_id=gid), 7)
        self.assertEqual(self.code(self.ca, "GROUP_INVITE", group_id=gid, username=self.b), 0)

    def test_group_chat_and_history(self):
        gid = self.new_group()
        self.join_b(gid)
        sent = self.call(self.cb, "GROUP_MSG_SEND", group_id=gid, text="chào cả nhóm")["data"]
        got = self.event(self.ca, "EVT_GROUP_MSG")
        self.assertEqual((got["group_id"], got["msg_id"], got["from"], got["text"]),
                         (gid, sent["msg_id"], self.b, "chào cả nhóm"))
        self.assertEqual(self.code(self.cc, "GROUP_MSG_SEND", group_id=gid, text="lén"), 5)
        self.assertEqual(self.code(self.cc, "GROUP_HISTORY", group_id=gid), 5)
        self.assertEqual(self.code(self.cc, "GROUP_MEMBERS", group_id=gid), 5)
        self.assertEqual(self.code(self.ca, "GROUP_MSG_SEND", group_id=gid, text="x" * 4001), 8)
        history = self.call(self.ca, "GROUP_HISTORY", group_id=gid)["data"]["history"]
        self.assertEqual([m["text"] for m in history], ["chào cả nhóm"])
        members = self.call(self.ca, "GROUP_MEMBERS", group_id=gid)["data"]["members"]
        self.assertTrue(all(m["online"] for m in members))
        self.assertEqual(self.call(self.ca, "GROUP_LIST")["data"]["groups"],
                         [{"group_id": gid, "name": "nhóm thử", "owner": self.a}])
        # người gửi không nhận lại tin của chính mình
        self.cb.send_msg({"type": "PING", "id": "p"})
        self.assertNotIn("EVT_GROUP_MSG", [m["type"] for m in self.drain_until_pong(self.cb)])

    def drain_until_pong(self, c):
        msgs = []
        while True:
            m = c.recv_msg()
            if m["type"] == "PONG":
                return msgs
            msgs.append(m)

    def test_kick_and_leave(self):
        gid = self.new_group()
        self.join_b(gid)
        self.assertEqual(self.code(self.cb, "GROUP_KICK", group_id=gid, username=self.a), 3)   # không phải owner
        self.assertEqual(self.code(self.cc, "GROUP_KICK", group_id=gid, username=self.a), 5)
        self.assertEqual(self.code(self.ca, "GROUP_KICK", group_id=gid, username=self.c), 7)    # c không ở trong nhóm
        self.assertEqual(self.code(self.ca, "GROUP_KICK", group_id=gid, username=self.a), 1)    # owner tự đuổi mình
        self.assertEqual(self.code(self.ca, "GROUP_KICK", group_id=gid, username=self.b), 0)
        self.assertEqual(self.event(self.cb, "EVT_GROUP_KICKED"), {"group_id": gid})
        self.assertEqual(self.code(self.cb, "GROUP_MSG_SEND", group_id=gid, text="x"), 5)
        # mời lại, vào lại, rồi tự rời: owner nhận EVT_GROUP_LEFT
        self.join_b(gid)
        self.assertEqual(self.code(self.cb, "GROUP_LEAVE", group_id=gid), 0)
        self.assertEqual(self.event(self.ca, "EVT_GROUP_LEFT"), {"group_id": gid, "username": self.b})
        self.assertEqual(self.code(self.cb, "GROUP_LEAVE", group_id=gid), 5)

    def test_owner_leaves_transfers_then_group_is_deleted(self):
        gid = self.new_group()
        self.join_b(gid)
        self.assertEqual(self.code(self.ca, "GROUP_LEAVE", group_id=gid), 0)
        self.assertEqual(self.event(self.cb, "EVT_GROUP_LEFT"), {"group_id": gid, "username": self.a})
        self.assertEqual(self.call(self.cb, "GROUP_LIST")["data"]["groups"][0]["owner"], self.b)
        self.assertEqual(self.code(self.cb, "GROUP_LEAVE", group_id=gid), 0)     # hết người: nhóm bị xóa
        self.assertEqual(self.code(self.ca, "GROUP_HISTORY", group_id=gid), 5)

    def test_group_message_offline(self):
        gid = self.new_group()
        self.join_b(gid)
        self.call(self.cb, "LOGOUT")
        one = self.call(self.ca, "GROUP_MSG_SEND", group_id=gid, text="b offline")["data"]
        again = self.login(self.b, register=False)
        msgs = self.event(again, "EVT_OFFLINE_MSGS")["messages"]
        self.assertEqual(len(msgs), 1)
        self.assertEqual((msgs[0]["kind"], msgs[0]["group_id"], msgs[0]["msg_id"], msgs[0]["text"]),
                         ("group", gid, one["msg_id"], "b offline"))
        self.assertEqual(self.code(again, "OFFLINE_ACK", up_to_msg_id=one["msg_id"]), 0)
        again.close()
        last = self.login(self.b, register=False)
        self.assertEqual(self.event(last, "EVT_OFFLINE_MSGS")["messages"], [])

    def test_no_offline_for_member_who_was_kicked(self):
        gid = self.new_group()
        self.join_b(gid)
        self.call(self.cb, "LOGOUT")
        self.call(self.ca, "GROUP_MSG_SEND", group_id=gid, text="b chưa kịp đọc")
        self.code(self.ca, "GROUP_KICK", group_id=gid, username=self.b)
        again = self.login(self.b, register=False)
        self.assertEqual(self.event(again, "EVT_OFFLINE_MSGS")["messages"], [])


class AccountTest(ChatCase):
    def test_change_password_and_profile(self):
        user = uname("acc")
        c = self.login(user)
        self.assertEqual(self.code(c, "CHANGE_PASSWORD", old_password="sai_roi", new_password="654321"), 1002)
        self.assertEqual(self.code(c, "CHANGE_PASSWORD", old_password="123456", new_password="ngan"), 1)
        self.assertEqual(self.code(c, "CHANGE_PASSWORD", old_password="123456", new_password="654321"), 0)
        r = self.call(c, "UPDATE_PROFILE", display_name="Tên mới")
        self.assertEqual(r["data"]["display_name"], "Tên mới")
        self.assertEqual(self.code(c, "UPDATE_PROFILE", display_name=""), 1)
        c.close()

        d = Client(self.server.port)
        self.addCleanup(d.close)
        self.assertEqual(self.call(d, "LOGIN", username=user, password="123456")["error"]["code"], 1002)
        ok = self.call(d, "LOGIN", username=user, password="654321")
        self.assertEqual(ok["data"]["display_name"], "Tên mới")


class FrameLogTest(unittest.TestCase):
    """Log khung của server (NETCHAT_LOG) và công cụ đối chiếu tools/audit/merge.py."""

    MERGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "audit", "merge.py")

    def run_session(self):
        srv = Server(SERVER)
        c = Client(srv.port)
        for i in range(3):
            c.send_msg({"type": "PING", "id": "k-%d" % i})
            self.assertEqual(c.recv_msg()["type"], "PONG")
        c.close()
        time.sleep(0.3)                       # chờ server thấy kết nối đóng
        srv.stop()
        return srv.framelog

    def test_every_frame_is_logged_with_seq_and_type(self):
        log = self.run_session()
        lines = log.splitlines()
        rx = [l for l in lines if " RX seq=" in l]
        tx = [l for l in lines if " TX seq=" in l]
        self.assertEqual([l.split(" seq=")[1].split()[0] for l in rx], ["1", "2", "3"])
        self.assertEqual([l.split(" seq=")[1].split()[0] for l in tx], ["1", "2", "3"])
        self.assertTrue(all(l.endswith("type=PING") for l in rx))
        self.assertTrue(all(l.endswith("type=PONG") for l in tx))
        self.assertTrue(any("CLOSE tx_seq=3 rx_seq=3 unsent_bytes=0" in l for l in lines))

    def merge(self, server_log, client_log):
        with tempfile.TemporaryDirectory() as d:
            sp, cp = os.path.join(d, "s.log"), os.path.join(d, "c.log")
            for path, text in ((sp, server_log), (cp, client_log)):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            return subprocess.run([sys.executable, "-I", self.MERGE, sp, cp],
                                  capture_output=True, text=True)

    @staticmethod
    def mirror(log, drop=None):
        """Dựng log 'phía client' từ log server: TX <-> RX; bỏ khung server gửi có seq == drop."""
        out = []
        for l in log.splitlines():
            if " TX seq=" in l and drop is not None and " seq=%d " % drop in l:
                continue                                  # khung này "không tới" client
            if " TX seq=" in l:
                out.append(l.replace(" TX seq=", " RX seq="))
            elif " RX seq=" in l:
                out.append(l.replace(" RX seq=", " TX seq="))
        return "\n".join(out) + "\n"

    def test_merge_reports_nothing_when_both_sides_agree(self):
        log = self.run_session()
        r = self.merge(log, self.mirror(log))
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_merge_names_the_lost_frame(self):
        log = self.run_session()
        r = self.merge(log, self.mirror(log, drop=2))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"LOST S->C conn=\d+ seq=2 type=PONG")
        self.assertNotIn("seq=1 ", r.stdout)
        self.assertNotIn("seq=3 ", r.stdout)


class TimeoutTest(unittest.TestCase):
    """Dùng bản server timeout ngắn: 2 giây chưa đăng nhập, 4 giây im lặng."""

    @classmethod
    def setUpClass(cls):
        if not SERVER_FAST:
            raise unittest.SkipTest("không có server timeout ngắn")
        cls.srv = Server(SERVER_FAST)

    @classmethod
    def tearDownClass(cls):
        if SERVER_FAST:
            cls.srv.stop()

    def test_unauthenticated_connection_is_kicked(self):
        c = Client(self.srv.port)
        self.addCleanup(c.close)
        t0 = time.monotonic()
        r = c.recv_msg()
        self.assertEqual((r["type"], r["data"]["reason"]), ("EVT_KICKED", "timeout"))
        self.assertTrue(c.expect_closed())
        self.assertLess(time.monotonic() - t0, 4)             # 2s + tối đa 1 tick
        self.assertGreaterEqual(time.monotonic() - t0, 1.9)   # không kick sớm

    def test_pinging_does_not_keep_unauthenticated_alive(self):
        c = Client(self.srv.port)
        self.addCleanup(c.close)
        kicked, t0 = False, time.monotonic()
        while time.monotonic() - t0 < 6:
            msgs, eof = c.drain()       # đọc hết trước khi gửi tiếp (tránh RST)
            kicked |= any(m.get("type") == "EVT_KICKED" for m in msgs)
            if eof:
                break
            try:
                c.send_msg({"type": "PING", "id": "k"})
            except OSError:
                break
            time.sleep(0.3)
        self.assertTrue(kicked)
        self.assertLess(time.monotonic() - t0, 5)   # bị đóng dù vẫn đang PING


if __name__ == "__main__":
    SERVER = sys.argv.pop(1)
    # đối số thứ hai (nếu là đường dẫn file chạy được) là server timeout ngắn
    SERVER_FAST = None
    if len(sys.argv) > 1 and "/" in sys.argv[1]:
        SERVER_FAST = sys.argv.pop(1)
    unittest.main(verbosity=2)
