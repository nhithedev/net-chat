# A5. Xem danh sách người dùng online (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `ONLINE_LIST` (giao diện hỏi lại mỗi 5 giây). **Mã nguồn:** `chat.c` `handle_online_list`.
**Điều kiện:** An, Bình, Chi đều đang đăng nhập và chưa ai kết bạn với ai.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A5.1 | An: mở tab **Khám phá** | "Đang online · 2 người": Bình và Chi, nhãn "Chưa kết bạn". Không có chính An | |
| A5.2 | Chi đăng xuất, chờ tối đa 5 giây | Danh sách của An còn 1 người là Bình | |
| A5.3 | Chi đăng nhập lại, chờ tối đa 5 giây | Danh sách lại có 2 người | |
| A5.4 | An: bấm vào Chi | Hộp "Thông tin người dùng" ghi "Đang online", "Chưa kết bạn", có nút **Nhắn tin** và **Gửi kết bạn** | |

**Bằng chứng** (`slog 40`): `xem người đang online user=an01 số người=3`. Dòng này chỉ ghi khi danh sách thay đổi, và đếm cả người gọi.

---

Trước: [A4](A04-dang-xuat.md) · Tiếp theo: [A6](A06-moi-ket-ban.md)
