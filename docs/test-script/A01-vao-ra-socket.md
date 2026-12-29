# A1. Cơ chế vào/ra socket (2 điểm)

**Phụ trách:** Mai Trần Phương Anh. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Mục tiêu:** một luồng server dùng `epoll` với socket không chặn phục vụ được nhiều kết nối; client chậm hoặc hỏng không làm ảnh hưởng client khác.
**Mã nguồn:** `server/src/net.c` (`net_server_create`, `net_server_run`, `accept_all`, `handle_read`, `flush_conn`).
**Điều kiện:** server chạy ở T1, ba cửa sổ đã mở.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| A1.1 | T3: `ss -ltnp \| grep 9000` | Có một dòng `LISTEN` ở cổng 9000, tiến trình `netchat-server` | |
| A1.2 | T3: `ps -o nlwp,cmd -C netchat-server` | Cột `NLWP` là `1`: server chỉ có một luồng | |
| A1.3 | T3: `grep -nE "epoll_\|SOCK_NONBLOCK\|EAGAIN" server/src/net.c` | Thấy `epoll_create1`, `epoll_ctl`, `epoll_wait`, cờ không chặn và chỗ xử lý `EAGAIN` | |
| A1.4 | T4: `t NetTest.test_many_concurrent_connections` | `OK`: 300 kết nối mở cùng lúc, kết nối nào cũng nhận đúng `PONG` của mình | |
| A1.5 | T4: `t NetTest.test_connect_disconnect_churn` | `OK`: mở/đóng 200 lần liên tiếp, server vẫn phục vụ | |
| A1.6 | T4: `t NetTest.test_large_responses_fully_delivered_via_epollout` | `OK`: client đọc chậm vẫn nhận đủ khoảng 720 KB, phần gửi dở được gửi nốt khi socket ghi được | |
| A1.7 | T4: `t NetTest.test_slow_reader_gets_disconnected` | `OK`: client không đọc, hàng đợi gửi vượt 1 MB thì bị đóng; client khác không bị ảnh hưởng | |

---

Tiếp theo: [A2](A02-dang-ky.md)
