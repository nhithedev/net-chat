# A9. Danh sách bạn bè và trạng thái (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `FRIEND_LIST`, `EVT_USER_ONLINE`, `EVT_USER_OFFLINE`. **Mã nguồn:** `chat.c` `handle_friend_list`, `notify_friend_cb`.
**Điều kiện:** An là bạn của Bình và Chi, cả ba online.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A9.1 | An: tab Bạn bè → **Tất cả bạn bè** | Thấy Bình và Chi, cả hai có chấm online | |
| A9.2 | Bình đăng xuất | Chấm online của Bình ở máy An tắt ngay, không cần tải lại | |
| A9.3 | An bấm nút thông tin của Bình | Hộp thông tin ghi "Ngoại tuyến" và "Bạn bè" | |
| A9.4 | Bình đăng nhập lại | An: toast "Bình đang online." và chấm online sáng lại | |
| A9.5 | An gõ `chi` vào ô "Tìm theo tên..." rồi xóa | Khi gõ chỉ còn Chi; xóa thì hiện lại đủ | |

**Bằng chứng:** `slog 40` có `xem danh sách bạn bè user=an01 bạn=2 (online=2) ...`. Event đẩy xuống xem bằng `grep -E 'EVT_USER_(ON|OFF)LINE' server/server.log | tail -4`.

---

Trước: [A8](A08-huy-ket-ban.md) · Tiếp theo: [A10](A10-nhan-tin-1-1.md)
