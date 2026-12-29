"""Chạy toàn bộ test tự động rồi in bảng tổng kết theo người phụ trách.

    python3 tests/chay_tat_ca.py          tất cả
    python3 tests/chay_tat_ca.py A        chỉ phần của Phương Anh
    python3 tests/chay_tat_ca.py N        chỉ phần của Yến Nhi

Thêm --gon để chỉ in tên ca và kết quả, không in Input / Mong đợi / Thực tế.
"""
import glob
import os
import subprocess
import sys

THU_MUC = os.path.dirname(os.path.abspath(__file__))
doi_so = [a for a in sys.argv[1:] if a != "--gon"]
chon = doi_so[0].upper() if doi_so else ""
files = [f for f in sorted(glob.glob(os.path.join(THU_MUC, "[AN][0-9][0-9]_*.py")))
         if os.path.basename(f).startswith(chon)]
if not files:
    sys.exit(__doc__)

bang = []
for f in files:
    dat = subprocess.run([sys.executable, f, *(["--gon"] if "--gon" in sys.argv else [])]).returncode == 0
    with open(f, encoding="utf-8") as fp:
        bang.append((dat, fp.readline().strip().strip('"')))
    print(flush=True)

print("=" * 72 + "\nTỔNG KẾT")
for dat, ten in bang:
    print(f"  {'ĐẠT      ' if dat else 'KHÔNG ĐẠT'}  {ten}")
so_dat = sum(d for d, _ in bang)
print(f"{so_dat}/{len(bang)} chức năng đạt")
sys.exit(0 if so_dat == len(bang) else 1)
