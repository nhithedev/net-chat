# N3. Tạo nhóm chat (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_CREATE`. **Mã nguồn:** `group.c` `handle_create`.
**Điều kiện:** An online, ở tab **Tin nhắn**.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N3.1 | An bấm **+ Tạo nhóm**, để trống tên | Nút **Tạo nhóm** bị mờ, không bấm được | |
| N3.2 | Gõ quá 40 ký tự | Ô nhập dừng ở 40 ký tự | |
| N3.3 | Nhập `Nhóm LTM` → **Tạo nhóm** | Toast "Đã tạo nhóm Nhóm LTM."; cuộc trò chuyện mở ra với "1 thành viên" và dòng "An đã tạo nhóm" | |
| N3.4 | Bấm nút thông tin nhóm | Thành viên duy nhất là An, nhãn "Owner" | |
| N3.5 | T4: `t GroupTest.test_create_validation` | `OK`: server cũng từ chối tên rỗng và tên 41 ký tự (mã 1), nhận tên 40 ký tự | |

**Bằng chứng** (`slog`): `tạo nhóm group_id=... owner=an01`. Ghi lại `group_id` để dùng cho SQL-3.

```bash
# SQL-3: thành viên và lời mời của nhóm vừa tạo
q "SELECT c.id, c.name, u.username, cm.role, cm.status FROM conversation_members cm JOIN conversations c ON c.id=cm.conversation_id JOIN users u ON u.id=cm.user_id WHERE c.id=(SELECT max(id) FROM conversations WHERE type='group') ORDER BY cm.joined_at"
```

---

Trước: [N2](N02-ngat-khoi-phuc-ket-noi.md) · Tiếp theo: [N4](N04-them-nguoi-vao-nhom.md)
