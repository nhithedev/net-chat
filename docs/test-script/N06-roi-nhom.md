# N6. Rời nhóm chat (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `GROUP_LEAVE`, `EVT_GROUP_LEFT`. **Mã nguồn:** `group.c` `handle_leave`.
**Điều kiện:** nhóm còn An (chủ nhóm) và Bình.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N6.1 | Bình: thông tin nhóm → **Rời nhóm** | Bình: toast "Đã rời nhóm Nhóm LTM.", nhóm biến mất. An: dòng "Bình đã rời nhóm", còn 1 thành viên | |
| N6.2 | An mời lại Bình, Bình chấp nhận | Nhóm lại có 2 thành viên | |
| N6.3 | An (chủ nhóm) bấm **Rời nhóm**, rồi Bình mở thông tin nhóm | Bình có nhãn "Owner": quyền chủ nhóm tự chuyển cho người vào sớm nhất | |
| N6.4 | Bình bấm **Rời nhóm**, rồi T3: `slog 8` | `chuyển chủ nhóm group_id=... owner=binh01`, sau đó `xóa nhóm group_id=... (không còn thành viên)` | |
| N6.5 | T4: `t GroupTest.test_owner_leaves_transfers_then_group_is_deleted` | `OK` | |

---

Trước: [N5](N05-xoa-nguoi-khoi-nhom.md) · Tiếp theo: [N8](N08-tin-nhan-offline.md)
