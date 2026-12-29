"""A3. Đăng nhập (2 điểm) - Mai Trần Phương Anh"""
from chung import *


class DangNhap(ChatTest):
    def setUp(self):
        self.user = self.ten("dn")
        self.c = self.ket_noi()
        self.assertEqual(self.code(self.c, "REGISTER", username=self.user, password=MAT_KHAU, display_name="Ân"), OK)

    def dang_nhap(self, c, user=None, pw=MAT_KHAU):
        return self.call(c, "LOGIN", username=user or self.user, password=pw)

    def test_1(self):
        """A3.1 Đúng tài khoản: trả tên, tên hiển thị và token, token có trong database"""
        d = self.dang_nhap(self.c)["data"]
        self.assertEqual((d["username"], d["display_name"]), (self.user, "Ân"))
        self.assertRegex(d["token"], r"^[0-9a-f]{64}$")
        self.assertEqual(sql(f"SELECT u.username FROM sessions s JOIN users u ON u.id=s.user_id "
                             f"WHERE s.token='{d['token']}'"), [(self.user,)])

    def test_2(self):
        """A3.2 Sai mật khẩu bị từ chối"""
        self.assertEqual(ma_cua(self.dang_nhap(self.c, pw="saimatkhau")), SAI_MAT_KHAU)

    def test_3(self):
        """A3.3 Tài khoản không tồn tại bị từ chối"""
        self.assertEqual(ma_cua(self.dang_nhap(self.c, user=self.ten("khongco"))), KHONG_CO_USER)

    def test_4(self):
        """A3.4 Chưa đăng nhập thì không dùng được chức năng nào; đăng nhập xong thì dùng được"""
        for lenh in ("ONLINE_LIST", "FRIEND_LIST", "GROUP_LIST"):
            self.assertEqual(self.code(self.c, lenh), CHUA_DANG_NHAP, lenh)
        self.dang_nhap(self.c)
        self.assertEqual(self.code(self.c, "ONLINE_LIST"), OK)

    def test_5(self):
        """A3.5 Đăng nhập ở nơi khác: kết nối cũ bị đẩy ra, kết nối mới dùng bình thường"""
        self.dang_nhap(self.c)
        moi = self.ket_noi()
        self.thanh_cong(self.dang_nhap(moi))
        self.assertEqual(self.event(self.c, "EVT_KICKED"), {"reason": "login_elsewhere"})
        self.bi_dong(self.c)
        self.assertEqual(self.code(moi, "ONLINE_LIST"), OK)

    def test_6(self):
        """A3.6 Đăng nhập lần hai trên cùng kết nối bị từ chối"""
        self.dang_nhap(self.c)
        self.assertEqual(ma_cua(self.dang_nhap(self.c)), SAI_YEU_CAU)


if __name__ == "__main__":
    chay(__doc__)
