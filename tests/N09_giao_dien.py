"""N9. Giao diện đồ họa (3 điểm) - Phạm Yến Nhi

Mở cửa sổ Electron thật, tự bấm nút và gõ chữ như người dùng (An). Bình là một client khác nói
chuyện thẳng với server. Các ca nối tiếp nhau trên cùng một cửa sổ nên phải chạy theo thứ tự.
"""
from chung import *
from cua_so import CuaSo, build_giao_dien

O_TIN = '[aria-label="Nội dung tin nhắn"]'


class GiaoDien(ChatTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            build_giao_dien()
            cls.w = CuaSo(cls.server.port)
        except Exception:
            cls.server.stop()
            raise
        cls.an = "gd_an_" + it.RUN_ID
        cls.binh_ten = "gd_binh_" + it.RUN_ID
        cls.binh = None

    @classmethod
    def tearDownClass(cls):
        if cls.binh:
            cls.binh.close()
        cls.w.dong()
        if cls.server.proc.returncode is None:          # N9.9 đã tắt server
            cls.server.stop()

    def thay(self, chu, giay=10):
        co = self.w.thay(chu, giay)
        man_hinh = self.w.js("document.body.innerText")
        dong = next((d.strip() for d in man_hinh.splitlines() if chu in d), None)
        self.dung(co, f"màn hình hiện “{chu}”", f"thấy dòng “{dong or chu}”" if co else "không thấy, màn hình đang có: " + gon(man_hinh))

    def khong_thay(self, chu):
        co = self.w.js(f"document.body.innerText.includes('{chu}')")
        self.dung(not co, f"màn hình không hiện “{chu}”", "có hiện" if co else "không hiện")

    def dang_nhap(self, pw):
        self.w.dien('input[name="username"]', self.an)
        self.w.dien('input[name="password"]', pw)
        self.w.bam("Đăng nhập")

    def test_1(self):
        """N9.1 Mở ứng dụng thấy màn đăng nhập; form đăng ký báo lỗi ngay tại ô nhập sai"""
        self.thay("Chào mừng trở lại")
        self.w.bam("Đăng ký")
        self.thay("Tạo tài khoản")
        for o, v in (("displayName", "An"), ("username", "ab"), ("password", "123"), ("confirmPassword", "456")):
            self.w.dien(f'input[name="{o}"]', v)
        self.w.bam("Đăng ký")
        self.thay("Dùng 3–20 ký tự")
        self.thay("Mật khẩu cần từ 6 đến 64 ký tự.")
        self.thay("Mật khẩu nhập lại chưa khớp.")

    def test_2(self):
        """N9.2 Đăng ký đúng thì quay về màn đăng nhập kèm thông báo thành công"""
        for o, v in (("displayName", "An Trần"), ("username", self.an), ("password", MAT_KHAU), ("confirmPassword", MAT_KHAU)):
            self.w.dien(f'input[name="{o}"]', v)
        self.w.bam("Đăng ký")
        self.thay("Đăng ký thành công")
        self.assertEqual(sql(f"SELECT display_name FROM users WHERE username='{self.an}'"), [("An Trần",)])

    def test_3(self):
        """N9.3 Đăng nhập sai báo lỗi; đăng nhập đúng vào màn chính có đủ ba tab"""
        self.dang_nhap("saimatkhau")
        self.thay("Mật khẩu chưa chính xác.")
        self.dang_nhap(MAT_KHAU)
        self.thay("@" + self.an)
        for tab in ("Tin nhắn", "Bạn bè", "Khám phá"):
            self.thay(tab)

    def test_4(self):
        """N9.4 Lời mời kết bạn hiện lên giao diện, bấm chấp nhận thì thành bạn"""
        c = Client(self.server.port)                 # giữ kết nối tới hết lớp nên không dùng self.login
        c.events = []
        type(self).binh = c
        self.call(c, "REGISTER", username=self.binh_ten, password=MAT_KHAU, display_name="Bình Lê")
        self.call(c, "LOGIN", username=self.binh_ten, password=MAT_KHAU)
        c.user = self.binh_ten
        self.assertEqual(self.code(c, "FRIEND_REQUEST", to=self.an), OK)
        self.w.bam("Bạn bè")
        self.w.cho("/Bạn bè\\s*1/.test(document.querySelector('.sidebar-tabs').innerText)")
        tab = " ".join(self.w.js("document.querySelector('.sidebar-tabs').innerText").split())
        self.dung("Bạn bè 1" in tab, "tab Bạn bè hiện số 1", f"thanh tab: “{tab}”")
        self.w.re_chuot("Lọc danh sách bạn bè", "Lời mời đến")
        SO.input("bấm “Lời mời đến”")
        self.w.js("__menu.click()")
        self.thay("@" + self.binh_ten)
        self.w.bam("Chấp nhận lời mời")
        self.so("username", self.event(c, "EVT_FRIEND_ACCEPTED")["username"], self.an)

    def test_5(self):
        """N9.5 Bình nhắn tới: tin hiện trong danh sách; An mở ra đọc và trả lời được"""
        self.w.bam("Tin nhắn")
        self.assertEqual(self.code(self.binh, "MSG_SEND", to=self.an, text="Chào An, tiếng Việt có dấu 😀"), OK)
        self.thay("Chào An, tiếng Việt có dấu 😀")
        self.w.bam("Bình Lê")
        self.w.dien(O_TIN, "Chào Bình nhé")
        self.w.bam("Gửi tin nhắn")
        self.so("nội dung", self.event(self.binh, "EVT_MSG")["text"], "Chào Bình nhé")
        self.thay("Đã giao")

    def test_6(self):
        """N9.6 Tạo nhóm từ hộp thoại: cuộc trò chuyện nhóm mở ra"""
        self.w.bam("+ Tạo nhóm")
        mo = self.w.cho("[...document.querySelectorAll('button')].some(b => b.innerText.trim() === 'Tạo nhóm' && b.disabled)")
        self.dung(mo, "tên nhóm trống thì nút “Tạo nhóm” bị mờ", "nút bị mờ" if mo else "nút vẫn bấm được")
        self.w.dien('input[name="name"]', "Nhóm LTM")
        self.w.bam("Tạo nhóm")
        self.thay("An Trần đã tạo nhóm")
        self.thay("1 thành viên")

    def test_7(self):
        """N9.7 Tải lại trang vẫn giữ đăng nhập"""
        self.w.js("window.__cu = true")
        SO.input("tải lại trang (như Ctrl+R)")
        self.w.lenh("Page.reload")
        xong = self.w.cho("!window.__cu && document.readyState === 'complete'")
        self.dung(xong, "trang tải lại xong", "đã tải lại xong" if xong else "chưa tải xong sau 10 giây")
        self.thay("@" + self.an)
        self.khong_thay("Chào mừng trở lại")

    def test_8(self):
        """N9.8 Cửa sổ hẹp dưới 760 px không bị tràn ngang"""
        self.w.lenh("Emulation.setDeviceMetricsOverride", width=600, height=700, deviceScaleFactor=1, mobile=False)
        try:
            SO.input("thu cửa sổ còn rộng 600 px")
            self.w.cho("innerWidth === 600")
            rong = self.w.js("[innerWidth, document.documentElement.scrollWidth]")
            self.dung(rong[0] == 600 and rong[1] <= 600, "cửa sổ rộng 600 px, nội dung không rộng hơn 600 px",
                      f"cửa sổ {rong[0]} px, nội dung {rong[1]} px")
        finally:
            self.w.lenh("Emulation.clearDeviceMetricsOverride")

    def test_9(self):
        """N9.9 Server tắt: giao diện báo đang khôi phục kết nối, không bị treo"""
        self.khong_thay("Đang khôi phục phiên")
        SO.input("tắt server")
        self.binh.close()
        self.server.stop()
        self.thay("Đang khôi phục phiên")


if __name__ == "__main__":
    chay(__doc__.splitlines()[0])
