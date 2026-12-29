"""N10. Ghi log hoạt động (1 điểm) - Phạm Yến Nhi"""
import os
import re
import shutil
import subprocess
import tempfile

from chung import *


class LogServer(ChatTest):
    """Chạy một phiên thật, tắt server rồi đọc log nó để lại."""

    @classmethod
    def setUpClass(cls):
        cls.server = it.Server(SERVER)
        t = cls("test_1")
        an, binh = t.nguoi_dung("an"), t.nguoi_dung("binh")
        t.ket_ban(an, binh)
        t.call(an, "MSG_SEND", to=binh.user, text="noi-dung-bi-mat")
        t.call(an, "MSG_SEND", to="khong_ton_tai", text="x")
        t.call(t.ket_noi(), "LOGIN", username=an.user, password="saisaisai")
        cls.gid = t.tao_nhom(an)
        t.call(an, "LOGOUT")
        t.doCleanups()
        cls.an, cls.binh = an.user, binh.user
        cls.server.stop()
        cls.log, cls.khung = cls.server.log, cls.server.framelog

    @classmethod
    def tearDownClass(cls):
        pass                                            # server đã tắt ở trên

    def setUp(self):
        SO.nen(f"{self.an} và {self.binh} đăng ký, kết bạn, nhắn tin; {self.an} gửi cho người không tồn tại, "
               f"bị đăng nhập sai mật khẩu, tạo nhóm, đăng xuất; sau đó tắt server và đọc log")

    def co_dong(self, cac_dong, *chu):
        dong = next((d for d in cac_dong if all(c in d for c in chu)), None)
        self.dung(dong, "có dòng log chứa " + " và ".join(map(gon, chu)), dong or "không có dòng nào")

    def test_1(self):
        """N10.1 Mỗi hoạt động của người dùng có một dòng log"""
        for dong in (f"đăng ký user={self.an}", f"kết bạn: {self.an} mời {self.binh}",
                     f"tin nhắn {self.an} -> {self.binh} msg_id=", f"tạo nhóm group_id={self.gid} owner={self.an}",
                     f"đăng xuất user={self.an}"):
            self.assertIn(dong, self.log)

    def test_2(self):
        """N10.2 Mỗi dòng hoạt động có thời gian đến mili giây và số kết nối"""
        dong = next(d for d in self.log.splitlines() if f"đăng xuất user={self.an}" in d)
        self.assertRegex(dong, r"\d{2}:\d{2}:\d{2}\.\d{3}.*conn=\d+")

    def test_3(self):
        """N10.3 Thao tác thất bại được ghi kèm lệnh và mã lỗi"""
        that_bai = [d for d in self.log.splitlines() if "thất bại" in d]
        self.co_dong(that_bai, "MSG_SEND", "mã=7")
        self.co_dong(that_bai, "LOGIN", "mã=1002")

    def test_4(self):
        """N10.4 Log không chứa mật khẩu và nội dung tin nhắn"""
        for bi_mat in ("noi-dung-bi-mat", "saisaisai"):
            self.assertNotIn(bi_mat, self.log + self.khung)

    def test_5(self):
        """N10.5 Mọi khung gửi và nhận đều được ghi kèm seq, ack, độ dài và loại"""
        for mau in (r"RX seq=\d+ ack=\d+ len=\d+ type=MSG_SEND\b", r"TX seq=\d+ ack=\d+ len=\d+ type=EVT_MSG\b"):
            dong = next((d for d in self.khung.splitlines() if re.search(mau, d)), "không có dòng nào")
            self.assertRegex(dong, mau)


class DoiChieuLog(CoGhi):
    def test_6(self):
        """N10.6 Đối chiếu log client và server: đủ thì báo không mất, xóa một dòng thì chỉ đúng khung đó"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        s_log, c_log = os.path.join(d, "server.log"), os.path.join(d, "client.log")
        srv = loi.Server(SERVER, loi.free_port())
        os.environ["NETCHAT_LOG"] = s_log
        try:
            srv.start()
        finally:
            del os.environ["NETCHAT_LOG"]
        self.addCleanup(srv.stop)
        core = Core(CORE)
        self.addCleanup(core.close)
        core.ctrl(cmd="connect", host="127.0.0.1", port=srv.port, log_file=c_log)
        self.assertIn("open", core.wait_status("open")[1])
        tk = {"username": "log_" + it.RUN_ID, "password": MAT_KHAU}
        for lenh, data in (("REGISTER", dict(tk, display_name="T")), ("LOGIN", tk), ("ONLINE_LIST", None), ("LOGOUT", None)):
            r = core.wait_response(core.request(lenh, data))
            self.thanh_cong(r)
        core.wait_status("closed")
        core.close()
        srv.stop()

        def doi_chieu():
            return subprocess.run([sys.executable, MERGE, s_log, c_log], capture_output=True, text=True)
        SO.input("merge.py server.log client.log (hai log còn nguyên)")
        r = doi_chieu()
        self.dung(r.returncode == 0, "không có khung nào mất", (r.stdout + r.stderr).strip())
        with open(c_log, encoding="utf-8") as f:
            dong = f.readlines()
        dong = [x for x in dong if not (" RX " in x and "type=ONLINE_LIST_RES" in x)]
        with open(c_log, "w", encoding="utf-8") as f:
            f.writelines(dong)
        SO.input("xóa dòng nhận ONLINE_LIST_RES trong client.log rồi chạy lại merge.py")
        r = doi_chieu()
        mat = [x for x in r.stdout.splitlines() if x.startswith("LOST")]
        self.dung(len(mat) == 1 and "S->C" in mat[0] and mat[0].endswith("type=ONLINE_LIST_RES"),
                  "báo mất đúng một khung: LOST S->C ... type=ONLINE_LIST_RES", "; ".join(mat) or "không báo gì")


if __name__ == "__main__":
    chay(__doc__)
