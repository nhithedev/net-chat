# N2. Ngắt và khôi phục kết nối (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Message:** `RESUME`, `PING`/`PONG`, `EVT_PEER_DISCONNECTED`, `EVT_KICKED`. **Mã nguồn:** `client/native/src/core.c` `reconnect`; `auth.c` `auth_net_on_close`, `handle_resume`; `net.c` `check_timeouts`.
**Điều kiện:** An, Bình, Chi online; An đang mở chat với Chi và đã có ít nhất một tin; cửa sổ 3 là cửa sổ mở sau cùng (nếu không chắc, đóng cửa sổ 3 rồi mở lại).

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N2.1 | **Rớt đột ngột.** T3: `pkill -9 -n -x netchat-core` (giết lõi mạng của Chi) | Chi: màn "Mất kết nối", nút **Thử lại**. An: dòng "Chi đã ngắt kết nối" và Chi chuyển sang "Ngoại tuyến" | |
| N2.2 | T3: `slog 5` | `client đóng kết nối` hoặc `recv lỗi`, rồi `CLOSE tx_seq=... rx_seq=...`, `ngắt kết nối user=chi01, giữ phiên 60s` | |
| N2.3 | Chi bấm **Thử lại**, đăng nhập lại | Vào được bình thường | |
| N2.4 | **Server khởi động lại.** T1: **Ctrl+C** | Các cửa sổ hiện "Đang khôi phục phiên..." | |
| N2.5 | Trong lúc đó Bình gửi một tin | Tin ghi "Gửi lỗi", toast "Chưa kết nối tới máy chủ" | |
| N2.6 | T1: chạy lại `./build/netchat-server` trong khoảng 10 giây | Dòng "Đang khôi phục phiên..." tự biến mất, **không phải nhập mật khẩu** | |
| N2.7 | An và Bình nhắn qua lại | Gửi nhận bình thường. `slog 20` có `RESUME user=an01`, `RESUME user=binh01` | |
| N2.8 | T3: `grep -E 'nối lại lần\|RESUME' client/audit-1.log \| tail -6` | `nối lại lần 1`, `lần 2`... với khoảng chờ tăng dần (0,5 – 1 – 2 giây, tối đa 5 giây, lệch ngẫu nhiên), rồi `RESUME thành công` | |
| N2.9 | **Client im lặng.** T3: `pkill -STOP -n -x netchat-core` (đóng băng lõi mở sau cùng), chờ khoảng 60 giây | Server ghi `không nhận được dữ liệu quá hạn (60 giây), đóng kết nối` | |
| N2.10 | Ngay sau đó: `pkill -CONT -n -x netchat-core` | Cửa sổ đó tự khôi phục phiên trong vài giây, log có `RESUME user=...` | |
| N2.11 | **Không đăng nhập.** T3: `time bash -c 'exec 3<>/dev/tcp/127.0.0.1/9000; tail -c +13 <&3'` | Sau khoảng 30 giây in `{"type":"EVT_KICKED","data":{"reason":"timeout"}}` rồi kết thúc | |
| N2.12 | **Đóng ứng dụng.** Đóng cửa sổ 3 bằng nút X | Log ghi `đăng xuất user=chi01`, không có "giữ phiên": tắt ứng dụng là thoát hẳn. Mở lại cửa sổ 3 và đăng nhập `chi01` | |
| N2.13 | T4: `t AuthTest.test_resume_with_token AuthTest.test_resume_bad_token` | `OK`: token đúng thì vào lại được, token sai thì mã 1003 | |
| N2.14 | **Quá 60 giây** (làm cuối cùng). T1: **Ctrl+C**, chờ hơn 60 giây | Các cửa sổ chuyển sang màn "Mất kết nối". Chạy lại server, bấm **Thử lại**, đăng nhập lại thì dùng tiếp được | |

**Sau khi xong:** cả ba đăng nhập lại.

---

Trước: [N1](N01-xu-ly-truyen-dong.md) · Tiếp theo: [N3](N03-tao-nhom.md)
