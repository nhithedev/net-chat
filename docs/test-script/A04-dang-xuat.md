# A4. Đăng xuất (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `LOGOUT`. **Mã nguồn:** `auth.c` `handle_logout`.
**Điều kiện:** cửa sổ 3 đang đăng nhập `binh01`.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A4.1 | Cửa sổ 3: bấm avatar góc trên → **Đăng xuất** | Hộp thoại "Đăng xuất?" với hai nút **Ở lại** và **Đăng xuất** | |
| A4.2 | Bấm **Ở lại** | Hộp thoại đóng, vẫn đang đăng nhập | |
| A4.3 | Bấm **Đăng xuất** lần nữa và xác nhận | Về màn đăng nhập | |
| A4.4 | T3: `q "SELECT count(*) FROM sessions s JOIN users u ON u.id=s.user_id WHERE u.username='binh01'"` | `0`: token đã bị xóa | |
| A4.5 | T4: `t AuthTest.test_logout_revokes_token_and_closes` | `OK`: server đóng kết nối, báo offline cho bạn bè, token cũ không `RESUME` được (mã 1003) | |

**Bằng chứng** (`slog`): `đăng xuất user=binh01` → `CLOSE ...` → `ngắt kết nối user=binh01 (đã đăng xuất)`.

**Sau khi xong:** cửa sổ 2 đăng nhập `binh01`, cửa sổ 3 đăng nhập `chi01`. Từ đây An ở cửa sổ 1, Bình ở cửa sổ 2, Chi ở cửa sổ 3.

---

Trước: [A3](A03-dang-nhap.md) · Tiếp theo: [A5](A05-danh-sach-online.md)
