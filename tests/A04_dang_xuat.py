"""A4. Đăng xuất (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class DangXuat(ChatTest):
    def test_1(self):
        """A4.1 Đăng xuất thành công thì server đóng kết nối"""
        c = self.nguoi_dung("dx")
        self.assertEqual(self.code(c, "LOGOUT"), OK)
        self.bi_dong(c)

    def test_2(self):
        """A4.2 Token bị hủy: không khôi phục phiên được nữa"""
        u, c = self.ten("dx"), self.ket_noi()
        self.call(c, "REGISTER", username=u, password=MAT_KHAU, display_name="An")
        token = self.call(c, "LOGIN", username=u, password=MAT_KHAU)["data"]["token"]
        self.call(c, "LOGOUT")
        self.assertEqual(sql(f"SELECT 1 FROM sessions WHERE token='{token}'"), [])
        self.assertEqual(self.code(self.ket_noi(), "RESUME", token=token), TOKEN_SAI)

    def test_3(self):
        """A4.3 Bạn bè nhận thông báo offline, người đó không còn trong danh sách online"""
        an, binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.ket_ban(an, binh)
        self.call(an, "LOGOUT")
        self.so("username", self.event(binh, "EVT_USER_OFFLINE")["username"], an.user)
        users = self.call(binh, "ONLINE_LIST")["data"]["users"]
        self.assertNotIn(an.user, [u["username"] for u in users])

    def test_4(self):
        """A4.4 Đăng xuất rồi đăng nhập lại bình thường"""
        c = self.nguoi_dung("dx")
        self.call(c, "LOGOUT")
        self.assertEqual(self.code(self.dang_nhap_lai(c.user), "ONLINE_LIST"), OK)

    def test_5(self):
        """A4.5 Chưa đăng nhập mà đăng xuất thì bị từ chối"""
        self.assertEqual(self.code(self.ket_noi(), "LOGOUT"), CHUA_DANG_NHAP)


if __name__ == "__main__":
    chay(__doc__)
