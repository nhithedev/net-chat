# N4. Thêm người dùng khác vào nhóm (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_INVITE`, `GROUP_ACCEPT`, `GROUP_DECLINE`, `EVT_GROUP_INVITE`, `EVT_GROUP_JOINED`. **Mã nguồn:** `group.c` `handle_invite`, `handle_accept`, `handle_decline`.
**Điều kiện:** đã có `Nhóm LTM`; An là bạn của Bình và Chi; cả ba online. Người được mời phải chấp nhận mới vào nhóm.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N4.1 | An: thông tin nhóm → **Mời thêm** → chọn Bình và Chi → **Gửi lời mời** | An: toast "Đã gửi lời mời nhóm tới Bình, Chi.". Bình và Chi: toast "An đã mời bạn vào Nhóm LTM.", tab Tin nhắn có mục "Lời mời nhóm" | |
| N4.2 | T3: chạy SQL-3 | An `active`, Bình và Chi `invited` | |
| N4.3 | Bình bấm vào lời mời → **Chấp nhận** | Toast "Đã tham gia nhóm Nhóm LTM.", nhóm có 2 thành viên. An thấy dòng "Bình đã vào nhóm" | |
| N4.4 | Chi bấm vào lời mời → **Từ chối** | Toast "Đã từ chối lời mời nhóm.", lời mời biến mất | |
| N4.5 | An mở lại **Mời thêm** | Chỉ còn Chi trong danh sách (Bình đã ở trong nhóm) | |
| N4.6 | An mời lại Chi, Chi **Chấp nhận** | Nhóm có 3 thành viên ở cả ba cửa sổ | |
| N4.7 | T4: `t GroupTest.test_invite_rules` | `OK`: người ngoài nhóm mời thì mã 5; mời người không phải bạn mã 4; người không tồn tại mã 7; mời trùng mã 6 | |

**Bằng chứng** (`slog`): `mời vào nhóm group_id=...: an01 mời binh01`, `vào nhóm group_id=... user=binh01`, `từ chối lời mời nhóm group_id=... user=chi01`.

```bash
# SQL-3: thành viên và lời mời của nhóm vừa tạo
q "SELECT c.id, c.name, u.username, cm.role, cm.status FROM conversation_members cm JOIN conversations c ON c.id=cm.conversation_id JOIN users u ON u.id=cm.user_id WHERE c.id=(SELECT max(id) FROM conversations WHERE type='group') ORDER BY cm.joined_at"
```

---

Trước: [N3](N03-tao-nhom.md) · Tiếp theo: [N7](N07-nhan-tin-nhom.md)
