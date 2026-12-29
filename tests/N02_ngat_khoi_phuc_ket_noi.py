"""N2. Ngắt và khôi phục kết nối (1 điểm) - Phạm Yến Nhi"""
import time

from chung import *


class KhoiPhucPhien(ChatTest):
    """Phía server: giữ phiên khi rớt mạng, RESUME bằng token."""

    def vao(self, goc):
        u, c = self.ten(goc), self.ket_noi()
        with SO.im():
            self.call(c, "REGISTER", username=u, password=MAT_KHAU, display_name="T")
            c.token = self.call(c, "LOGIN", username=u, password=MAT_KHAU)["data"]["token"]
        c.user = u
        SO.nen(f"{u} đã đăng nhập")
        return c

    def rot_mang(self, c):
        SO.input(f"{c.user} rớt mạng (socket đóng, không đăng xuất)")
        c.close()

    def test_1(self):
        """N2.1 Rớt mạng: người đang chat và bạn bè được báo"""
        an, binh = self.vao("an"), self.vao("binh")
        self.ket_ban(an, binh)
        self.call(binh, "CHAT_OPEN", **{"with": an.user})
        self.rot_mang(an)
        self.so("username", self.event(binh, "EVT_PEER_DISCONNECTED")["username"], an.user)
        self.so("username", self.event(binh, "EVT_USER_OFFLINE")["username"], an.user)

    def test_2(self):
        """N2.2 Kết nối lại bằng token, không cần mật khẩu; bạn bè thấy online lại"""
        an, binh = self.vao("an"), self.vao("binh")
        self.ket_ban(an, binh)
        self.rot_mang(an)
        self.event(binh, "EVT_USER_OFFLINE")
        moi = self.ket_noi()
        r = self.call(moi, "RESUME", token=an.token)
        self.so("username", r["data"]["username"], an.user)
        self.assertEqual(self.code(moi, "ONLINE_LIST"), OK)
        self.so("username", self.event(binh, "EVT_USER_ONLINE")["username"], an.user)

    def test_3(self):
        """N2.3 Tin gửi trong lúc rớt mạng được nhận sau khi khôi phục"""
        an, binh = self.vao("an"), self.vao("binh")
        self.ket_ban(an, binh)
        self.rot_mang(an)
        self.event(binh, "EVT_USER_OFFLINE")
        self.call(binh, "MSG_SEND", to=an.user, text="lúc rớt mạng")
        moi = self.ket_noi()
        self.assertEqual(self.code(moi, "RESUME", token=an.token), OK)
        self.so("tin nhận được", [m["text"] for m in self.event(moi, "EVT_OFFLINE_MSGS")["messages"]], ["lúc rớt mạng"])

    def test_4(self):
        """N2.4 Token sai hoặc quá hạn 60 giây thì không khôi phục được"""
        self.assertEqual(self.code(self.ket_noi(), "RESUME", token="0" * 64), TOKEN_SAI)
        an = self.vao("an")
        self.rot_mang(an)
        time.sleep(0.3)
        con = float(sql(f"SELECT extract(epoch FROM expires_at - now()) FROM sessions WHERE token='{an.token}'")[0][0])
        self.dung(50 < con <= 60, "phiên còn hạn gần 60 giây", f"còn {con:.1f} giây")
        sql(f"UPDATE sessions SET expires_at = now() - interval '1 second' WHERE token='{an.token}'")
        self.assertEqual(self.code(self.ket_noi(), "RESUME", token=an.token), TOKEN_SAI)


class HetGio(CoGhi):
    """Dùng bản server có thời gian chờ ngắn: 2 giây chưa đăng nhập, 4 giây im lặng."""

    def test_5(self):
        """N2.5 Server tự ngắt client im lặng và client không chịu đăng nhập"""
        srv = it.Server(SERVER_NHANH)
        self.addCleanup(srv.stop)
        la = Client(srv.port)
        self.addCleanup(la.close)
        SO.input("client kết nối nhưng không đăng nhập, chờ")
        self.assertEqual(la.recv_msg(), {"type": "EVT_KICKED", "data": {"reason": "timeout"}})
        im = Client(srv.port)
        self.addCleanup(im.close)
        u = "im_" + it.RUN_ID
        im.send_msg({"type": "REGISTER", "id": "1", "data": dict(username=u, password=MAT_KHAU, display_name="T")})
        im.recv_msg()
        im.send_msg({"type": "LOGIN", "id": "2", "data": dict(username=u, password=MAT_KHAU)})
        self.thanh_cong(im.recv_msg())
        t0 = time.monotonic()
        SO.input("client đã đăng nhập nhưng không gửi gì nữa, chờ")
        self.bi_dong(im, timeout=8)
        cho = time.monotonic() - t0
        self.dung(cho > 3, "không bị ngắt sớm hơn thời gian chờ (4 giây)", f"bị ngắt sau {cho:.1f} giây")


class LoiClient(CoGhi):
    """Phía client: chạy lõi mạng C thật (netchat-core), tắt bật server thật."""

    def setUp(self):
        self.srv = loi.Server(SERVER, loi.free_port())
        self.srv.start()
        self.addCleanup(self.srv.stop)
        self.core = Core(CORE)
        self.addCleanup(self.core.close)
        self.core.ctrl(cmd="connect", host="127.0.0.1", port=self.srv.port)
        self.assertIn("open", self.core.wait_status("open")[1])

    def goi(self, lenh, data=None):
        r = self.core.wait_response(self.core.request(lenh, data))
        self.thanh_cong(r)
        return r.get("data")

    def dang_nhap(self, user):
        self.goi("REGISTER", {"username": user, "password": MAT_KHAU, "display_name": "T"})
        self.core.ctrl(cmd="set_session", token=self.goi("LOGIN", {"username": user, "password": MAT_KHAU})["token"])

    def test_6(self):
        """N2.6 Server tắt rồi bật lại: client tự nối lại và vào lại phiên, không cần đăng nhập"""
        user = "loi_" + it.RUN_ID
        self.dang_nhap(user)
        SO.input("tắt server, chờ 1 giây, bật lại")
        self.srv.stop()
        time.sleep(1)
        self.srv.start()
        st, da_thay = self.core.wait_status("restored", 15)
        self.dung(st and "reconnecting" in da_thay, "trạng thái đi qua reconnecting rồi tới restored", " → ".join(da_thay))
        self.assertIn(user, [u["username"] for u in self.goi("ONLINE_LIST")["users"]])

    def test_7(self):
        """N2.7 Người dùng chủ động ngắt thì client không tự nối lại"""
        self.dang_nhap("ngat_" + it.RUN_ID)
        self.core.ctrl(cmd="close")
        st, da_thay = self.core.wait_status("closed", 5)
        self.so("lý do", st["reason"], "client_closed")
        self.assertNotIn("reconnecting", da_thay)
        sau = self.core.read(2)
        self.dung(sau is None, "2 giây sau vẫn không tự nối lại", "không có hoạt động nào" if sau is None else gon(sau))


if __name__ == "__main__":
    chay(__doc__)
