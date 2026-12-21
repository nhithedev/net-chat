#!/usr/bin/env python3
"""loadtest.py - đo server net-chat phục vụ tối đa bao nhiêu khách đồng thời.

Mỗi "khách" là một kết nối TCP thật nói đúng giao thức (khung 12 byte header, HELLO + mã hóa Caesar, LOGIN,
PING theo chu kỳ, MSG_SEND giữa từng cặp khách). Script tăng dần số khách theo từng mức (--levels). Ở mỗi mức:

  1. Kết nối + đăng nhập thêm các khách còn thiếu (đo tỉ lệ thất bại và độ trễ LOGIN).
  2. Giữ mức đó --hold giây với lưu lượng: PING mỗi --ping-ms, mỗi khách gửi --msg-rate tin/giây cho bạn cùng cặp.
     Đo độ trễ PING, độ trễ phản hồi MSG_SEND, độ trễ giao tin (từ lúc gửi tới lúc bên kia nhận EVT_MSG),
     số kết nối bị rớt, và CPU/RAM/fd của tiến trình server (đọc /proc, nếu chạy cùng máy với server).
  3. Mức đạt khi mọi chỉ số nằm trong ngưỡng (--max-fail-pct, --max-p95-ms). Gặp mức không đạt thì dừng
     (hoặc chạy tiếp với --keep-going để biết giới hạn cứng).

Kết quả "số khách tối đa" = mức lớn nhất ĐẠT ngưỡng. Hai giới hạn khác nhau, nên đo cả hai:
  - Chỉ giữ kết nối (--msg-rate 0): server chỉ cần epoll + PING, chịu được rất nhiều kết nối (tới giới hạn fd).
  - Có gửi tin: mỗi MSG_SEND ghi PostgreSQL đồng bộ trong thread duy nhất của server, nên thông lượng bị chặn bởi
    độ trễ DB. Dấu hiệu: cột tin/s đứng yên, độ trễ tăng vọt trong khi cpu% của server vẫn thấp (thread đang chờ
    I/O, không thiếu CPU). Khi cpu% thấp mà độ trễ cao, script in thêm gợi ý này.
Lần chạy đầu tạo tài khoản thử (REGISTER chậm); chạy lần hai mới phản ánh đúng chi phí LOGIN thuần.

Dùng:
  python3 tools/loadtest/loadtest.py --port 9000 --out report/
  python3 tools/loadtest/loadtest.py --levels 100,500,1000 --hold 20 --msg-rate 1
  python3 tools/loadtest/loadtest.py --msg-rate 0          # chỉ giữ kết nối + PING, không gửi tin

Chạy trong WSL (cùng nơi với server) để đọc được /proc của server. Tài khoản thử tên <prefix>NNNNNN (mặc định
lt000000...) được tạo lần đầu rồi dùng lại ở các lần sau nên DB không phình thêm user. Tin nhắn thử thì được
lưu lại trong DB như tin thật. Chỉ dùng thư viện chuẩn của Python 3.
"""
import argparse
import asyncio
import csv
import json
import math
import multiprocessing as mp
import os
import platform
import random
import resource
import socket
import struct
import sys
import time
from collections import Counter

HEADER = struct.Struct(">III")          # length, seq, ack (protocol-v2 mục 2)
ENC = bytes((i + 3) & 0xFF for i in range(256))     # Caesar khóa 3 (protocol-v2 mục 8)
DEC = bytes((i - 3) & 0xFF for i in range(256))
ERR_USER_NOT_FOUND = 1001
ERR_ALREADY_EXISTS = 6
LAG_INVALID_MS = 100                    # bộ tạo tải trễ hơn mức này thì kết quả không đáng tin


def username(prefix, idx):
    return "%s%06d" % (prefix, idx)


def pct(values, p):
    """Phân vị p (0-100) theo nearest-rank; rỗng thì None."""
    if not values:
        return None
    xs = sorted(values)
    return xs[min(len(xs) - 1, max(0, math.ceil(p / 100 * len(xs)) - 1))]


def raise_nofile():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = hard if hard != resource.RLIM_INFINITY else 1 << 20
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except (ValueError, OSError):
        pass
    return resource.getrlimit(resource.RLIMIT_NOFILE)[0]


# ================================================================ một kết nối

class Stats:
    """Mẫu đo của một tiến trình worker; reset ở đầu mỗi pha giữ tải."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.ping = []
        self.msg = []
        self.delivery = []
        self.lag = []
        self.errors = Counter()
        self.sent = 0
        self.sent_ok = 0
        self.delivered_true = 0
        self.received = 0
        self.dropped = 0
        self.kicked = 0


class Conn:
    def __init__(self, idx, stats):
        self.idx = idx
        self.stats = stats
        self.reader = self.writer = None
        self.tx_seq = self.rx_seq = 0
        self.cipher = False
        self.pending = {}
        self.next_id = 0
        self.closed = False
        self.ready = False          # đã đăng nhập xong; rớt sau đó mới tính là "bị rớt"
        self.stopping = False
        self.tasks = []

    async def open(self, host, port, timeout):
        self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        sock = self.writer.get_extra_info("socket")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.tasks.append(asyncio.ensure_future(self._read_loop()))

    def send(self, obj):
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
        if self.cipher:
            data = data.translate(ENC)
        self.tx_seq += 1
        self.writer.write(HEADER.pack(len(data), self.tx_seq, self.rx_seq) + data)

    async def request(self, type_, data=None, timeout=30):
        """Gửi một request, chờ response cùng id. Trả (message, rtt_ms)."""
        if self.closed:
            raise ConnectionError("đã đóng")
        self.next_id += 1
        rid = "l-%d" % self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        t0 = time.perf_counter()
        try:
            self.send({"type": type_, "id": rid, "data": data or {}})
            msg, t1 = await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(rid, None)
        return msg, (t1 - t0) * 1000

    async def _read_loop(self):
        try:
            while True:
                n, seq, _ack = HEADER.unpack(await self.reader.readexactly(HEADER.size))
                payload = await self.reader.readexactly(n)
                self.rx_seq = seq
                if self.cipher:
                    payload = payload.translate(DEC)
                self._dispatch(json.loads(payload))
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            pass
        finally:
            self._on_closed()

    def _dispatch(self, msg):
        now = time.perf_counter()
        kind = msg.get("type", "")
        if kind == "HELLO_RES" and msg.get("ok") and msg.get("data", {}).get("enc") == "caesar":
            self.cipher = True      # từ khung kế tiếp mỗi chiều mới mã hóa
        fut = self.pending.get(msg.get("id")) if msg.get("id") is not None else None
        if fut is not None and not kind.startswith("EVT_"):
            if not fut.done():
                fut.set_result((msg, now))
        elif kind == "EVT_MSG":
            text = msg.get("data", {}).get("text", "")
            if text.startswith("lt:"):
                try:
                    self.stats.delivery.append((time.time() - float(text[3:])) * 1000)
                    self.stats.received += 1
                except ValueError:
                    pass
        elif kind == "EVT_OFFLINE_MSGS":
            ids = [m.get("msg_id", 0) for m in msg.get("data", {}).get("messages", [])]
            if ids:                  # như client thật: ACK để server không gửi lại ở lần đăng nhập sau
                self.tasks.append(asyncio.ensure_future(self._ack(max(ids))))
        elif kind == "EVT_KICKED":
            self.stats.kicked += 1
        elif kind == "PING":
            self.send({"type": "PONG", "id": msg.get("id")})

    async def _ack(self, last):
        try:
            await self.request("OFFLINE_ACK", {"up_to_msg_id": last}, 15)
        except (asyncio.TimeoutError, ConnectionError):
            pass

    def _on_closed(self):
        if self.closed:
            return
        self.closed = True
        for fut in self.pending.values():
            if not fut.done():
                fut.set_exception(ConnectionError("server đóng kết nối"))
        if self.ready and not self.stopping:
            self.stats.dropped += 1

    async def ping_loop(self, period):
        await asyncio.sleep(random.uniform(0, period))
        while not self.closed:
            try:
                _, rtt = await self.request("PING", None, 15)
                self.stats.ping.append(rtt)
            except asyncio.TimeoutError:
                self.stats.errors["ping_timeout"] += 1
            except ConnectionError:
                return
            await asyncio.sleep(period)

    async def close(self):
        self.stopping = True
        for task in self.tasks:
            task.cancel()
        if self.writer is not None:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except (OSError, ConnectionError):
                pass


# ================================================================ worker (một tiến trình)

class Worker:
    def __init__(self, wid, procs, cfg):
        self.wid, self.procs, self.cfg = wid, procs, cfg
        self.stats = Stats()
        self.conns = {}
        # Giới hạn số bắt tay chạy cùng lúc để không tràn backlog (128) của server.
        self.gate = asyncio.Semaphore(max(4, cfg["connect_concurrency"] // procs))

    async def _setup(self, idx):
        """Kết nối + HELLO + LOGIN (đăng ký trước nếu chưa có). Trả (kết quả, mẫu, lý do lỗi)."""
        cfg = self.cfg
        name = username(cfg["prefix"], idx)
        conn = Conn(idx, self.stats)
        sample = {}
        try:
            async with self.gate:
                try:
                    await conn.open(cfg["host"], cfg["port"], 15)
                except (OSError, asyncio.TimeoutError) as e:
                    return False, sample, "connect:" + type(e).__name__
                msg, rtt = await conn.request("HELLO", {"proto": 1, "client": "loadtest/1", "enc": ["caesar"], "ping_ms": cfg["ping_ms"]})
                if not msg.get("ok"):
                    await conn.close()
                    return False, sample, "hello:%s" % msg.get("error", {}).get("code")
                sample["hello"] = rtt
                creds = {"username": name, "password": cfg["password"]}
                msg, rtt = await conn.request("LOGIN", creds)
                if not msg.get("ok") and msg.get("error", {}).get("code") == ERR_USER_NOT_FOUND:
                    reg, _ = await conn.request("REGISTER", dict(creds, display_name=name))
                    if reg.get("ok") or reg.get("error", {}).get("code") == ERR_ALREADY_EXISTS:
                        sample["registered"] = 1
                    msg, rtt = await conn.request("LOGIN", creds)
                if not msg.get("ok"):
                    await conn.close()
                    return False, sample, "login:%s" % msg.get("error", {}).get("code")
                sample["login"] = rtt
        except asyncio.TimeoutError:
            await conn.close()
            return False, sample, "timeout"
        except ConnectionError:
            await conn.close()
            return False, sample, "closed"
        conn.ready = True
        conn.tasks.append(asyncio.ensure_future(conn.ping_loop(cfg["ping_ms"] / 1000)))
        self.conns[idx] = conn
        return True, sample, None

    async def grow(self, prev, n):
        mine = [i for i in range(prev, n) if i % self.procs == self.wid]
        t0 = time.perf_counter()
        results = await asyncio.gather(*(self._setup(i) for i in mine))
        out = {"attempted": len(mine), "ok": 0, "fail": Counter(), "login": [], "hello": [], "registered": 0,
               "seconds": time.perf_counter() - t0}
        for ok, sample, reason in results:
            if ok:
                out["ok"] += 1
            else:
                out["fail"][reason] += 1
            out["login"] += [sample["login"]] if "login" in sample else []
            out["hello"] += [sample["hello"]] if "hello" in sample else []
            out["registered"] += sample.get("registered", 0)
        out["alive"] = sum(1 for c in self.conns.values() if not c.closed)
        return out

    async def _sender(self, conn, partner, rate, until):
        loop = asyncio.get_running_loop()
        await asyncio.sleep(random.uniform(0, 1 / rate))
        while loop.time() < until and not conn.closed:
            self.stats.sent += 1
            try:
                msg, rtt = await conn.request("MSG_SEND", {"to": partner, "text": "lt:%.6f" % time.time()}, 20)
            except asyncio.TimeoutError:
                self.stats.errors["msg_timeout"] += 1
            except ConnectionError:
                return
            else:
                if msg.get("ok"):
                    self.stats.sent_ok += 1
                    self.stats.msg.append(rtt)
                    self.stats.delivered_true += bool(msg.get("data", {}).get("delivered"))
                else:
                    self.stats.errors["msg_err_%s" % msg.get("error", {}).get("code")] += 1
            await asyncio.sleep(random.uniform(0.5, 1.5) / rate)

    async def _lag(self, until):
        """Đo độ trễ vòng lặp sự kiện: lớn nghĩa là chính bộ tạo tải đang quá tải."""
        loop = asyncio.get_running_loop()
        while loop.time() < until:
            t0 = loop.time()
            await asyncio.sleep(0.05)
            self.stats.lag.append(max(0.0, (loop.time() - t0 - 0.05) * 1000))

    async def traffic(self, n, hold, rate):
        self.stats.reset()
        loop = asyncio.get_running_loop()
        until = loop.time() + hold
        tasks = [asyncio.ensure_future(self._lag(until))]
        if rate > 0:
            for idx, conn in self.conns.items():
                partner = idx ^ 1           # cặp (0,1), (2,3)...; lẻ cuối không có bạn thì chỉ PING
                if idx < n and partner < n and not conn.closed:
                    tasks.append(asyncio.ensure_future(self._sender(conn, username(self.cfg["prefix"], partner), rate, until)))
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.sleep(1.5)            # cho phản hồi và EVT_MSG còn trên đường kịp về
        s = self.stats
        return {"ping": s.ping, "msg": s.msg, "delivery": s.delivery, "lag": s.lag, "errors": s.errors,
                "sent": s.sent, "sent_ok": s.sent_ok, "delivered_true": s.delivered_true,
                "received": s.received, "dropped": s.dropped, "kicked": s.kicked,
                "alive": sum(1 for c in self.conns.values() if not c.closed)}

    async def stop(self):
        await asyncio.gather(*(c.close() for c in self.conns.values()), return_exceptions=True)


def worker_main(wid, procs, pipe, cfg):
    raise_nofile()
    asyncio.run(_worker_loop(wid, procs, pipe, cfg))


async def _worker_loop(wid, procs, pipe, cfg):
    loop = asyncio.get_running_loop()
    worker = Worker(wid, procs, cfg)
    while True:
        cmd = await loop.run_in_executor(None, pipe.recv)
        if cmd[0] == "grow":
            pipe.send(await worker.grow(cmd[1], cmd[2]))
        elif cmd[0] == "traffic":
            pipe.send(await worker.traffic(cmd[1], cmd[2], cmd[3]))
        else:
            await worker.stop()
            pipe.send("stopped")
            return


# ================================================================ đọc số liệu tiến trình server

def find_server_pid():
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % entry, "rb") as f:
                cmd = f.read().split(b"\0")[0]
        except OSError:
            continue
        if os.path.basename(cmd) == b"netchat-server":
            return int(entry)
    return None


class ProcSampler:
    """CPU, RAM, số fd của một tiến trình qua /proc (chỉ Linux, cùng máy)."""

    def __init__(self, pid):
        self.pid = pid
        self.ticks = os.sysconf("SC_CLK_TCK")
        self.page = os.sysconf("SC_PAGE_SIZE")

    def read(self):
        try:
            with open("/proc/%d/stat" % self.pid) as f:
                rest = f.read().rsplit(")", 1)[1].split()
            with open("/proc/%d/statm" % self.pid) as f:
                rss = int(f.read().split()[1]) * self.page
            fds = len(os.listdir("/proc/%d/fd" % self.pid))
        except (OSError, IndexError):
            return None
        return {"t": time.time(), "cpu_s": (int(rest[11]) + int(rest[12])) / self.ticks, "rss": rss, "fds": fds}

    def limit_nofile(self):
        try:
            with open("/proc/%d/limits" % self.pid) as f:
                for line in f:
                    if line.startswith("Max open files"):
                        return int(line.split()[3])
        except (OSError, ValueError, IndexError):
            pass
        return None


# ================================================================ điều phối

def merge(parts, key):
    out = []
    for p in parts:
        out += p[key]
    return out


def fmt(value, width=7, digits=0):
    return ("%*.*f" % (width, digits, value)) if value is not None else "%*s" % (width, "-")


def run_level(pipes, prev, n, args, sampler):
    for p in pipes:
        p.send(("grow", prev, n))
    grown = [p.recv() for p in pipes]
    attempted = sum(g["attempted"] for g in grown)
    failed = sum(sum(g["fail"].values()) for g in grown)
    reasons = Counter()
    for g in grown:
        reasons.update(g["fail"])
    login = merge(grown, "login")
    alive_after_grow = sum(g["alive"] for g in grown)

    time.sleep(1)
    before = sampler.read() if sampler else None
    for p in pipes:
        p.send(("traffic", n, args.hold, args.msg_rate))
    time.sleep(args.hold)               # lấy mẫu server đúng cửa sổ giữ tải, không lẫn 1,5s chờ phản hồi cuối
    after = sampler.read() if sampler else None
    parts = [p.recv() for p in pipes]

    errors = Counter()
    for part in parts:
        errors.update(part["errors"])
    ping, msg, delivery, lag = merge(parts, "ping"), merge(parts, "msg"), merge(parts, "delivery"), merge(parts, "lag")
    sent, sent_ok = sum(p["sent"] for p in parts), sum(p["sent_ok"] for p in parts)
    dropped, alive = sum(p["dropped"] for p in parts), sum(p["alive"] for p in parts)
    msg_errors = sum(v for k, v in errors.items() if k.startswith("msg_"))

    row = {
        "level": n, "alive": alive, "alive_after_grow": alive_after_grow,
        "attempted": attempted, "setup_fail": failed,
        "setup_fail_pct": 100 * failed / attempted if attempted else 0.0,
        "fail_reasons": dict(reasons),
        "registered": sum(g["registered"] for g in grown),
        "grow_seconds": max(g["seconds"] for g in grown),
        "login_p50": pct(login, 50), "login_p95": pct(login, 95), "login_p99": pct(login, 99),
        "ping_p50": pct(ping, 50), "ping_p95": pct(ping, 95), "ping_p99": pct(ping, 99), "pings": len(ping),
        "msg_p50": pct(msg, 50), "msg_p95": pct(msg, 95), "msg_p99": pct(msg, 99),
        "deliv_p50": pct(delivery, 50), "deliv_p95": pct(delivery, 95), "deliv_p99": pct(delivery, 99),
        "sent": sent, "sent_ok": sent_ok, "msg_per_s": sent_ok / args.hold,
        "received_per_s": sum(p["received"] for p in parts) / args.hold,
        "delivered_true": sum(p["delivered_true"] for p in parts),
        "dropped": dropped, "kicked": sum(p["kicked"] for p in parts),
        "errors": dict(errors), "lag_p95": pct(lag, 95), "lag_max": max(lag) if lag else None,
        "cpu_pct": None, "rss_mb": None, "fds": None,
    }
    if before and after and after["t"] > before["t"]:
        row["cpu_pct"] = 100 * (after["cpu_s"] - before["cpu_s"]) / (after["t"] - before["t"])
        row["rss_mb"] = after["rss"] / 1048576
        row["fds"] = after["fds"]

    # Phán quyết theo ngưỡng.
    why = []
    if row["lag_p95"] is not None and row["lag_p95"] > LAG_INVALID_MS:
        why.append("bộ tạo tải quá tải (lag p95 %.0f ms): tăng --procs hoặc chạy trên máy khác" % row["lag_p95"])
        row["valid"] = False
    else:
        row["valid"] = True
    if row["setup_fail_pct"] > args.max_fail_pct:
        why.append("kết nối/đăng nhập thất bại %.1f%%" % row["setup_fail_pct"])
    if n and 100 * dropped / n > args.max_fail_pct:
        why.append("%d kết nối bị server rớt" % dropped)
    if sent and 100 * msg_errors / sent > args.max_fail_pct:
        why.append("MSG_SEND lỗi/timeout %.1f%% (%s)" % (100 * msg_errors / sent, dict(errors)))
    for label, key in (("PING", "ping_p95"), ("MSG_SEND", "msg_p95"), ("giao tin", "deliv_p95")):
        if row[key] is not None and row[key] > args.max_p95_ms:
            why.append("%s p95 %.0f ms > %d ms" % (label, row[key], args.max_p95_ms))
    if any("p95" in w for w in why) and row["cpu_pct"] is not None and row["cpu_pct"] < 50:
        why.append("CPU server chỉ %.0f%% nhưng độ trễ cao: server đang chờ I/O (PostgreSQL ghi tin, log khung), không thiếu CPU" % row["cpu_pct"])
    row["pass"] = not why and row["valid"]
    row["verdict"] = "ĐẠT" if row["pass"] else "KHÔNG ĐẠT"
    row["why"] = why
    return row


COLUMNS = [("mức", "level", 6, 0), ("sống", "alive", 6, 0), ("lỗi%", "setup_fail_pct", 5, 1),
           ("login95", "login_p95", 8, 0), ("ping95", "ping_p95", 7, 0), ("msg50", "msg_p50", 6, 0),
           ("msg95", "msg_p95", 6, 0), ("msg99", "msg_p99", 6, 0), ("giao95", "deliv_p95", 7, 0),
           ("tin/s", "msg_per_s", 7, 0), ("cpu%", "cpu_pct", 6, 0), ("ramMB", "rss_mb", 6, 0), ("fd", "fds", 6, 0)]


def print_header():
    print("  ".join("%*s" % (w, name) for name, _, w, _ in COLUMNS) + "  kết quả")


def print_row(row):
    cells = ["%*s" % (w, "-" if row[key] is None else "%.*f" % (d, row[key])) for _, key, w, d in COLUMNS]
    print("  ".join(cells) + "  " + row["verdict"])
    for reason in row["why"]:
        print("        ↳ " + reason)
    sys.stdout.flush()


def markdown(rows, args, env, summary):
    head = [("Mức (khách)", "level", 0), ("Còn sống", "alive", 0), ("Lỗi kết nối %", "setup_fail_pct", 1),
            ("LOGIN p95 ms", "login_p95", 0), ("PING p95 ms", "ping_p95", 0), ("MSG_SEND p50 ms", "msg_p50", 0),
            ("MSG_SEND p95 ms", "msg_p95", 0), ("MSG_SEND p99 ms", "msg_p99", 0), ("Giao tin p95 ms", "deliv_p95", 0),
            ("Tin/giây", "msg_per_s", 0), ("CPU server %", "cpu_pct", 0), ("RAM server MB", "rss_mb", 0)]
    lines = ["| " + " | ".join(h for h, _, _ in head) + " | Kết quả |", "|" + "---|" * (len(head) + 1)]
    for r in rows:
        cells = ["-" if r[k] is None else "%.*f" % (d, r[k]) for _, k, d in head]
        lines.append("| " + " | ".join(cells) + " | " + r["verdict"] + " |")
    out = ["## Kết quả đo tải", "", summary, "", *lines, "", "Môi trường: " + env,
           "Ngưỡng đạt: lỗi < %.1f%%, p95 < %d ms. Mỗi mức giữ %ds, %.2f tin/giây/khách, PING mỗi %d ms." %
           (args.max_fail_pct, args.max_p95_ms, args.hold, args.msg_rate, args.ping_ms)]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--levels", default="50,100,250,500,1000,2000,3000,5000", help="các mức số khách, phân tách bằng dấu phẩy")
    ap.add_argument("--hold", type=int, default=15, help="giây giữ mỗi mức với lưu lượng")
    ap.add_argument("--msg-rate", type=float, default=0.5, help="tin/giây mỗi khách (0 = chỉ PING; tối đa 15 vì server giới hạn 20/giây)")
    ap.add_argument("--ping-ms", type=int, default=5000, help="chu kỳ PING (server giới hạn 500-60000)")
    ap.add_argument("--procs", type=int, default=0, help="số tiến trình tạo tải (0 = tự chọn)")
    ap.add_argument("--connect-concurrency", type=int, default=200, help="số bắt tay chạy cùng lúc (backlog server là 128)")
    ap.add_argument("--prefix", default="lt", help="tiền tố username thử (tên = prefix + 6 chữ số)")
    ap.add_argument("--password", default="loadtest1")
    ap.add_argument("--max-fail-pct", type=float, default=1.0, help="ngưỡng tỉ lệ lỗi/rớt (%%)")
    ap.add_argument("--max-p95-ms", type=int, default=1000, help="ngưỡng độ trễ p95 (ms)")
    ap.add_argument("--keep-going", action="store_true", help="chạy tiếp các mức sau khi một mức không đạt")
    ap.add_argument("--server-pid", default="auto", help="pid server để đo CPU/RAM/fd (auto, 0 = bỏ qua)")
    ap.add_argument("--out", default="", help="thư mục ghi results.json, results.csv, summary.md")
    args = ap.parse_args()

    levels = sorted({int(x) for x in args.levels.split(",") if x.strip()})
    if not levels or levels[0] < 2 or not 0 <= args.msg_rate <= 15:
        ap.error("--levels phải có số >= 2 và --msg-rate trong 0..15")
    if len(args.prefix) + 6 > 20 or not args.prefix.replace("_", "a").isalnum() or args.prefix != args.prefix.lower():
        ap.error("--prefix tối đa 14 ký tự a-z 0-9 _")

    procs = args.procs or max(1, min(8, (os.cpu_count() or 2) // 2))
    soft = raise_nofile()
    local = args.host in ("127.0.0.1", "localhost", "::1")
    pid = None
    if local and args.server_pid != "0" and os.path.isdir("/proc"):
        pid = find_server_pid() if args.server_pid == "auto" else int(args.server_pid)
    sampler = ProcSampler(pid) if pid else None
    server_nofile = sampler.limit_nofile() if sampler else None

    env = "Python %s, %s %s, %s lõi CPU, tạo tải bằng %d tiến trình; server %s:%d%s" % (
        platform.python_version(), platform.system(), platform.release(), os.cpu_count(), procs, args.host, args.port,
        (", pid %d" % pid) if pid else " (không đọc được /proc của server)")
    print(env)
    print("Giới hạn fd: bộ tạo tải %d, server %s" % (soft, server_nofile if server_nofile else "?"))
    if server_nofile and levels[-1] + 32 > server_nofile:
        print("CẢNH BÁO: mức lớn nhất (%d) gần/vượt giới hạn fd của server (%d): server sẽ không nhận thêm kết nối ở đó. "
              "Muốn đo vượt mức này, nâng `ulimit -n` rồi chạy lại server." % (levels[-1], server_nofile))
    if levels[-1] * 1.2 > soft * procs:
        print("CẢNH BÁO: giới hạn fd của bộ tạo tải có thể không đủ cho mức %d." % levels[-1])
    print("Mức: %s | giữ %ds/mức | %.2f tin/s/khách | PING %dms | ngưỡng: lỗi<%.1f%%, p95<%dms\n" % (
        levels, args.hold, args.msg_rate, args.ping_ms, args.max_fail_pct, args.max_p95_ms))

    cfg = {"host": args.host, "port": args.port, "prefix": args.prefix, "password": args.password,
           "ping_ms": args.ping_ms, "connect_concurrency": args.connect_concurrency}
    ctx = mp.get_context("spawn" if platform.system() != "Linux" else "fork")
    pipes, workers = [], []
    for w in range(procs):
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=worker_main, args=(w, procs, child, cfg), daemon=True)
        proc.start()
        pipes.append(parent)
        workers.append(proc)

    rows, prev = [], 0
    print_header()
    try:
        for n in levels:
            row = run_level(pipes, prev, n, args, sampler)
            prev = n
            rows.append(row)
            print_row(row)
            if not row["valid"]:
                break
            if not row["pass"] and not args.keep_going:
                break
            if row["setup_fail_pct"] >= 50:
                break
    except KeyboardInterrupt:
        print("\nĐã dừng theo yêu cầu, ghi kết quả các mức đã đo.")
    finally:
        for p in pipes:
            try:
                p.send(("stop",))
            except (OSError, BrokenPipeError):
                pass
        for proc in workers:
            proc.join(timeout=20)
            if proc.is_alive():
                proc.terminate()

    passed = [r for r in rows if r["pass"]]
    best = max(passed, key=lambda r: r["level"]) if passed else None
    peak_alive = max((r["alive"] for r in rows), default=0)
    peak_rate = max((r["msg_per_s"] for r in passed), default=0)
    if best:
        summary = ("**Số khách đồng thời tối đa đạt ngưỡng: %d** (CPU server %s%%, RAM %s MB, %.0f tin/giây gửi thành công). "
                   "Số kết nối sống nhiều nhất quan sát được: %d." % (
                       best["level"], "%.0f" % best["cpu_pct"] if best["cpu_pct"] is not None else "?",
                       "%.0f" % best["rss_mb"] if best["rss_mb"] is not None else "?", peak_rate, peak_alive))
    else:
        summary = "Không mức nào đạt ngưỡng. Số kết nối sống nhiều nhất quan sát được: %d." % peak_alive
    first_fail = next((r for r in rows if not r["pass"]), None)
    if first_fail:
        summary += " Mức %d không đạt: %s." % (first_fail["level"], "; ".join(first_fail["why"]) or "xem bảng")
    print("\n" + summary.replace("**", ""))

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as f:
            json.dump({"env": env, "args": vars(args), "summary": summary, "rows": rows}, f, ensure_ascii=False, indent=2)
        keys = [k for k in rows[0] if k not in ("fail_reasons", "errors", "why")] if rows else []
        with open(os.path.join(args.out, "results.csv"), "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(keys)
            for r in rows:
                w.writerow(r[k] for k in keys)
        with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as f:
            f.write(markdown(rows, args, env, summary))
        print("Đã ghi results.json, results.csv, summary.md vào %s/" % args.out)
    return 0 if best else 1


if __name__ == "__main__":
    sys.exit(main())
