"""A11. Xử lý tin nhắn ngoại tuyến (1 điểm) - Mai Trần Phương Anh"""
import time

from chung import *


class TinNgoaiTuyen(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")

    def gui(self, text):
        return self.call(self.an, "MSG_SEND", to=self.binh.user, text=text)["data"]

    def binh_vao_lai(self):
        """Trả client mới và danh sách tin offline nhận được lúc đăng nhập."""
        c = self.dang_nhap_lai(self.binh.user)
        return c, self.event(c, "EVT_OFFLINE_MSGS")["messages"]

    def test_1(self):
        """A11.1 Tin gửi lúc offline được lưu, database ghi chưa giao"""
        self.call(self.binh, "LOGOUT")
        r = self.gui("offline 1")
        self.so("delivered (đã giao)", r["delivered"], False)
        self.assertEqual(sql(f"SELECT CASE WHEN delivered_at IS NULL THEN 'chưa giao' ELSE 'đã giao' END FROM message_receipts WHERE message_id={r['msg_id']}"),
                         [("chưa giao",)])

    def test_2(self):
        """A11.2 Đăng nhập lại nhận đủ tin, đúng thứ tự; xác nhận xong thì database ghi đã giao"""
        self.call(self.binh, "LOGOUT")
        ids = [self.gui(f"offline {i}")["msg_id"] for i in (1, 2, 3)]
        c, tin = self.binh_vao_lai()
        self.so("tin nhận được", [(m["from"], m["text"]) for m in tin], [(self.an.user, f"offline {i}") for i in (1, 2, 3)])
        self.assertEqual(self.code(c, "OFFLINE_ACK", up_to_msg_id=ids[-1]), OK)
        self.assertEqual(sql(f"SELECT count(*) FROM message_receipts WHERE message_id IN ({ids[0]},{ids[1]},{ids[2]}) "
                             f"AND delivered_at IS NOT NULL"), [("3",)])

    def test_3(self):
        """A11.3 Chưa xác nhận thì lần sau gửi lại; xác nhận rồi thì không gửi nữa"""
        self.call(self.binh, "LOGOUT")
        mid = self.gui("đừng mất")["msg_id"]
        c, tin = self.binh_vao_lai()
        self.so("số tin nhận được", len(tin), 1)
        c.close()                                       # rớt trước khi xác nhận
        c, tin = self.binh_vao_lai()
        self.so("các msg_id", [m["msg_id"] for m in tin], [mid])
        self.assertEqual(self.code(c, "OFFLINE_ACK", up_to_msg_id=mid), OK)
        c.close()
        self.so("tin offline", self.binh_vao_lai()[1], [])

    def test_4(self):
        """A11.4 Nhiều tin dài: chia thành nhiều đợt, không mất tin nào"""
        self.call(self.binh, "LOGOUT")
        ids = []
        for i in range(18):
            if i == 9:
                time.sleep(1.1)                         # server giới hạn 20 message mỗi giây
            ids.append(self.gui("x" * 4000)["msg_id"])
        c, nhan = self.binh_vao_lai()
        self.dung(0 < len(nhan) < 18, "đợt đầu chỉ có một phần của 18 tin", f"đợt đầu có {len(nhan)} tin")
        while len(nhan) < 18:
            self.assertEqual(self.code(c, "OFFLINE_ACK", up_to_msg_id=nhan[-1]["msg_id"]), OK)
            dot = self.event(c, "EVT_OFFLINE_MSGS")["messages"]
            self.dung(dot, "đợt kế tiếp có tin", f"đợt kế tiếp có {len(dot)} tin")
            nhan += dot
        self.so("các msg_id", [m["msg_id"] for m in nhan], ids)

    def test_5(self):
        """A11.5 Tin nhóm gửi lúc offline cũng nhận được khi vào lại"""
        gid = self.tao_nhom(self.an, self.binh)
        self.call(self.binh, "LOGOUT")
        self.call(self.an, "GROUP_MSG_SEND", group_id=gid, text="họp lúc 8h")
        _, tin = self.binh_vao_lai()
        self.so("tin nhận được", [(m["kind"], m["group_id"], m["text"]) for m in tin], [("group", gid, "họp lúc 8h")])

    def test_6(self):
        """A11.6 Người đã bị đuổi khỏi nhóm không nhận tin offline của nhóm"""
        gid = self.tao_nhom(self.an, self.binh)
        self.call(self.binh, "LOGOUT")
        self.call(self.an, "GROUP_MSG_SEND", group_id=gid, text="bí mật")
        self.call(self.an, "GROUP_KICK", group_id=gid, username=self.binh.user)
        self.so("tin offline", self.binh_vao_lai()[1], [])


if __name__ == "__main__":
    chay(__doc__)
