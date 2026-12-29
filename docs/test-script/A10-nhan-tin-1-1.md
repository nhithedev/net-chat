# A10. Gửi nhận tin nhắn giữa 2 người dùng (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `CHAT_OPEN`, `MSG_SEND`, `EVT_MSG`, `CHAT_CLOSE`. **Mã nguồn:** `chat.c` `handle_msg_send`, `handle_chat_open`, `handle_chat_close`.
**Điều kiện:** An và Bình là bạn, đều online.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A10.1 | An: tab Bạn bè → nút nhắn tin của Bình → gửi `Chào Bình, đây là tiếng Việt có dấu 😀` | An thấy tin kèm "Đã giao". Bình nhận ngay, tab Tin nhắn có số `1`; dấu và emoji hiện đúng | |
| A10.2 | Bình mở cuộc trò chuyện với An, trả lời `Chào An` | Số `1` biến mất; An nhận được tin | |
| A10.3 | An để ô nhập trống (hoặc chỉ có dấu cách) rồi Enter | Không gửi gì | |
| A10.4 | T3: `python3 -c "print('x'*4001)"`, chép kết quả dán vào ô nhập của An rồi gửi | Tin ghi "Gửi lỗi", toast "Tin nhắn vượt quá 4000 byte.". Bình không nhận gì | |
| A10.5 | An bấm **Đóng cuộc trò chuyện** trong khi Bình đang mở chat với An | Bình thấy dòng "An đã dừng cuộc trò chuyện" | |
| A10.6 | An mở lại chat với Bình | Lịch sử cũ còn đủ, đúng thứ tự | |
| A10.7 | T4: `t FriendChatTest.test_chat_with_stranger FriendChatTest.test_message_limits` | `OK`: nhắn được cho người chưa kết bạn; người nhận không tồn tại thì mã 7; tin rỗng mã 1; tin 4000 byte được, 4001 byte mã 8 | |

**Bằng chứng** (`slog`): `mở chat: an01 - binh01, lịch sử ... tin`, `tin nhắn an01 -> binh01 msg_id=... (đã giao)`, `thất bại: MSG_SEND user=an01 mã=8`, `dừng chat: an01 - binh01`.

---

Trước: [A9](A09-danh-sach-ban-be.md) · Tiếp theo: [A11](A11-tin-nhan-ngoai-tuyen.md)
