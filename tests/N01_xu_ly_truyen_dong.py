"""N1. Xử lý truyền dòng (1 điểm) - Phạm Yến Nhi

TCP là luồng byte không có ranh giới, nên mỗi message được đóng khung:
[length 4 byte][seq 4 byte][ack 4 byte][payload JSON].
"""
import time

from chung import *


class TruyenDong(ChatTest):
    def ping(self, c, id_):
        return c.frame({"type": "PING", "id": id_})

    def test_1(self):
        """N1.1 Khung bị cắt: gửi từng byte một, server vẫn ghép đúng"""
        c = self.ket_noi()
        for b in self.ping(c, "tung-byte"):
            c.send(bytes([b]))
            time.sleep(0.002)
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": "tung-byte"})

    def test_2(self):
        """N1.2 Khung bị dính: 10 khung trong một lần gửi, trả lời đủ và đúng thứ tự"""
        c = self.ket_noi()
        c.send(b"".join(self.ping(c, f"c{i}") for i in range(10)))
        self.assertEqual([c.recv_msg()["id"] for _ in range(10)], [f"c{i}" for i in range(10)])

    def test_3(self):
        """N1.3 Vừa dính vừa cắt: một khung rưỡi rồi nửa còn lại"""
        c = self.ket_noi()
        a, b = self.ping(c, "a"), self.ping(c, "b")
        c.send(a + b[:15])
        self.so("id", c.recv_msg()["id"], "a")
        c.send(b[15:])
        self.so("id", c.recv_msg()["id"], "b")

    def test_4(self):
        """N1.4 Payload lớn nhất 65536 byte được nhận nguyên vẹn"""
        c = self.ket_noi()
        vo = len(it.to_bytes({"type": "PING", "id": ""}))
        id_ = "x" * (65536 - vo)
        c.send(self.ping(c, id_))
        self.so("id", c.recv_msg()["id"], id_)

    def test_5(self):
        """N1.5 Độ dài sai (0 hoặc 65537) hoặc dữ liệu rác: báo lỗi giao thức và đóng kết nối"""
        for du_lieu in (it.HEADER.pack(0, 1, 0), it.HEADER.pack(65537, 1, 0), b"GET / HTTP/1.1\r\n\r\n"):
            c = self.ket_noi()
            c.send(du_lieu)
            self.assertEqual(ma_cua(c.recv_msg()), SAI_GIAO_THUC)
            self.bi_dong(c)

    def test_6(self):
        """N1.6 Server điền seq tăng dần và ack đúng; khung trùng seq bị bỏ qua"""
        c = self.ket_noi()
        c.send(self.ping(c, "1"))
        c.recv_msg()
        self.so("(seq, ack) của khung server trả", c.last_hdr, (1, 1))
        c.send(c.frame({"type": "PING", "id": "trung"}, seq=1))
        c.send(self.ping(c, "2"))
        self.so("id", c.recv_msg()["id"], "2")
        self.so("(seq, ack) của khung server trả", c.last_hdr, (2, 2))

    def test_7(self):
        """N1.7 Sau HELLO, payload trên đường truyền được mã hóa và hai bên vẫn hiểu nhau"""
        c = self.ket_noi()
        self.so("mã hóa", c.hello()["data"]["enc"], "caesar")
        khung = self.ping(c, "bi-mat")
        self.assertNotIn(b"PING", khung)
        c.send(khung)
        self.assertEqual(c.recv_msg(), {"type": "PONG", "id": "bi-mat"})


if __name__ == "__main__":
    chay(__doc__.splitlines()[0])
