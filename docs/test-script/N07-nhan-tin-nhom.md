# N7. Gửi nhận thông điệp trong nhóm chat (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_MSG_SEND`, `EVT_GROUP_MSG`, `GROUP_HISTORY`. **Mã nguồn:** `group.c` `handle_msg_send`, `deliver_cb`.
**Điều kiện:** nhóm có đủ An, Bình, Chi, đều online.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N7.1 | An gửi `Chào cả nhóm` | Bình và Chi cùng nhận ngay, tin ghi tên người gửi là An. An chỉ thấy tin của mình một lần | |
| N7.2 | T3: `grep GROUP_MSG server/server.log \| tail -4` | Một dòng `RX ... type=GROUP_MSG_SEND`, một `GROUP_MSG_SEND_RES`, và hai `TX ... type=EVT_GROUP_MSG` ở hai `conn` khác nhau | |
| N7.3 | Bình chuyển sang chat khác; Chi gửi `Xin chào` vào nhóm | Bình thấy số tin chưa đọc ở nhóm; mở ra thì số biến mất | |
| N7.4 | Bình đăng xuất, đăng nhập lại, mở nhóm | Lịch sử hiện đủ hai tin, đúng thứ tự | |
| N7.5 | T4: `t GroupTest.test_group_chat_and_history` | `OK`: người ngoài nhóm gửi tin, xem lịch sử, xem thành viên đều nhận mã 5; tin 4001 byte nhận mã 8 | |

**Bằng chứng** (`slog`): `tin nhóm group_id=... an01 msg_id=...`.

---

Trước: [N4](N04-them-nguoi-vao-nhom.md) · Tiếp theo: [N5](N05-xoa-nguoi-khoi-nhom.md)
