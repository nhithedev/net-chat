"""N8. Xem danh sách thành viên và lịch sử tin trong nhóm chat (1 điểm) - Phạm Yến Nhi"""
import time

from chung import *


class ThanhVienLichSu(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.gid = self.tao_nhom(self.an, self.binh)

    def thanh_vien(self, c):
        return {m["username"]: m["online"] for m in self.call(c, "GROUP_MEMBERS", group_id=self.gid)["data"]["members"]}

    def lich_su(self, c):
        return [(m["from"], m["text"]) for m in self.call(c, "GROUP_HISTORY", group_id=self.gid)["data"]["history"]]

    def test_1(self):
        """N8.1 Danh sách thành viên đủ người, đúng trạng thái online và offline"""
        self.so("online", self.thanh_vien(self.an), {self.an.user: True, self.binh.user: True})
        self.call(self.binh, "LOGOUT")
        self.so("online", self.thanh_vien(self.an), {self.an.user: True, self.binh.user: False})

    def test_2(self):
        """N8.2 Lịch sử đúng thứ tự, đúng người gửi, đăng nhập lại vẫn còn"""
        self.call(self.an, "GROUP_MSG_SEND", group_id=self.gid, text="một")
        self.call(self.binh, "GROUP_MSG_SEND", group_id=self.gid, text="hai")
        mong_doi = [(self.an.user, "một"), (self.binh.user, "hai")]
        self.assertEqual(self.lich_su(self.an), mong_doi)
        self.call(self.binh, "LOGOUT")
        self.assertEqual(self.lich_su(self.dang_nhap_lai(self.binh.user)), mong_doi)

    def test_3(self):
        """N8.3 Lịch sử trả về 50 tin gần nhất"""
        for i in range(52):
            if i and i % 15 == 0:
                time.sleep(1.1)                         # server giới hạn 20 message mỗi giây
            self.assertEqual(self.code(self.an, "GROUP_MSG_SEND", group_id=self.gid, text=f"tin {i}"), OK)
        self.assertEqual([t for _, t in self.lich_su(self.binh)], [f"tin {i}" for i in range(2, 52)])

    def test_4(self):
        """N8.4 Người ngoài nhóm không xem được thành viên và lịch sử"""
        la = self.nguoi_dung("la")
        for lenh in ("GROUP_MEMBERS", "GROUP_HISTORY"):
            self.assertEqual(self.code(la, lenh, group_id=self.gid), KHONG_O_TRONG_NHOM)


if __name__ == "__main__":
    chay(__doc__)
