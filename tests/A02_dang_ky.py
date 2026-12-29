"""A2. Đăng ký tài khoản (2 điểm) - Mai Trần Phương Anh"""
from chung import *


class DangKy(ChatTest):
    def dang_ky(self, user, pw=MAT_KHAU, name="An"):
        return self.code(self.ket_noi(), "REGISTER", username=user, password=pw, display_name=name)

    def test_1(self):
        """A2.1 Đăng ký hợp lệ thì thành công và user có trong database"""
        u = self.ten("an")
        self.assertEqual(self.dang_ky(u, name="Trần An"), OK)
        self.assertEqual(sql(f"SELECT username, display_name FROM users WHERE username='{u}'"), [(u, "Trần An")])

    def test_2(self):
        """A2.2 Tên đăng nhập đã có thì bị từ chối, kể cả khi viết hoa"""
        u = self.ten("trung")
        self.assertEqual(self.dang_ky(u), OK)
        self.assertEqual(self.dang_ky(u), DA_TON_TAI)
        self.assertEqual(self.dang_ky(u.upper()), DA_TON_TAI)

    def test_3(self):
        """A2.3 Tên đăng nhập sai quy tắc (ngắn, dài, dấu cách, có dấu) bị từ chối"""
        for u in ("ab", "a" * 21, "co cach", "hợp_lệ", ""):
            self.assertEqual(self.dang_ky(u), SAI_YEU_CAU, u)

    def test_4(self):
        """A2.4 Mật khẩu phải từ 6 đến 64 ký tự"""
        for pw in ("12345", "x" * 65):
            self.assertEqual(self.dang_ky(self.ten("mk"), pw=pw), SAI_YEU_CAU)
        for pw in ("123456", "x" * 64):
            self.assertEqual(self.dang_ky(self.ten("mk"), pw=pw), OK)

    def test_5(self):
        """A2.5 Tên hiển thị rỗng, quá 30 ký tự hoặc thiếu trường thì bị từ chối"""
        for name in ("", "x" * 31):
            self.assertEqual(self.dang_ky(self.ten("ht"), name=name), SAI_YEU_CAU)
        self.assertEqual(self.code(self.ket_noi(), "REGISTER", username=self.ten("thieu")), SAI_YEU_CAU)

    def test_6(self):
        """A2.6 Mật khẩu lưu dạng băm có salt: hai người cùng mật khẩu vẫn khác nhau"""
        a, b = self.ten("bam"), self.ten("bam")
        self.dang_ky(a), self.dang_ky(b)
        (h1, s1), (h2, s2) = sql(f"SELECT password_hash, salt FROM users WHERE username IN ('{a}','{b}')")
        self.assertRegex(h1, r"^[0-9a-f]{64}$")
        self.dung(h1 != h2, "password_hash của hai người khác nhau", f"{h1[:16]}… và {h2[:16]}…")
        self.dung(s1 != s2, "salt của hai người khác nhau", f"{s1[:16]}… và {s2[:16]}…")


if __name__ == "__main__":
    chay(__doc__)
