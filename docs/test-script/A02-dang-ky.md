# A2. Đăng ký tài khoản (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `REGISTER`. **Mã nguồn:** `auth.c` `handle_register`, `store.c` `hash_password`.
**Điều kiện:** cả ba cửa sổ ở màn đăng nhập. Ở cửa sổ 1 bấm **Đăng ký** để mở "Tạo tài khoản".

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A2.1 | Cửa sổ 1: tên hiển thị `An`, tên đăng nhập `ab`, mật khẩu `123`, nhập lại `456` → **Đăng ký** | Ba lỗi hiện cùng lúc: "Dùng 3–20 ký tự gồm a-z, 0-9 hoặc dấu gạch dưới.", "Mật khẩu cần từ 6 đến 64 ký tự.", "Mật khẩu nhập lại chưa khớp." | |
| A2.2 | Sửa thành `an01` / `123456` / `123456` → **Đăng ký** | Về màn đăng nhập, có dòng "Đăng ký thành công. Hãy đăng nhập bằng tài khoản vừa tạo." | |
| A2.3 | Cửa sổ 2: đăng ký tên hiển thị `X`, tên đăng nhập `an01` (đã có) | "Tên đăng nhập đã tồn tại." | |
| A2.4 | Cửa sổ 2 đăng ký `Bình` / `binh01`; cửa sổ 3 đăng ký `Chi` / `chi01` | Cả hai thành công | |
| A2.5 | T3: `q "SELECT username, salt, password_hash FROM users WHERE username IN ('an01','binh01')"` | `password_hash` dài 64 ký tự hex, không có `123456`; hai người cùng mật khẩu nhưng `salt` và `password_hash` khác nhau | |
| A2.6 | T4: `t AuthTest.test_register_validation` | `OK`: server cũng tự chặn dữ liệu sai (tên 2 hoặc 21 ký tự, có dấu, mật khẩu 5 hoặc 65 ký tự, tên hiển thị rỗng hoặc 31 ký tự), trả mã lỗi 1 | |

**Bằng chứng** (`slog`): `đăng ký user=an01`, `thất bại: REGISTER user=an01 mã=6 (Tên đăng nhập đã được dùng)`.

---

Trước: [A1](A01-vao-ra-socket.md) · Tiếp theo: [A3](A03-dang-nhap.md)
