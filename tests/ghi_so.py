"""Ghi lại Input / Mong đợi / Thực tế của từng ca test để in ra màn hình.

Không ca nào phải tự viết phần này: lệnh gửi đi được ghi lúc gửi, còn "thực tế" là đúng giá trị mà
phép kiểm tra (assert...) nhận được lúc chạy. Bước nào sai thì vẫn được ghi trước khi ca đó dừng.
"""
import contextlib
import json
import re
import unittest

def _cat(v):
    """Rút gọn chuỗi quá 200 ký tự và danh sách quá 8 mục, còn lại giữ nguyên."""
    if isinstance(v, str) and len(v) > 200:
        return f"{v[:20]}…({len(v)} ký tự)"
    if isinstance(v, dict):
        return {k: _cat(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        v = [_cat(x) for x in v]
        return v if len(v) <= 8 else v[:2] + [f"… {len(v) - 3} mục nữa …", v[-1]]
    return v


def gon(v):
    """In giá trị thật dưới dạng JSON; dữ liệu nhị phân in kiểu b'...'."""
    if isinstance(v, bytes):
        return repr(v) if len(v) <= 160 else f"{v[:60]!r}… ({len(v)} byte)"
    if isinstance(v, Ma):
        return v.json()
    return json.dumps(_cat(v), ensure_ascii=False)


class Ma(int):
    """Mã kết quả của server: 0 là ok, còn lại là mã lỗi trong protocol-v2.md."""
    goc = None                                          # nguyên gói JSON server trả về, nếu có

    def json(self):
        if self.goc is not None:
            return gon(self.goc)
        return gon({"ok": True} if self == 0 else {"ok": False, "error": {"code": int(self)}})


def ma_cua(phan_hoi):
    """Lấy mã kết quả từ phản hồi của server, giữ kèm nguyên gói JSON để in ra."""
    if not phan_hoi or "ok" not in phan_hoi and "error" not in phan_hoi:
        raise AssertionError(f"phản hồi không đúng dạng: {phan_hoi}")
    m = Ma(0 if phan_hoi.get("ok") else phan_hoi["error"]["code"])
    m.goc = phan_hoi
    return m


class So:
    def __init__(self):
        self.tat = 0                                    # > 0: đang làm việc phụ, không ghi
        self.moi()

    def moi(self):
        self.dang_chuan_bi = False
        self.chuan_bi, self.cac_buoc, self.vao = [], [], []

    @contextlib.contextmanager
    def im(self):
        self.tat += 1
        try:
            yield
        finally:
            self.tat -= 1

    def input(self, chu):
        if not self.tat:
            (self.chuan_bi if self.dang_chuan_bi else self.vao).append([chu])

    def nhan(self, ai, goi):
        """Ghi một gói vừa nhận. Nếu bước kiểm tra dùng nó thì gói được in ở dòng Thực tế."""
        if not self.tat and not self.dang_chuan_bi:
            if not self.vao:
                self.vao.append([])
            self.vao[-1].append((ai, goi))

    def nen(self, chu):
        """Việc dựng tình huống trước khi test, ví dụ "an1 đã đăng nhập"."""
        if not self.tat:
            self.chuan_bi.append([chu])

    def kiem(self, mong, thuc):
        if not self.tat and not self.dang_chuan_bi:
            goi = []
            while self.vao and self.vao[-1] and isinstance(self.vao[-1][-1], tuple):    # gói nhận sau lệnh cuối
                goi.insert(0, self.vao[-1].pop())
            self.vao = [m for m in self.vao if m]
            for _, g in goi:
                if gon(g) != thuc:                      # chỉ so một phần của gói: in thêm nguyên gói
                    thuc += f"\n<- nguyên gói nhận được: {gon(g)}"
            self.cac_buoc.append((self.vao, mong, thuc))
            self.vao = []

    @staticmethod
    def _rut(ds, khoa, chu):
        """Gộp các mục liền nhau cùng loại khi có quá 6 mục: giữ 2 mục đầu và mục cuối."""
        ra, i = [], 0
        while i < len(ds):
            j = i
            while j < len(ds) and khoa(ds[j]) == khoa(ds[i]):
                j += 1
            nhom = ds[i:j]
            ra += nhom if len(nhom) <= 6 else nhom[:2] + [chu(len(nhom) - 3)] + nhom[-1:]
            i = j
        return ra

    def in_ra(self, le="      "):
        """In các bước đã ghi của ca vừa chạy."""
        def loai(muc):
            """Hai mục cùng loại nếu bắt đầu giống nhau (bỏ qua số và nội dung byte)."""
            chu = muc if isinstance(muc, str) else muc[0] if isinstance(muc[0], str) else ""
            chu = re.sub(r" gửi b['\"].*", " gửi byte", chu)
            return re.sub(r"\d+", "", chu)[:45]

        def in_input(vao, dau):
            dong = []
            for muc in self._rut(vao, loai, lambda n: [f"… {n} lần tương tự …"]):
                dong += [x if isinstance(x, str) else f"   {x[0]} nhận {gon(x[1])}" for x in muc]
            for k, v in enumerate(dong):
                print(f"{le}{dau if k == 0 else '    '}{'Input   : ' if k == 0 else '          '}{v}")
        if self.chuan_bi:
            print(f"{le}    Chuẩn bị: " + "; ".join(m[0] for m in self._rut(self.chuan_bi, loai, lambda n: [f"… {n} việc tương tự"])))
        buoc = self._rut(self.cac_buoc, lambda b: (len(b[0]), [loai(x) for x in b[0][:1]], loai(b[1])), lambda n: n)
        so = 0
        for b in buoc:
            if isinstance(b, int):
                print(f"{le}    … {b} bước tương tự, đều đúng …")
                so += b
                continue
            so += 1
            vao, mong, thuc = b
            dau = f"{so}.".ljust(4)
            in_input(vao, dau)
            print(f"{le}{'    ' if vao else dau}Mong đợi: {mong}")
            print(f"{le}    Thực tế : " + thuc.replace("\n", f"\n{le}              "))
        in_input(self.vao, "    ")                       # đã gửi nhưng ca dừng trước khi kiểm tra
        print()


SO = So()


class CoGhi(unittest.TestCase):
    """TestCase có ghi lại mọi phép kiểm tra."""

    def _callSetUp(self):
        SO.dang_chuan_bi = True
        super()._callSetUp()
        SO.dang_chuan_bi = False

    def dung(self, dieu_kien, mong, thuc):
        """Kiểm tra một điều kiện, tự mô tả mong đợi và thực tế."""
        SO.kiem(mong, thuc if isinstance(thuc, str) else gon(thuc))
        if not dieu_kien:
            self.fail(f"mong đợi: {mong}; thực tế: {thuc}")

    def so(self, nhan, thuc, mong):
        """So sánh bằng, có ghi rõ đang so cái gì."""
        self.dung(thuc == mong, f"{nhan} = {gon(mong)}", f"{nhan} = {gon(thuc)}")

    def thanh_cong(self, phan_hoi):
        self.assertEqual(ma_cua(phan_hoi), Ma(0))

    def bi_dong(self, client, timeout=5):
        dong = client.expect_closed(timeout)
        self.dung(dong, "recv() = b'' (server đóng kết nối)", "recv() = b''" if dong else f"sau {timeout} giây kết nối vẫn mở")

    def assertEqual(self, thuc, mong, msg=None):
        SO.kiem(gon(mong), gon(thuc))
        super().assertEqual(thuc, mong, msg)

    def assertIn(self, x, chua, msg=None):
        if isinstance(chua, str):                       # tìm trong log: in đúng dòng tìm thấy
            thuc = next((d.strip() for d in chua.splitlines() if x in d), "không có dòng nào")
        else:
            chua = list(chua)
            thuc = gon(chua) if len(chua) <= 8 or x not in chua else f"tìm thấy {gon(x)} trong danh sách {len(chua)} mục"
        SO.kiem(f"có {gon(x)}", thuc)
        super().assertIn(x, chua, msg)

    def assertNotIn(self, x, chua, msg=None):
        if isinstance(chua, (str, bytes)):
            thuc = gon(chua) if isinstance(chua, bytes) else next(
                (d.strip() for d in chua.splitlines() if x in d), f"tìm trong {len(chua.splitlines())} dòng: 0 dòng khớp")
        else:
            thuc = gon(chua)
        SO.kiem(f"không có {gon(x)}", thuc)
        super().assertNotIn(x, chua, msg)

    def assertRegex(self, chu, mau, msg=None):
        SO.kiem(f"khớp mẫu {mau}", chu.strip())
        super().assertRegex(chu, mau, msg)

    def assertNotEqual(self, a, b, msg=None):
        SO.kiem("hai giá trị khác nhau", f"{gon(a)} và {gon(b)}")
        super().assertNotEqual(a, b, msg)
