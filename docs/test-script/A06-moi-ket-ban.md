# A6. Gửi lời mời kết bạn (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `USER_SEARCH`, `FRIEND_REQUEST`, `EVT_FRIEND_REQUEST`. **Mã nguồn:** `chat.c` `handle_friend_request`.
**Điều kiện:** An mở tab **Bạn bè** → **+ Thêm bạn**.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A6.1 | An nhập `an01` (chính mình) → **Gửi lời mời** | "Bạn không thể gửi lời mời cho chính mình." | |
| A6.2 | An nhập `khongco_zz` → **Gửi lời mời** | "Không tìm thấy người dùng này." | |
| A6.3 | An nhập `binh01` | Sau khi ngừng gõ khoảng 0,25 giây, danh sách hiện Bình kèm chấm online | |
| A6.4 | Bấm **Gửi lời mời** | An: toast "Đã gửi lời mời kết bạn tới Bình.". Bình: toast "An đã gửi lời mời kết bạn." và tab Bạn bè có số `1` | |
| A6.5 | An mở lại **+ Thêm bạn**, nhập `binh01` | Bình có nhãn "Đã gửi lời mời". Bấm **Gửi lời mời** thì báo "Người này đã là bạn hoặc đã có lời mời đang chờ." | |
| A6.6 | An: nút lọc cạnh ô tìm kiếm → **Lời mời đã gửi** | Thấy Bình với chữ "Đang chờ" | |
| A6.7 | Bình cũng thử mời ngược lại An bằng **+ Thêm bạn** | "Người này đã là bạn hoặc đã có lời mời đang chờ." | |
| A6.8 | Chi đăng xuất. An mời `chi01`. Chi đăng nhập lại, vào tab Bạn bè → lọc **Lời mời đến** | An gửi được dù Chi offline; Chi thấy lời mời của An sau khi đăng nhập | |

**Bằng chứng** (`slog`): `kết bạn: an01 mời binh01`; lỗi A6.2 là `thất bại: FRIEND_REQUEST user=an01 mã=7`, A6.5 là `mã=6`. A6.1 bị chặn ngay ở giao diện nên không có dòng log.

**Sau khi xong:** giữ nguyên hai lời mời đang chờ cho A7.

---

Trước: [A5](A05-danh-sach-online.md) · Tiếp theo: [A7](A07-chap-nhan-tu-choi-ket-ban.md)
