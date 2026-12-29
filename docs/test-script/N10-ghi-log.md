# N10. Ghi log hoạt động (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Mã nguồn:** `common/framelog.c` (dùng chung hai phía), `msg.c` `log_failure`, `client/electron/activity-log.cjs`, `tools/audit/merge.py`.
**Điều kiện:** đã chạy A2 đến A11 mà **chưa khởi động lại server**.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N10.1 | T3: `slog 30` | Mỗi việc vừa làm có một dòng: thời gian đến mili giây, `conn=<số>`, nội dung | |
| N10.2 | T3: `grep 'thất bại' server/server.log` | Các thao tác sai ở những ca trên đều có dòng, kèm lệnh, tên đăng nhập, mã lỗi | |
| N10.3 | T3: `grep -vE ' (TX\|RX) seq' client/audit-1.log \| tail -15` | Log phía An, cùng định dạng, cùng số `conn` với server | |
| N10.4 | T3: `grep -c 'Chào Bình' server/server.log client/audit-*.log` và `grep -c 'saisaisai' server/server.log client/audit-*.log` | Mọi file đều là `0`: không ghi nội dung tin nhắn hay mật khẩu | |
| N10.5 | Tắt cửa sổ 1, rồi T3: `python3 tools/audit/merge.py server/server.log client/audit-1.log` | `không có khung nào mất` | |
| N10.6 | T3: chạy hai lệnh bên dưới (xóa một dòng nhận trong **bản sao** log của An) | `LOST S->C conn=... seq=... type=EVT_MSG`: chỉ đúng khung đã xóa | |

```bash
sed '0,/ RX .*type=EVT_MSG$/{/ RX .*type=EVT_MSG$/d}' client/audit-1.log > /tmp/mat.log
python3 tools/audit/merge.py server/server.log /tmp/mat.log
```

**Sau khi xong:** mở lại cửa sổ 1 (`npx electron . --profile=1 &` trong `client`) và đăng nhập `an01`.

---

Trước: [A11](A11-tin-nhan-ngoai-tuyen.md) · Tiếp theo: [N1](N01-xu-ly-truyen-dong.md)
