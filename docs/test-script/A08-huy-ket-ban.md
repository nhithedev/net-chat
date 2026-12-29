# A8. Hủy kết bạn (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `FRIEND_REMOVE`, `EVT_FRIEND_REMOVED`. **Mã nguồn:** `chat.c` `handle_friend_remove`.
**Điều kiện:** An và Chi là bạn, cả hai online.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A8.1 | An: tab Bạn bè → nút thông tin của Chi → **Hủy kết bạn** | Hộp xác nhận "Hủy kết bạn?" với **Giữ lại** và **Xác nhận** | |
| A8.2 | Bấm **Giữ lại** | Hai người vẫn là bạn | |
| A8.3 | Bấm **Hủy kết bạn** → **Xác nhận** | An: toast "Đã hủy kết bạn với Chi.". Chi: toast "An đã hủy kết bạn.". Hai bên không còn thấy nhau trong danh sách bạn | |
| A8.4 | T3: chạy SQL-2 bên dưới | Còn cặp an01 – binh01, không còn an01 – chi01 | |
| A8.5 | T4: `t FriendChatTest.test_friend_list_and_remove` | `OK`: hủy lần hai nhận mã lỗi 7; hai người vẫn nhắn tin được cho nhau (theo đặc tả, chat 1-1 không cần là bạn) | |

```bash
# SQL-2
q "SELECT a.username, b.username FROM friendships f JOIN users a ON a.id=f.user_low JOIN users b ON b.id=f.user_high WHERE 'an01' IN (a.username, b.username)"
```

**Bằng chứng** (`slog`): `hủy kết bạn: an01 - chi01`.

**Sau khi xong:** An mời lại Chi và Chi chấp nhận, vì phần nhóm (N4) cần An là bạn của cả hai.

---

Trước: [A7](A07-chap-nhan-tu-choi-ket-ban.md) · Tiếp theo: [A9](A09-danh-sach-ban-be.md)
