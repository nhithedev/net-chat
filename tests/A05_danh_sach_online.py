"""A5. Xem danh sách người dùng online (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class DanhSachOnline(ChatTest):
    def online(self, c):
        return [u["username"] for u in self.call(c, "ONLINE_LIST")["data"]["users"]]

    def test_1(self):
        """A5.1 Danh sách có đủ những người đang đăng nhập"""
        an, binh, chi = (self.nguoi_dung(x) for x in ("an", "binh", "chi"))
        ds = self.online(an)
        for c in (an, binh, chi):
            self.assertIn(c.user, ds)

    def test_2(self):
        """A5.2 Người đã đăng ký nhưng chưa đăng nhập không có trong danh sách"""
        u = self.ten("vang")
        self.call(self.ket_noi(), "REGISTER", username=u, password=MAT_KHAU, display_name="Vắng")
        self.assertNotIn(u, self.online(self.nguoi_dung("an")))

    def test_3(self):
        """A5.3 Có người thoát rồi vào lại thì danh sách cập nhật theo"""
        an, binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.call(binh, "LOGOUT")
        self.assertNotIn(binh.user, self.online(an))
        self.dang_nhap_lai(binh.user)
        self.assertIn(binh.user, self.online(an))

    def test_4(self):
        """A5.4 Chưa đăng nhập thì không xem được"""
        self.assertEqual(self.code(self.ket_noi(), "ONLINE_LIST"), CHUA_DANG_NHAP)


if __name__ == "__main__":
    chay(__doc__)
