# N8. Xem danh sách thành viên và lịch sử tin trong nhóm chat (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_MEMBERS`, `GROUP_HISTORY`. **Mã nguồn:** `group.c` `handle_members`, `handle_history`; `store.c` `store_group_history`.
**Điều kiện:** đã xong N7; nhóm có đủ An, Bình, Chi, đều online, và có hai tin `Chào cả nhóm`, `Xin chào`.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N8.1 | Bình mở nhóm → nút thông tin nhóm | Hộp "Thông tin nhóm" ghi "3 thành viên", liệt kê An, Bình, Chi; An có nhãn "Owner"; cả ba có chấm online | |
| N8.2 | Chi đăng xuất, Bình chờ vài giây rồi xem lại danh sách | Chi vẫn trong danh sách nhưng chấm online đã tắt. Sau đó Chi đăng nhập lại | |
| N8.3 | Bình đăng xuất, đăng nhập lại, mở nhóm | Lịch sử hiện đủ hai tin, đúng thứ tự, đúng tên người gửi | |
| N8.4 | T3: chạy SQL-5 bên dưới | Các tin trong database khớp với lịch sử trên màn hình | |
| N8.5 | T4: `t GroupTest.test_group_chat_and_history` | `OK`: thành viên xem được lịch sử và danh sách; người ngoài nhóm gọi `GROUP_HISTORY`, `GROUP_MEMBERS` đều nhận mã 5 | |

```bash
# SQL-5: tin trong nhóm vừa tạo (server trả tối đa 50 tin gần nhất)
q "SELECT m.id, u.username, m.text, m.created_at FROM messages m JOIN users u ON u.id=m.sender_id WHERE m.conversation_id=(SELECT max(id) FROM conversations WHERE type='group') ORDER BY m.id"
```

**Bằng chứng** (`slog`): `xem lịch sử nhóm group_id=... user=binh01 số tin=2`.

---

Trước: [N7](N07-nhan-tin-nhom.md) · Tiếp theo: [N5](N05-xoa-nguoi-khoi-nhom.md)
