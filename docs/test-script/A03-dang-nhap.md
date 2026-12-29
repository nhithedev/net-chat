# A3. Đăng nhập (2 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `LOGIN`, `EVT_KICKED`. **Mã nguồn:** `auth.c` `handle_login`, `start_session`.
**Điều kiện:** đã xong A2, ba cửa sổ ở màn đăng nhập.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A3.1 | Cửa sổ 2: đăng nhập `khong_co_ai` / `123456` | "Không tìm thấy tài khoản này." | |
| A3.2 | Cửa sổ 2: `binh01` / `saisaisai` | "Mật khẩu chưa chính xác." | |
| A3.3 | Cửa sổ 2: `BINH01` (chữ hoa) / `123456` | Vào màn chat, góc trên hiện `Bình` và `@binh01` | |
| A3.4 | Cửa sổ 1 đăng nhập `an01` | Vào màn chat với tên `An` | |
| A3.5 | Cửa sổ 3 đăng nhập `binh01`, trong khi cửa sổ 2 đang dùng tài khoản này | Cửa sổ 3 vào được. Cửa sổ 2 chuyển sang "Đã đăng nhập ở nơi khác", có nút **Đăng nhập lại** | |
| A3.6 | T4: `t AuthTest.test_second_login_on_same_connection_rejected` | `OK`: kết nối đã đăng nhập mà gửi `LOGIN` nữa thì bị từ chối, mã lỗi 1 | |
| A3.7 | T4: `t NetTest.test_auth_required_before_login` | `OK`: chưa đăng nhập mà gọi `FRIEND_LIST` thì nhận mã lỗi 2 | |

**Bằng chứng** (`slog`): `thất bại: LOGIN user=khong_co_ai mã=1001`, `thất bại: LOGIN user=binh01 mã=1002 (Sai mật khẩu)`, `đăng nhập user=binh01`, `bị đá: user=binh01 đăng nhập ở nơi khác`.

**Sau khi xong:** cửa sổ 2 bấm **Đăng nhập lại**. Giữ nguyên cửa sổ 3 cho ca A4.

---

Trước: [A2](A02-dang-ky.md) · Tiếp theo: [A4](A04-dang-xuat.md)
