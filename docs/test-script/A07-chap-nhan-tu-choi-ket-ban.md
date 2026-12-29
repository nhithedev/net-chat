# A7. Chấp nhận / từ chối lời mời kết bạn (1 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `FRIEND_ACCEPT`, `FRIEND_REJECT`, `EVT_FRIEND_ACCEPTED`, `EVT_FRIEND_REJECTED`. **Mã nguồn:** `chat.c` `handle_friend_respond`.
**Điều kiện:** Bình và Chi đều có lời mời đang chờ từ An.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A7.1 | Bình: tab Bạn bè → lọc **Lời mời đến** → nút **✕** (Từ chối lời mời) | Lời mời biến mất. An nhận toast "Bình đã từ chối lời mời kết bạn." và Bình không còn trong "Lời mời đã gửi" | |
| A7.2 | An mời lại Bình | Gửi được bình thường | |
| A7.3 | Bình bấm nút **✓** (Chấp nhận lời mời) | Bình: toast "An đã trở thành bạn bè.". An: toast "Bình đã chấp nhận lời mời kết bạn.". Mỗi bên thấy bên kia trong "Tất cả bạn bè" | |
| A7.4 | Chi chấp nhận lời mời của An | An có 2 bạn: Bình và Chi | |
| A7.5 | T3: chạy SQL-1 bên dưới | Lần mời đầu tới Bình là `rejected`, lần sau là `accepted` | |
| A7.6 | T4: `t FriendChatTest.test_reject_then_request_again` | `OK`: chấp nhận một lời mời không còn tồn tại thì nhận mã lỗi 7 | |

```bash
# SQL-1
q "SELECT a.username AS nguoi_moi, b.username AS nguoi_nhan, r.status FROM friend_requests r JOIN users a ON a.id=r.requester_id JOIN users b ON b.id=r.addressee_id WHERE a.username='an01' ORDER BY r.id"
```

**Bằng chứng** (`slog`): `kết bạn: binh01 từ chối lời mời của an01`, `kết bạn: binh01 chấp nhận lời mời của an01`.

---

Trước: [A6](A06-moi-ket-ban.md) · Tiếp theo: [A8](A08-huy-ket-ban.md)
