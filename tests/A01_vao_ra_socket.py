"""A1. Cài đặt cơ chế vào/ra socket (2 điểm) - Mai Trần Phương Anh"""
import os
import time

from chung import *


class VaoRaSocket(ChatTest):
    def ping(self, c, id_="p"):
        c.send_msg({"type": "PING", "id": id_})
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": id_})

    def test_1(self):
        """A1.1 Client kết nối TCP, gửi PING, nhận đúng PONG"""
        self.ping(self.ket_noi(), "xin-chao")

    def test_2(self):
        """A1.2 Server chỉ có một luồng và dùng epoll"""
        proc = f"/proc/{self.server.proc.pid}"
        SO.input(f"đọc {proc}/task và {proc}/fd của server đang chạy")
        self.so("số luồng", len(os.listdir(proc + "/task")), 1)
        fds = [os.readlink(f"{proc}/fd/{fd}") for fd in os.listdir(proc + "/fd")]
        self.assertIn("anon_inode:[eventpoll]", fds)

    def test_3(self):
        """A1.3 200 client kết nối cùng lúc đều được trả lời đúng"""
        cs = [self.ket_noi() for _ in range(200)]
        for i, c in enumerate(cs):
            c.send_msg({"type": "PING", "id": f"c{i}"})
        for i, c in enumerate(cs):
            self.so("id", c.recv_msg()["id"], f"c{i}")

    def test_4(self):
        """A1.4 Socket không chặn: client gửi dở nửa khung không làm client khác phải chờ"""
        cham, nhanh = self.ket_noi(), self.ket_noi()
        khung = cham.frame({"type": "PING", "id": "cham"})
        cham.send(khung[:7])
        t0 = time.monotonic()
        self.ping(nhanh)
        tre = time.monotonic() - t0
        self.dung(tre < 1, "client kia được trả lời trong dưới 1 giây", f"{tre * 1000:.1f} mili giây")
        cham.send(khung[7:])
        self.so("id", cham.recv_msg()["id"], "cham")

    def test_5(self):
        """A1.5 Client đọc chậm: server giữ phần chưa gửi được rồi gửi nốt (EPOLLOUT)"""
        c = Client(self.server.port, rcvbuf=4096)
        self.addCleanup(c.close)
        for i in range(12):
            c.send_msg({"type": "PING", "id": f"{i}:" + "x" * 60000})
        SO.input("client chưa đọc gì trong 1 giây, sau đó mới đọc")
        time.sleep(1)
        for i in range(12):
            self.so("id", c.recv_msg()["id"], f"{i}:" + "x" * 60000)

    def test_6(self):
        """A1.6 Client ngắt đột ngột giữa khung: server vẫn phục vụ người khác"""
        for _ in range(50):
            c = Client(self.server.port)
            c.send(c.frame({"type": "PING", "id": "x"})[:9])
            c.close()
        SO.input("cả 50 client trên ngắt kết nối ngay")
        self.ping(self.ket_noi())
        song = self.server.proc.poll() is None
        self.dung(song, "server vẫn đang chạy", "server vẫn đang chạy" if song else "server đã chết")


if __name__ == "__main__":
    chay(__doc__)
