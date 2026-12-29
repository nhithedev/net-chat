# N8. Gửi tin nhắn offline (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `EVT_OFFLINE_MSGS`, `OFFLINE_ACK`. **Mã nguồn:** `chat.c` `chat_send_offline`, `handle_offline_ack`.
**Điều kiện:** An và Bình là bạn, đều online, và cùng ở trong một nhóm. Nếu nhóm cũ đã bị xóa ở N6 thì An tạo nhóm mới và mời Bình.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N8.1 | Bình đăng xuất. An gửi cho Bình `offline 1`, `offline 2` | Hai tin gửi được, trạng thái "Chưa giao" | |
| N8.2 | T3: chạy SQL-4 bên dưới | Hai tin có `delivered_at` trống | |
| N8.3 | Bình đăng nhập lại | Thanh "Bạn có **2** tin nhắn mới khi offline." (tự ẩn sau 4 giây); cuộc trò chuyện với An có số `2` | |
| N8.4 | Chạy lại SQL-4 | `delivered_at` đã có thời gian | |
| N8.5 | Bình đăng xuất rồi đăng nhập lần nữa | Không báo lại hai tin cũ. Tab Bạn bè → nhắn tin với An vẫn thấy chúng trong lịch sử | |
| N8.6 | Bình đăng xuất. An gửi hai tin vào nhóm. Bình đăng nhập lại | Bình được báo 2 tin mới; mở nhóm thấy đủ hai tin, người gửi hiện là `An` | |
| N8.7 | T4: `t OfflineTest` | `OK` cả 3 test: chưa xác nhận thì lần sau gửi lại; tin dài được chia nhiều đợt mà không mất; chỉ đánh dấu đã giao đúng đợt đã gửi | |
| N8.8 | T4: `t GroupTest.test_no_offline_for_member_who_was_kicked` | `OK`: người đã bị đuổi không nhận tin offline của nhóm | |

```bash
# SQL-4
q "SELECT m.id, m.text, r.delivered_at FROM message_receipts r JOIN messages m ON m.id=r.message_id JOIN users u ON u.id=r.user_id WHERE u.username='binh01' ORDER BY m.id DESC LIMIT 3"
```

**Bằng chứng** (`slog 30`): `tin nhắn an01 -> binh01 msg_id=... (lưu offline)`, `gửi tin offline user=binh01 số tin=2`, `OFFLINE_ACK user=binh01 up_to=...`.

---

Trước: [N6](N06-roi-nhom.md) · Tiếp theo: [N9](N09-giao-dien.md)
