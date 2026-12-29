#!/usr/bin/env python3
"""Chứng minh các tính năng tầng mạng không thấy được trên giao diện.

Dùng:  python3 tools/demo/raw_demo.py <cảnh> [host] [port]     (mặc định 127.0.0.1 9000)

  hex     in byte thật trên dây: HELLO dạng rõ, PING đã mã hóa, tách header 12 byte
  cat     một khung bị cắt làm 3 mảnh (cắt cả giữa header): server vẫn ghép đúng
  dinh    5 khung dính trong một lần send: server tách đủ 5, đúng thứ tự
  seq     gửi trùng seq rồi nhảy cóc seq: server.log ghi DUP và GAP
  sai     length không hợp lệ: ERR_PROTOCOL rồi bị đóng, server vẫn sống
  spam    40 message một lúc: vượt 20/giây thì nhận ERR_RATE_LIMIT

Server phải đang chạy. Nên mở sẵn `tail -f server/server.log` ở terminal bên cạnh.
"""
import json
import socket
import struct
import sys
import time

HEADER = struct.Struct(">III")          # length, seq, ack (common/frame.h)
KEY = 3                                 # common/cipher.h


def shift(data, k):
    return bytes((b + k) & 0xFF for b in data)


def dump(label, raw):
    """In một khung: header tách từng trường, payload đúng như trên dây."""
    length, seq, ack = HEADER.unpack(raw[:12])
    print("%s  %d byte" % (label, len(raw)))
    print("  header  %s | %s | %s   -> length=%d seq=%d ack=%d"
          % (raw[:4].hex(" "), raw[4:8].hex(" "), raw[8:12].hex(" "), length, seq, ack))
    print("  payload %s" % raw[12:].decode("latin-1"))


class Conn:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), 5)
        self.buf, self.tx, self.rx, self.cipher = b"", 0, 0, False
        self.raw = b""                  # khung vừa nhận, nguyên byte trên dây

    def frame(self, obj, seq=None):
        data = json.dumps(obj, separators=(",", ":")).encode()
        if seq is None:
            self.tx += 1
            seq = self.tx
        return HEADER.pack(len(data), seq, self.rx) + (shift(data, KEY) if self.cipher else data)

    def recv(self):
        """Khung kế tiếp (đã giải mã); None nếu server đóng kết nối."""
        while len(self.buf) < 12 or len(self.buf) < 12 + HEADER.unpack(self.buf[:12])[0]:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        n, self.rx, _ = HEADER.unpack(self.buf[:12])
        self.raw, self.buf = self.buf[:12 + n], self.buf[12 + n:]
        body = self.raw[12:]
        return json.loads(shift(body, -KEY) if self.cipher else body)

    def hello(self, show=False):
        out = self.frame({"type": "HELLO", "id": "k-1", "data": {"proto": 1, "enc": ["caesar"]}})
        self.sock.sendall(out)
        res = self.recv()
        if show:
            dump("C->S HELLO (rõ)", out)
            dump("S->C HELLO_RES (rõ)", self.raw)
        self.cipher = res["data"]["enc"] == "caesar"
        print("conn=%d  enc=%s   (tìm conn=%d trong server.log)\n"
              % (res["data"]["conn_id"], res["data"]["enc"], res["data"]["conn_id"]))
        return self


def ping(i):
    return {"type": "PING", "id": "c-%s" % i}


def scene_hex(c):
    c.hello(show=True)
    out = c.frame(ping(1))
    c.sock.sendall(out)
    dump("C->S PING", out)
    if c.cipher:
        print("  giải mã %s" % shift(out[12:], -KEY).decode())
    else:
        print("  !! server không bật mã hóa (enc=none): payload đang ở dạng rõ")
    res = c.recv()
    dump("S->C PONG", c.raw)
    print("  giải mã %s" % json.dumps(res))


def scene_cat(c):
    c.hello()
    data = c.frame(ping("cat"))
    for part, note in ((data[:5], "5/12 byte header"), (data[5:20], "hết header + 8 byte payload"),
                       (data[20:], "phần còn lại")):
        print("gửi %2d byte  (%s)" % (len(part), note))
        c.sock.sendall(part)
        if part is not data[20:]:
            time.sleep(1)
    print("nhận %s" % c.recv())


def scene_dinh(c):
    c.hello()
    data = b"".join(c.frame(ping(i)) for i in range(1, 6))
    print("gửi 5 khung trong MỘT lần send: %d byte" % len(data))
    c.sock.sendall(data)
    for _ in range(5):
        print("nhận %s" % c.recv())


def scene_seq(c):
    c.hello()                                       # HELLO dùng seq=1
    for seq, note in ((2, "bình thường"), (2, "trùng: server bỏ, ghi DUP"), (6, "nhảy cóc: server ghi GAP, vẫn xử lý")):
        print("gửi seq=%d  (%s)" % (seq, note))
        c.sock.sendall(c.frame(ping("seq%d" % seq), seq=seq))
        c.sock.settimeout(0.5)
        try:
            print("  nhận %s" % c.recv())
        except socket.timeout:
            print("  không có phản hồi")


def scene_sai(c):
    raw = b"GET / HTTP/1.1\r\n\r\n"
    print("gửi %r\n4 byte đầu 'GET ' được hiểu là length=%d > 65536" % (raw, struct.unpack(">I", raw[:4])[0]))
    c.sock.sendall(raw)
    print("nhận %s" % json.dumps(c.recv(), ensure_ascii=False))
    print("server đóng kết nối: %s" % (c.recv() is None))
    d = Conn(*ADDR)
    d.sock.sendall(d.frame(ping("song")))
    print("kết nối khác vẫn được phục vụ: %s" % d.recv())


def scene_spam(c):
    c.hello()
    c.sock.sendall(b"".join(c.frame(ping(i)) for i in range(40)))
    res = [c.recv() for _ in range(40)]
    bad = [r for r in res if r.get("ok") is False]
    print("gửi 40 message một lúc: %d được xử lý, %d bị từ chối" % (40 - len(bad), len(bad)))
    if bad:
        print("ví dụ %s" % json.dumps(bad[0], ensure_ascii=False))


SCENES = {"hex": scene_hex, "cat": scene_cat, "dinh": scene_dinh,
          "seq": scene_seq, "sai": scene_sai, "spam": scene_spam}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in SCENES:
        sys.exit(__doc__)
    ADDR = (sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1", int(sys.argv[3]) if len(sys.argv) > 3 else 9000)
    SCENES[sys.argv[1]](Conn(*ADDR))
