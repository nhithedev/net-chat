# N5. Xóa người dùng ra khỏi nhóm chat (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_KICK`, `EVT_GROUP_KICKED`, `EVT_GROUP_LEFT`. **Mã nguồn:** `group.c` `handle_kick`.
**Điều kiện:** đã xong N8; nhóm có An (chủ nhóm), Bình, Chi.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N5.1 | Bình mở thông tin nhóm | Không có nút **Đuổi** nào, vì Bình không phải chủ nhóm | |
| N5.2 | An mở thông tin nhóm | Bình và Chi có nút **Đuổi**; An thì không | |
| N5.3 | An bấm **Đuổi** ở dòng Chi | An: toast "Đã xóa Chi khỏi nhóm.", còn 2 thành viên, có dòng "Chi đã bị xóa khỏi nhóm" | |
| N5.4 | Xem cửa sổ Chi | Hộp thông báo "Bạn đã bị xóa khỏi nhóm"; bấm **Đã hiểu**, nhóm không còn trong danh sách | |
| N5.5 | Xem cửa sổ Bình | Còn 2 thành viên, có dòng "Chi đã rời nhóm" (thành viên khác nhận cùng một event `EVT_GROUP_LEFT` cho cả đuổi và tự rời) | |
| N5.6 | An nhắn vào nhóm | Bình nhận được, Chi không nhận | |
| N5.7 | T4: `t GroupTest.test_kick_and_leave` | `OK`: người không phải chủ nhóm gửi lệnh đuổi thì mã 3; đuổi người không ở trong nhóm mã 7; chủ nhóm tự đuổi mình mã 1; người bị đuổi nhắn vào nhóm mã 5 | |

**Bằng chứng** (`slog`): `đuổi khỏi nhóm group_id=...: an01 đuổi chi01`.

---

Trước: [N8](N08-thanh-vien-lich-su-nhom.md) · Tiếp theo: [N6](N06-roi-nhom.md)
