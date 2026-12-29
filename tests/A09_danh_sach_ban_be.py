"""A9. Lấy danh sách bạn bè và trạng thái (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class DanhSachBanBe(ChatTest):
    def setUp(self):
        self.an, self.binh, self.chi = (self.nguoi_dung(x) for x in ("an", "binh", "chi"))
        self.ket_ban(self.an, self.binh)

    def trang_thai(self):
        return {f["username"]: f["online"] for f in self.call(self.an, "FRIEND_LIST")["data"]["friends"]}

    def test_1(self):
        """A9.1 Danh sách chỉ gồm bạn bè, không có người lạ"""
        self.so("bạn bè online", self.trang_thai(), {self.binh.user: True})
        self.ket_ban(self.an, self.chi)
        self.so("bạn bè online", self.trang_thai(), {self.binh.user: True, self.chi.user: True})

    def test_2(self):
        """A9.2 Bạn thoát: nhận thông báo ngay và trạng thái chuyển sang offline"""
        self.call(self.binh, "LOGOUT")
        self.so("username", self.event(self.an, "EVT_USER_OFFLINE")["username"], self.binh.user)
        self.so("bạn bè online", self.trang_thai(), {self.binh.user: False})

    def test_3(self):
        """A9.3 Bạn vào lại: nhận thông báo và trạng thái chuyển sang online"""
        self.call(self.binh, "LOGOUT")
        self.dang_nhap_lai(self.binh.user)
        self.so("username", self.event(self.an, "EVT_USER_ONLINE")["username"], self.binh.user)
        self.so("bạn bè online", self.trang_thai(), {self.binh.user: True})

    def test_4(self):
        """A9.4 Người lạ thoát thì không nhận thông báo"""
        self.call(self.chi, "LOGOUT")
        self.bi_dong(self.chi)
        self.khong_co_event(self.an, "EVT_USER_OFFLINE")


if __name__ == "__main__":
    chay(__doc__)
