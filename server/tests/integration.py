"""Test tích hợp: chạy server thật, nói chuyện bằng socket TCP thô.

Dùng: python3 -I tests/integration.py <server> [<server-timeout-ngắn>]
Mỗi test tự mở kết nối riêng, tự kiểm tra. Server được chạy trên cổng trống.
"""
import json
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
        self.proc = subprocess.Popen([exe, str(self.port)],
                                     stdout=subprocess.DEVNULL,
                                     stderr=self.logfile)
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
        # Tắt bằng SIGTERM phải thoát sạch (mã 0) và không có báo cáo sanitizer.
        problems = [l for l in self.log.splitlines()
                    if "Sanitizer" in l or "runtime error" in l or "SUMMARY" in l]
        if self.proc.returncode != 0 or problems:
            raise AssertionError(
                f"server thoát mã {self.proc.returncode}; log:\n"
                + "\n".join(problems[:10] or self.log.splitlines()[-10:]))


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

    def test_command_without_handler_is_internal_error(self):
        # GROUP_LIST cần đăng nhập và chưa có handler (nhóm chưa làm)
        c = self.client()
        user = uname("nohandler")
        for i, (t, d) in enumerate([("REGISTER", {"username": user, "password": "123456",
                                                  "display_name": "X"}),
                                    ("LOGIN", {"username": user, "password": "123456"})]):
            c.send_msg({"type": t, "id": f"c-{i}", "data": d})
            self.assertTrue(c.recv_msg()["ok"])
        c.recv_msg()                                  # EVT_OFFLINE_MSGS
        c.send_msg({"type": "GROUP_LIST", "id": "c-4", "data": {}})
        r = c.recv_msg()
        self.assertEqual(r["type"], "GROUP_LIST_RES")
        self.assertEqual(r["error"]["code"], 11)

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
        # (GROUP_LIST chưa có handler nên trả ERR_INTERNAL; chỉ cần khác lỗi 2)
        c.send_msg({"type": "GROUP_LIST", "id": "c-3"})
        self.assertNotEqual(c.recv_msg()["error"]["code"], 2)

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
        b.send_msg({"type": "GROUP_LIST", "id": "c-9"})
        self.assertNotEqual(b.recv_msg()["error"]["code"], 2)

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
        subprocess.run(["docker", "exec", "netchat-db", "psql", "-U", "chat", "-d", "chat",
                        "-c", f"UPDATE sessions SET expires_at = now() - interval '1 second' "
                              f"WHERE token = '{token}'"], check=True, capture_output=True)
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

    def test_change_password(self):
        c = self.client()
        name = uname("cp_user")
        token = self.login(c, name)
        r = self.call(c, "CHANGE_PASSWORD", {"old_password": "sai_roi", "new_password": "abcdef"}, "p-1")
        self.assertEqual(r["error"]["code"], 1002)
        r = self.call(c, "CHANGE_PASSWORD", {"old_password": "123456", "new_password": "abc"}, "p-2")
        self.assertEqual(r["error"]["code"], 1)
        r = self.call(c, "CHANGE_PASSWORD", {"old_password": "123456", "new_password": "abcdef"}, "p-3")
        self.assertEqual((r["type"], r["ok"], r.get("data", {})), ("CHANGE_PASSWORD_RES", True, {}))
        d = self.client()
        r = self.call(d, "LOGIN", {"username": name, "password": "123456"}, "l-1")
        self.assertEqual(r["error"]["code"], 1002)
        r = self.call(d, "LOGIN", {"username": name, "password": "abcdef"}, "l-2")
        self.assertTrue(r["ok"], r)

    def test_update_profile_visible_to_friends(self):
        an, binh = self.client(), self.client()
        an_name, binh_name = uname("up_an"), uname("up_binh")
        self.login(an, an_name)
        self.login(binh, binh_name)
        self.call(an, "FRIEND_REQUEST", {"to": binh_name}, "f-1")
        binh.recv_msg()
        self.call(binh, "FRIEND_ACCEPT", {"from": an_name}, "f-2")
        an.recv_msg()
        r = self.call(an, "UPDATE_PROFILE", {"display_name": ""}, "u-1")
        self.assertEqual(r["error"]["code"], 1)
        r = self.call(an, "UPDATE_PROFILE", {"display_name": "An Mới"}, "u-2")
        self.assertEqual((r["type"], r["ok"], r["data"]), ("UPDATE_PROFILE_RES", True, {"display_name": "An Mới"}))
        r = self.call(binh, "FRIEND_LIST", {}, "f-3")
        self.assertEqual([f["display_name"] for f in r["data"]["friends"]], ["An Mới"])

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


class FriendChatTest(unittest.TestCase):
    """ONLINE_LIST, bạn bè và chat 1-1 giữa hai kết nối thật."""

    @classmethod
    def setUpClass(cls):
        cls.server = Server(SERVER)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        FriendChatTest.seq = getattr(FriendChatTest, "seq", 0) + 1
        self.a = ("fa%d_%s" % (self.seq, RUN_ID))[:20]
        self.b = ("fb%d_%s" % (self.seq, RUN_ID))[:20]
        self.ca, self.cb = self.login(self.a), self.login(self.b)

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

    def befriend(self):
        self.assertEqual(self.code(self.ca, "FRIEND_REQUEST", to=self.b), 0)
        self.assertEqual(self.event(self.cb, "EVT_FRIEND_REQUEST")["from"], self.a)
        self.assertEqual(self.code(self.cb, "FRIEND_ACCEPT", **{"from": self.a}), 0)
        self.assertEqual(self.event(self.ca, "EVT_FRIEND_ACCEPTED")["username"], self.b)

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
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="hi"), 4)

    def test_chat_online_and_history(self):
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="hi"), 4)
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

    def test_message_limits(self):
        self.befriend()
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text=""), 1)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="x" * 4000), 0)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="x" * 4001), 8)
        self.assertEqual(self.code(self.ca, "MSG_SEND", to=self.b, text="ộ" * 2000), 8)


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
