"""Phần dùng chung cho các file test tự động (không chạy trực tiếp file này).

- Tự build server và lõi mạng nếu mã nguồn đã đổi.
- Tự tạo database riêng `chat_test` trong container netchat-db, không đụng database `chat`.
- Mỗi lớp test tự mở server thật ở một cổng trống, client nói chuyện bằng socket TCP thật.
"""
import contextlib
import os
import subprocess
import sys
import time
import unittest

GOC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # thư mục net-chat
sys.path[:0] = [os.path.join(GOC, "server", "tests"), os.path.join(GOC, "client", "native", "tests")]

import integration as it            # noqa: E402  Server, Client: đóng khung, seq/ack, mã hóa
import resume_test as loi           # noqa: E402  Core: điều khiển lõi mạng C của client
from ghi_so import SO, CoGhi, Ma, gon, ma_cua     # noqa: E402

DB = "chat_test"
SERVER = os.path.join(GOC, "server", "build", "netchat-server")
SERVER_NHANH = SERVER + "-fast"     # bản có thời gian chờ ngắn: 2 s chưa đăng nhập, 4 s im lặng
CORE = os.path.join(GOC, "client", "native", "build", "netchat-core")
MERGE = os.path.join(GOC, "tools", "audit", "merge.py")
MAT_KHAU = "123456"
CHI_TIET = "--gon" not in sys.argv     # --gon: chỉ in tên ca và kết quả, bỏ Input/Mong đợi/Thực tế

# Mã lỗi trong protocol-v2.md
OK = Ma(0)
SAI_YEU_CAU, CHUA_DANG_NHAP, KHONG_CO_QUYEN, CHUA_KET_BAN, KHONG_O_TRONG_NHOM = map(Ma, (1, 2, 3, 4, 5))
DA_TON_TAI, KHONG_TIM_THAY, QUA_DAI, GUI_QUA_NHANH, SAI_GIAO_THUC = map(Ma, (6, 7, 8, 9, 10))
KHONG_CO_USER, SAI_MAT_KHAU, TOKEN_SAI = map(Ma, (1001, 1002, 1003))


# ------------------------------------------------------------------ database
def _psql(db, *args, dau_vao=None):
    r = subprocess.run(["docker", "exec", "-i", "netchat-db", "psql", "-q", "-At", "-U", "chat", "-d", db,
                        "-v", "ON_ERROR_STOP=1", *args], input=dau_vao, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("psql: " + r.stderr.strip())
    return r.stdout


def sql(cau_lenh):
    """Chạy SQL trên chat_test, trả danh sách dòng, mỗi dòng là tuple các cột (kiểu chữ)."""
    SO.input("SQL: " + cau_lenh)
    return [tuple(d.split("|")) for d in _psql(DB, "-c", cau_lenh).splitlines()]


def chuan_bi():
    lenh = [["make", "-s", "-C", os.path.join(GOC, "server"), "build/netchat-server", "build/netchat-server-fast"],
            ["make", "-s", "-C", os.path.join(GOC, "client", "native")]]
    for l in lenh:
        r = subprocess.run(l, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("Build lỗi:\n" + r.stdout + r.stderr)
    try:
        if not _psql("chat", "-c", f"SELECT 1 FROM pg_database WHERE datname='{DB}'").strip():
            _psql("chat", "-c", f"CREATE DATABASE {DB}")
        if not _psql(DB, "-c", "SELECT 1 FROM pg_tables WHERE tablename='users'").strip():
            with open(os.path.join(GOC, "schema.sql"), encoding="utf-8") as f:
                _psql(DB, "-1", dau_vao=f.read())
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        sys.exit(f"Không vào được database. Hãy chạy `docker compose up -d db` trong net-chat trước.\n{e}")
    os.environ["NETCHAT_DB"] = f"host=127.0.0.1 port=5432 dbname={DB} user=chat password=chat"
    it.SERVER, it.SERVER_FAST = SERVER, SERVER_NHANH
    loi.SERVER, loi.CORE = SERVER, CORE


# ------------------------------------------------------------------ client có ghi lại những gì đã gửi
class Client(it.Client):
    user = None

    @property
    def nhan(self):
        return self.user or "client"

    def send_msg(self, obj):
        SO.input(f"{self.nhan} gửi {gon(obj)}")
        with SO.im():
            super().send_msg(obj)

    def recv_msg(self):
        m = super().recv_msg()
        SO.nhan(self.nhan, m)
        return m

    def send(self, data):
        SO.input(f"{self.nhan} gửi {gon(data)}")
        super().send(data)


class Core(loi.Core):
    """Lõi mạng C của client."""

    def ctrl(self, **kw):
        if kw["cmd"] != "set_session":
            SO.input(f"ra lệnh cho lõi client: {kw['cmd']}")
        super().ctrl(**kw)

    def request(self, type_, data=None):
        rid = super().request(type_, data)
        SO.input("lõi client gửi " + gon({"type": type_, "id": rid, **({} if data is None else {"data": data})}))
        return rid

    def wait_response(self, rid, timeout=5):
        r = super().wait_response(rid, timeout)
        SO.nhan("lõi client", r)
        return r


it.Client = Client


# ------------------------------------------------------------------ lớp nền
class ChatTest(CoGhi, it.ChatCase):
    """Một server cho cả lớp. Có sẵn: call (trả phản hồi), code (trả mã lỗi, 0 là ok), event (chờ sự kiện)."""
    _dem = 0

    def ten(self, goc):
        """Tên đăng nhập không trùng giữa các ca và các lần chạy."""
        ChatTest._dem += 1
        return f"{goc}{ChatTest._dem}_{it.RUN_ID}"

    def ket_noi(self):
        """Kết nối TCP mới, chưa đăng nhập."""
        c = Client(self.server.port)
        c.events = []
        self.addCleanup(c.close)
        return c

    def call(self, c, type_, **data):
        SO.input(f"{c.nhan} gửi " + gon({"type": type_, "id": "f-1", "data": data}))
        with SO.im():
            r = super().call(c, type_, **data)
        SO.nhan(c.nhan, r)
        if type_ in ("LOGIN", "RESUME") and r["ok"]:
            c.user = r["data"]["username"]              # từ đây log ghi tên người này
        return r

    def code(self, c, type_, **data):
        return ma_cua(self.call(c, type_, **data))

    def event(self, c, type_):
        SO.input(f"chờ server đẩy {type_} tới {c.nhan}")
        with SO.im():
            d = super().event(c, type_)
        SO.nhan(c.nhan, {"type": type_, "data": d})
        return d

    def nguoi_dung(self, goc):
        """Đăng ký và đăng nhập một người mới. Trả client, tên nằm ở client.user."""
        user = self.ten(goc)
        with SO.im():
            c = self.login(user)
        c.user = user
        SO.nen(f"{user} đã đăng nhập")
        return c

    def dang_nhap_lai(self, user):
        SO.input(f"{user} đăng nhập lại")
        with SO.im():
            c = self.login(user, register=False)
        c.user = user
        return c

    def ket_ban(self, x, y):
        with SO.im():
            self.make_friends(x, x.user, y, y.user)
        SO.nen(f"{x.user} và {y.user} là bạn")

    def tao_nhom(self, chu, *thanh_vien, name="Nhóm LTM"):
        """Tạo nhóm; các thành viên được kết bạn với chủ nhóm, mời và chấp nhận."""
        with SO.im() if thanh_vien else contextlib.nullcontext():
            r = self.call(chu, "GROUP_CREATE", name=name)
            self.thanh_cong(r)
        gid = r["data"]["group_id"]
        for c in thanh_vien:
            with SO.im():
                self.ket_ban(chu, c)
                self.assertEqual(self.code(chu, "GROUP_INVITE", group_id=gid, username=c.user), OK)
                self.assertEqual(self.code(c, "GROUP_ACCEPT", group_id=gid), OK)
        if thanh_vien:
            SO.nen(f"nhóm {gid} có {chu.user} (chủ nhóm), " + ", ".join(c.user for c in thanh_vien))
        return gid

    def khong_co_event(self, c, loai):
        """Một request chạy xong thì mọi sự kiện server xếp trước đó cũng đã tới."""
        with SO.im():
            self.call(c, "FRIEND_LIST")
        co = [m for m in c.events if m["type"] == loai]
        self.dung(not co, f"{c.user} không nhận {loai}", f"nhận được {len(co)} {loai}")


# ------------------------------------------------------------------ in kết quả
class _KetQua(unittest.TestResult):
    def startTest(self, test):
        super().startTest(test)
        SO.moi()
        self.t0 = time.monotonic()

    def _in(self, test, nhan, mau):
        if sys.stdout.isatty():
            nhan = f"\033[{mau}m{nhan}\033[0m"
        print(f"  [{nhan}] {test.shortDescription() or test} ({time.monotonic() - self.t0:.1f}s)")
        if CHI_TIET:
            SO.in_ra()
        sys.stdout.flush()

    def addSuccess(self, test):
        self._in(test, "ĐẠT", 32)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._in(test, "KHÔNG ĐẠT", 31)

    def addError(self, test, err):
        super().addError(test, err)
        self.t0 = getattr(self, "t0", time.monotonic())
        self._in(test, "LỖI", 31)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._in(test, "BỎ QUA: " + reason, 33)


def chay(tieu_de):
    """Chạy mọi ca trong file đang gọi, in từng ca, thoát mã 0 nếu tất cả đạt."""
    print(tieu_de, flush=True)
    chuan_bi()
    kq = _KetQua()
    # Giữ thứ tự các lớp như viết trong file (mặc định unittest xếp theo tên lớp).
    lop = [c for c in vars(sys.modules["__main__"]).values()
           if isinstance(c, type) and issubclass(c, unittest.TestCase) and c.__module__ == "__main__"]
    unittest.TestSuite(map(unittest.defaultTestLoader.loadTestsFromTestCase, lop)).run(kq)
    for _, chi_tiet in kq.failures + kq.errors:
        print("\n" + chi_tiet)
    hong = len(kq.failures) + len(kq.errors)
    dat = max(0, kq.testsRun - hong - len(kq.skipped))
    print(f"Kết quả: {dat}/{kq.testsRun} ca đạt" + (f", {len(kq.skipped)} bỏ qua" if kq.skipped else ""))
    sys.exit(1 if hong or kq.skipped or not kq.testsRun else 0)
