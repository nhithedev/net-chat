# Chức năng của hệ thống Chat và cách thực hiện

Ứng dụng chat nhiều người dùng cho bài tập lớn Lập trình mạng. Tài liệu này nêu **hệ thống làm gì** và **mỗi chức năng được thực hiện bằng message nào, ở đâu**. Khung dữ liệu, cấu trúc message, mã lỗi, log khung và lõi mạng C nằm ở [protocol-v2.md](protocol-v2.md).

## 1. Kiến trúc tóm tắt

```
React (renderer) ──IPC──> Electron main ──pipe──> netchat-core (C) ──TCP──> Server C (epoll) ──> PostgreSQL
```

| Thành phần | Việc chính |
|---|---|
| Giao diện React | Hiển thị, giữ trạng thái, gọi `window.netchat.request(...)`, nhận `EVT_*` |
| Electron main | Chạy `netchat-core` (trên Windows qua `wsl.exe`), chuyển tiếp, ghép `id` request với `Promise`, đệm event tới sớm |
| `netchat-core` (C, chạy trong WSL) | Toàn bộ phía mạng của client: socket, khung, `seq`/`ack`, mã hóa, heartbeat, kết nối lại, log khung |
| Server C (epoll) | Khung, giải mã, nghiệp vụ, phiên, định tuyến tin, rate limit, ghi DB, log khung |
| PostgreSQL (Docker) | User, phiên, bạn bè, nhóm, tin nhắn, trạng thái giao |

Trọng tâm là **lập trình mạng**: xử lý luồng TCP, cơ chế I/O của server, quản lý phiên, xử lý ngắt kết nối, và đối chiếu được log khung của client và server để biết khung nào bị mất.

## 2. Bảng tổng hợp

Mức: **P0** = bắt buộc; **mở rộng** = ngoài danh sách bắt buộc, đã có trên server.

| # | Chức năng | Message chính | Mức |
|---|---|---|---|
| 1 | Đăng ký tài khoản | `REGISTER` | P0 |
| 2 | Đăng nhập, khôi phục phiên | `LOGIN`, `RESUME` | P0 |
| 3 | Đăng xuất | `LOGOUT` | P0 |
| 4 | Xem danh sách người dùng online | `ONLINE_LIST`, `EVT_USER_ONLINE/OFFLINE` | P0 |
| 5 | Gửi lời mời kết bạn | `FRIEND_REQUEST`, `EVT_FRIEND_REQUEST` | P0 |
| 6 | Chấp nhận / từ chối kết bạn | `FRIEND_ACCEPT`, `FRIEND_REJECT`, `EVT_FRIEND_ACCEPTED/REJECTED` | P0 |
| 7 | Hủy kết bạn | `FRIEND_REMOVE`, `EVT_FRIEND_REMOVED` | P0 |
| 8 | Danh sách bạn bè và trạng thái | `FRIEND_LIST` | P0 |
| 9 | Gửi tin nhắn 1-1 | `MSG_SEND`, `EVT_MSG`, `CHAT_OPEN` | P0 |
| 10 | Ngắt kết nối / dừng chat | `CHAT_CLOSE`, `EVT_CHAT_CLOSED`, `EVT_PEER_DISCONNECTED`, `LOGOUT`, đóng socket | P0 |
| 11 | Tạo nhóm chat | `GROUP_CREATE` | P0 |
| 12 | Thêm người vào nhóm | `GROUP_INVITE`, `GROUP_ACCEPT/DECLINE`, `EVT_GROUP_INVITE/JOINED` | P0 |
| 13 | Xóa người khỏi nhóm | `GROUP_KICK`, `EVT_GROUP_KICKED/LEFT` | P0 |
| 14 | Rời nhóm | `GROUP_LEAVE`, `EVT_GROUP_LEFT` | P0 |
| 15 | Gửi tin vào nhóm | `GROUP_MSG_SEND`, `EVT_GROUP_MSG`, `GROUP_HISTORY` | P0 |
| 16 | Tin nhắn offline | `MSG_SEND`/`GROUP_MSG_SEND` + `EVT_OFFLINE_MSGS`, `OFFLINE_ACK` | P0 |
| 17 | Giao diện đồ họa | toàn bộ message, qua `window.netchat` | P0 |
| 18 | Mã hóa đường truyền | `HELLO` | P0 |
| 19 | Log khung (client và server) | không có message riêng; `seq`/`ack` trong khung | P0 |
| 20 | Đổi mật khẩu, đổi tên hiển thị | `CHANGE_PASSWORD`, `UPDATE_PROFILE` | mở rộng |
| 21 | Tìm người dùng để kết bạn (cả người offline) | `USER_SEARCH` | mở rộng |

---

## 3. Cách thực hiện từng chức năng

Quy ước: **C→S** là request, **S→C** là response hoặc event. Mọi request có `id` và response `<TYPE>_RES` mang lại `id` đó. Các bước "Lõi" là việc của `netchat-core`, "Server" là việc của Server C; giao diện chỉ gọi `window.netchat`.

### 3.1 Đăng ký tài khoản

1. Giao diện gọi `request('REGISTER', {username, password, display_name})` khi kết nối ở trạng thái `CONNECTED`.
2. Server kiểm tra: `username` 3–20 ký tự `a-z 0-9 _` (đổi sang chữ thường), `password` 6–64, `display_name` 1–30. Sai thì `ERR_BAD_REQUEST`.
3. Sinh salt ngẫu nhiên, tính SHA-256(salt + password), `INSERT` vào bảng user trong một transaction ngắn.
4. Trùng username thì `ERR_ALREADY_EXISTS` (6); thành công thì `REGISTER_RES ok`.
5. Giao diện: form đăng ký, hiển thị lỗi theo `error.code`; đăng ký xong có thể tự đăng nhập.

### 3.2 Đăng nhập và khôi phục phiên

1. Ngay khi kết nối, lõi gửi `HELLO` một mình, chờ `HELLO_RES`, rồi bật mã hóa (chức năng 18).
2. C→S `LOGIN` với `username`, `password`.
3. Server tìm user: `username` sai định dạng thì `ERR_BAD_REQUEST`; đúng định dạng nhưng không có thì `ERR_USER_NOT_FOUND` (1001); băm mật khẩu với salt đã lưu, sai thì `ERR_WRONG_PASSWORD` (1002). Kết nối đã đăng nhập mà gửi `LOGIN`/`REGISTER`/`RESUME` nữa thì `ERR_BAD_REQUEST`.
4. Tài khoản đã có kết nối khác thì kết nối cũ nhận `EVT_KICKED` (`login_elsewhere`) rồi bị đóng.
5. Sinh `token` 32 byte hex, lưu cùng hạn (1 ngày khi kết nối còn mở; rút còn 60 giây khi mất kết nối, xem 3.10), chuyển kết nối sang `AUTHENTICATED`, trả `LOGIN_RES` (`token`, `username`, `display_name`).
6. Server đẩy `EVT_OFFLINE_MSGS` (3.16) cho kết nối này và báo `EVT_USER_ONLINE` cho bạn bè đang online. Hai việc đi tới hai kết nối khác nhau nên thứ tự giữa chúng không quan trọng.
7. Main đưa `token` cho lõi (`set_session`). Mất kết nối trong 60 giây, lõi tự kết nối lại, gửi `HELLO` rồi `RESUME` bằng `token`; sai hoặc hết hạn thì `ERR_TOKEN_INVALID` (1003) và giao diện về màn đăng nhập. Lõi báo `closed` kèm lý do để giao diện phân biệt: `token_invalid`, `resume_timeout` (quá 60 s), `connection_lost` (chưa đăng nhập nên không có `token`), `kicked` (đăng nhập ở nơi khác: **không** nối lại, màn hình "đã đăng nhập ở nơi khác" lo phần còn lại), `logout`, `client_closed` (bảng đầy đủ: protocol-v2.md 4.6).
8. Chưa đăng nhập trong 30 giây thì server đóng kết nối.

### 3.3 Đăng xuất

1. C→S `LOGOUT`.
2. Server hủy `token`, trả `LOGOUT_RES ok`, rồi đóng kết nối TCP.
3. Server báo `EVT_USER_OFFLINE` cho bạn bè và `EVT_PEER_DISCONNECTED` cho người đang chat 1-1 với user này (kể cả chưa kết bạn). Giao diện ghi một dòng "… đã ngắt kết nối" vào chat 1-1 nếu nó đã có tin (cuộc trò chuyện còn trống thì bỏ qua); `EVT_CHAT_CLOSED` cũng ghi dòng "… đã dừng cuộc trò chuyện" theo cùng quy tắc. Chấm online của thành viên nhóm (và của người chưa kết bạn) cập nhật theo vòng hỏi `ONLINE_LIST`, không có event riêng.
4. Main xóa `token` ở lõi, giao diện về màn đăng nhập; lõi không tự `RESUME` sau đăng xuất.

### 3.4 Xem danh sách người dùng online

- C→S `ONLINE_LIST`: server trả `users` `{username, display_name}` của mọi kết nối đã xác thực, dựng từ bảng kết nối trong bộ nhớ (không truy vấn DB).
- Cập nhật thời gian thực bằng `EVT_USER_ONLINE` / `EVT_USER_OFFLINE`; hai event này gửi cho **bạn bè**. Muốn thấy thay đổi của người chưa là bạn thì gọi lại `ONLINE_LIST`.
- Giao diện gọi `ONLINE_LIST` sau khi đăng nhập, dùng để chọn người gửi lời mời kết bạn.
- Phạm vi: danh sách là người **đang online**, không liệt kê mọi tài khoản đã đăng ký. Muốn tìm cả người offline thì dùng `USER_SEARCH` (3.5).

### 3.5 Gửi lời mời kết bạn

0. Tìm người để mời: C→S `USER_SEARCH` (`query`, `limit`, `offset`). Khác `ONLINE_LIST`, server truy vấn bảng user nên tìm trong **mọi tài khoản đã đăng ký**, kể cả người đang offline; mỗi kết quả kèm `online` và `relation` (quan hệ với người gọi). Quy tắc khớp, thứ tự và giới hạn: protocol-v2.md mục 5.2.
1. C→S `FRIEND_REQUEST` với `to`.
2. Server kiểm tra: `to` là chính mình thì `ERR_BAD_REQUEST`; không tồn tại thì `ERR_NOT_FOUND`; đã là bạn hoặc đã mời thì `ERR_ALREADY_EXISTS`.
3. Ghi quan hệ `pending` (người mời → người nhận) vào DB.
4. Người nhận online thì nhận `EVT_FRIEND_REQUEST` (`from`, `display_name`). Offline thì lời mời nằm trong DB và hiện ở `pending_in` của `FRIEND_LIST` khi họ đăng nhập.
5. Giao diện: hộp thoại "Thêm bạn" gọi `USER_SEARCH` theo từ khóa đang gõ (chờ 250 ms sau lần gõ cuối, phân trang theo `total`), hiện chấm online và nhãn quan hệ (bạn bè / đã gửi lời mời / đã mời bạn; ba nhóm này không chọn được). Vẫn nhập tay được một username bất kỳ. Thông báo khi nhận lời mời.

### 3.6 Chấp nhận / từ chối kết bạn

- Chấp nhận: C→S `FRIEND_ACCEPT` (`from`). Server đổi `pending` thành `accepted`, trả `ok`, đẩy `EVT_FRIEND_ACCEPTED` cho người đã mời.
- Từ chối: C→S `FRIEND_REJECT` (`from`). Server đánh dấu lời mời là đã từ chối (không còn trong `pending`, người kia mời lại được), đẩy `EVT_FRIEND_REJECTED`.
- Không có lời mời tương ứng thì `ERR_NOT_FOUND`.
- Từ sau khi chấp nhận, hai bên nhận `EVT_USER_ONLINE/OFFLINE` của nhau (từ lần đăng nhập hoặc ngắt kết nối kế tiếp). `EVT_FRIEND_ACCEPTED` không kèm trạng thái online, nên giao diện gọi lại `FRIEND_LIST` để biết bạn mới đang online hay không.

### 3.7 Hủy kết bạn

1. C→S `FRIEND_REMOVE` (`username`).
2. Server xóa quan hệ (không phải bạn thì `ERR_NOT_FOUND`), trả `ok`, đẩy `EVT_FRIEND_REMOVED` cho bên kia nếu online.
3. Hai người vẫn nhắn được cho nhau (chat 1-1 không cần là bạn bè), giao diện chỉ đánh dấu "Chưa kết bạn"; lịch sử cũ giữ nguyên trong DB.

### 3.8 Danh sách bạn bè và trạng thái

1. C→S `FRIEND_LIST` (không tham số).
2. Server trả `friends` `{username, display_name, online}`, `pending_in`, `pending_out`. `online` lấy từ bảng kết nối đang mở.
3. Gọi sau khi đăng nhập hoặc `RESUME`; sau đó giữ trạng thái bằng `EVT_USER_ONLINE/OFFLINE`, không cần hỏi lại định kỳ.

### 3.9 Gửi tin nhắn 1-1

1. Chọn bạn: C→S `CHAT_OPEN` (`with`); server trả `history` (tối đa 50 tin, cũ đến mới). Giao diện giữ lịch sử đã tải trong bộ nhớ nên chuyển qua lại không mất tin.
2. Gửi: C→S `MSG_SEND` (`to`, `text` ≤ 4000 byte).
3. Server kiểm tra: nhắn cho chính mình hoặc `text` rỗng thì `ERR_BAD_REQUEST`; quá 4000 byte thì `ERR_TOO_LARGE`; người nhận không tồn tại thì `ERR_NOT_FOUND`; quá 20 message/giây thì `ERR_RATE_LIMIT` (kiểm tra trước mọi điều trên).
4. Server lưu tin vào DB lấy `msg_id` tăng dần. Người nhận online thì đẩy `EVT_MSG` và trả `delivered: true`; không thì lưu chưa giao, trả `delivered: false` (3.16).
5. Giao diện: hiển thị tin của mình ngay khi có response, đánh dấu "đã giao / chưa giao" theo `delivered`; tin mới tự cuộn xuống.

### 3.10 Ngắt kết nối

| Tình huống | Cách thực hiện |
|---|---|
| Dừng một cuộc trò chuyện 1-1 (nút "Đóng cuộc trò chuyện" trong giao diện) | C→S `CHAT_CLOSE` (`with`). Nếu bên kia đang mở chat với mình thì nhận `EVT_CHAT_CLOSED`, và cuộc trò chuyện coi như dừng ở cả hai phía: gọi `CHAT_CLOSE` lần nữa không báo lại, và sau đó một bên rớt mạng thì bên kia không nhận `EVT_PEER_DISCONNECTED`. Kết nối TCP vẫn mở. |
| Người dùng thoát hẳn | `LOGOUT` (3.3). |
| Rớt mạng / tắt ứng dụng | Server thấy `recv` trả 0 hoặc lỗi, dọn fd, giữ phiên 60 giây (token chỉ còn dùng được 60 giây), báo `EVT_PEER_DISCONNECTED` cho người đang mở chat 1-1 với user này, `EVT_USER_OFFLINE` cho bạn bè. Log ghi dòng `CLOSE` với `tx_seq`, `rx_seq` để đối chiếu với bên kia (3.19). |
| Im lặng quá 60 giây | Server gửi `EVT_KICKED` (`timeout`) rồi đóng. Lõi tránh bằng `PING` theo chu kỳ, server trả `PONG`. |

Khi kết nối đóng, lõi báo `STATUS reconnecting` và thử `RESUME` trong 60 giây (không thử lại khi đã `closed` vì `client_closed`, `logout`, `kicked`, `token_invalid`); giao diện hiện trạng thái kết nối tương ứng.

### 3.11 Tạo nhóm chat

1. C→S `GROUP_CREATE` (`name` 1–40 ký tự).
2. Server tạo nhóm, thêm người tạo làm thành viên vai trò `owner`, trả `group_id`.
3. Giao diện cập nhật danh sách nhóm.

### 3.12 Thêm người vào nhóm

Thêm theo kiểu **mời rồi chấp nhận**:

1. Thành viên bất kỳ: C→S `GROUP_INVITE` (`group_id`, `username`). Server kiểm tra lần lượt: người gọi là thành viên (`ERR_NOT_MEMBER`), người được mời tồn tại (`ERR_NOT_FOUND`) và là **bạn của người mời** (`ERR_NOT_FRIENDS`), nhóm chưa đủ 100 người kể cả người đang được mời (`ERR_TOO_LARGE`), chưa là thành viên hoặc chưa được mời (`ERR_ALREADY_EXISTS`).
2. Server lưu lời mời, đẩy `EVT_GROUP_INVITE` cho người được mời. Offline thì lời mời hiện trong `invites` của `GROUP_LIST` khi đăng nhập.
3. Người được mời: `GROUP_ACCEPT` (nhận `members`; server đẩy `EVT_GROUP_JOINED` cho thành viên hiện có) hoặc `GROUP_DECLINE`.
4. Vào nhóm xong, giao diện gọi `GROUP_HISTORY` lấy 50 tin gần nhất.

### 3.13 Xóa người khỏi nhóm

1. C→S `GROUP_KICK` (`group_id`, `username`). Chỉ **owner** được gọi, người khác nhận `ERR_PERMISSION`.
2. Server xóa thành viên, đẩy `EVT_GROUP_KICKED` cho người bị đuổi và `EVT_GROUP_LEFT` cho các thành viên còn lại.
3. Người bị đuổi không còn gửi/xem được nhóm (`ERR_NOT_MEMBER`); giao diện của họ xóa nhóm khỏi danh sách và hiện thông báo.

### 3.14 Rời nhóm

1. C→S `GROUP_LEAVE` (`group_id`).
2. Server xóa người đó khỏi nhóm và đẩy `EVT_GROUP_LEFT` cho thành viên còn lại.
3. Người rời là owner thì quyền chuyển cho thành viên vào nhóm sớm nhất; nhóm hết người thì xóa.

### 3.15 Gửi tin vào nhóm

1. C→S `GROUP_MSG_SEND` (`group_id`, `text`). Không phải thành viên thì `ERR_NOT_MEMBER` (kiểm tra trước); `text` quá 4000 byte thì `ERR_TOO_LARGE`, rỗng thì `ERR_BAD_REQUEST`.
2. Server lưu tin, lấy `msg_id`, trả `msg_id`, `ts`.
3. Server đẩy `EVT_GROUP_MSG` cho mọi thành viên đang online **trừ người gửi**. Thành viên offline được lưu chưa giao theo từng người (3.16), nên cần bảng trạng thái giao theo cặp (tin, người nhận).
4. Lịch sử: `GROUP_HISTORY` trả 50 tin gần nhất của nhóm (kể cả tin trước khi người gọi vào nhóm). Giới hạn kích thước của phản hồi: xem protocol-v2.md, mục 7.

### 3.16 Tin nhắn offline

Không có lệnh riêng: người gửi dùng `MSG_SEND` / `GROUP_MSG_SEND`, server tự quyết định theo việc người nhận có kết nối hay không.

1. Người nhận không có kết nối: server lưu tin chưa giao; response 1-1 có `delivered: false`.
2. Khi người nhận `LOGIN`/`RESUME` thành công, server đẩy `EVT_OFFLINE_MSGS` gồm tối đa 100 tin sắp theo `msg_id` tăng dần; mỗi tin có `kind` là `direct` hoặc `group`. Batch phải vừa một khung (tối đa 65536 byte), nên tin dài thì batch có ít hơn 100 tin; phần còn lại đến ở batch kế sau `OFFLINE_ACK`.
3. Giao diện hiển thị, khử trùng theo `msg_id`, rồi gửi `OFFLINE_ACK` với `up_to_msg_id` lớn nhất đã nhận.
4. Server đánh dấu đã giao các tin **của riêng người này** có `msg_id` ≤ mốc trong batch vừa gửi (vì `msg_id` của tin 1-1 và tin nhóm cùng tăng trên một dãy), rồi đẩy batch kế nếu còn.
5. Rớt mạng trước khi ACK thì tin vẫn chưa giao và được gửi lại lần đăng nhập sau (giao ít nhất một lần).

### 3.17 Giao diện đồ họa

React chạy trong Electron, nói chuyện với phía mạng chỉ qua `window.netchat` (xem protocol-v2.md, mục 10.4). Có hai chế độ: **trong Electron** (`live`: mọi thứ đi qua server thật) và **trên trình duyệt** (`npm run dev`: không có lõi mạng nên giao diện chạy nhánh giả lập; nhánh này theo cùng quy tắc của server và không bịa hoạt động của người khác).

- **Lớp kết nối:** `request(type, data)` trả `Promise` theo `id`; `onEvent` nhận `EVT_*`; `onStatus` nhận `connecting | open | reconnecting | restored | closed`; `onAudit` nhận dòng log khung. `EVT_*` tới sớm (nhất là `EVT_OFFLINE_MSGS`) được main giữ lại tới khi giao diện sẵn sàng.
- **Store (hook):** `useChatPrototype` giữ `friends`, `pending_in/out`, `groups`, `members`, `invites`, `conversations[key]` (khóa `dm:<username>` hoặc `group:<id>`); khi `live` ủy quyền cho `useServerChat` (bạn bè, online, chat 1-1, tin offline) và `useServerGroups` (nhóm). `useAccountPrototype` lo tài khoản; `useConnectionStatus` lo trạng thái kết nối; `useAuditStore` giữ 500 dòng log khung gần nhất.
- **Màn hình đã nối server thật:** đăng ký/đăng nhập, khôi phục phiên sau F5 (`getSession`); thanh bên (bạn bè có chấm online, người online, lời mời kết bạn, nhóm, lời mời nhóm); chat 1-1 và chat nhóm (lịch sử khi mở, trạng thái "đã giao/chưa giao" của tin 1-1); tạo nhóm, mời (chỉ liệt kê bạn bè), chấp nhận/từ chối, đuổi, rời; tin offline (banner "Bạn có N tin nhắn mới khi offline", khử trùng theo `msg_id`, `OFFLINE_ACK`); đổi tên hiển thị và đổi mật khẩu; thanh trạng thái kết nối; toast cho `EVT_FRIEND_REQUEST`, `EVT_GROUP_INVITE`, `EVT_FRIEND_*`; màn hình riêng cho `EVT_KICKED` (`login_elsewhere`) và cho kết nối không khôi phục được; thông báo cho `EVT_GROUP_KICKED`.
- **Không có** (đã gỡ ở cả hai chế độ) vì server không có chức năng tương ứng: bio và avatar, "online lần cuối", xóa tài khoản, chặn người dùng và danh sách chặn, hủy lời mời kết bạn đã gửi, menu thao tác tin, "đang gõ".
- **Nhánh giả lập (trình duyệt)** theo `client/src/mocks/rules.ts`: `ERR_ALREADY_EXISTS` cả chiều ngược khi mời kết bạn, chỉ mời nhóm được bạn bè (`ERR_NOT_FRIENDS`), nhóm tối đa 100 người tính cả lời mời chờ, chỉ owner được đuổi, owner rời thì chuyển cho người vào sớm nhất, `delivered` chỉ `true` khi người nhận online, tin offline chia batch ≤ 100 tin. Người được mời nhóm (bạn bè) tự chấp nhận sau vài giây để thấy `EVT_GROUP_JOINED`.
- **Panel log** (nút "Bật log hoạt động" ở trang tài khoản) có hai thẻ: **Hoạt động** (sự kiện nghiệp vụ suy ra từ lưu lượng thật theo bảng `lib/activityEvents.json`, khớp các dòng hoạt động của server, protocol-v2.md mục 9.6; chỉ việc của chính client này, `connId` đúng `conn=<n>` của server, không có nội dung tin; nút tải xuống xuất JSON cho `tools/audit/activity_check.py`) và **Mạng** (log khung của lõi, 3.19: `TX`/`RX seq=… ack=… len=… type=…`, `GAP`, `DUP`, `DROP`, `CLOSE`; dòng kết thúc `!!` tô đậm). Ngoài Electron thẻ "Mạng" trống và thẻ "Hoạt động" chỉ có việc của tab này.
- **Lỗi:** ánh xạ `error.code` sang thông báo tiếng Việt (`lib/errors.ts`, có ngữ cảnh riêng cho nhóm), không dựa vào `error.message`.
- **Bảo mật renderer:** không có quyền ra mạng (CSP `connect-src 'none'` ở bản build; bản dev không áp CSP để Vite HMR chạy).

### 3.18 Mã hóa đường truyền

1. Sau khi kết nối, lõi gửi `HELLO` (rõ) với danh sách `enc` hỗ trợ và `ping_ms`; server trả `HELLO_RES` (rõ) với `enc` được chọn.
2. Từ khung kế tiếp, hai bên mã hóa/giải mã payload bằng phép dịch byte (Caesar, khóa cố định 3).
3. Server giải mã ngay sau khi ghép đủ khung, trước khi parse JSON; mã hóa ngay trước khi đưa vào hàng đợi gửi. Tầng nghiệp vụ không biết có mã hóa.
4. Mật khẩu đi trong payload đã mã hóa; server vẫn chỉ lưu SHA-256 + salt.
5. Đây là phép che dữ liệu đơn giản, không phải bảo mật; chi tiết giới hạn ở protocol-v2.md, mục 8.

### 3.19 Log khung (client và server)

Mục đích: **biết khung nào đã gửi mà bên kia không nhận**, bằng cách so log hai phía, cùng một định dạng.

1. Mọi khung có `seq` (số thứ tự gửi) và `ack` (số thứ tự lớn nhất đã nhận); tầng mạng tự điền, nghiệp vụ không can thiệp.
2. Mỗi khung gửi đi ghi một dòng `TX`, mỗi khung nhận được ghi một dòng `RX` (kèm `seq`, `ack`, `len`, `type`).
3. Bên nhận kiểm tra `seq` mỗi khung: liên tục thì bình thường; nhảy cóc thì ghi `GAP expected=… got=… missing=…`; lặp thì ghi `DUP` và bỏ khung. Khung không gửi được (kết nối đang đóng) ghi `DROP`.
4. Khi kết nối đóng, mỗi bên ghi `CLOSE tx_seq=… rx_seq=…` (và số byte chưa gửi).
5. `conn` trong mỗi dòng luôn là `conn_id` của server (client lấy từ `HELLO_RES`), nên hai file ghép được theo `(conn, seq)`. Dòng bất thường kết thúc bằng `!!`.
6. `tools/audit/merge.py server.log client.log` in `LOST S->C conn=… seq=… type=…` cho mỗi khung server gửi mà client không nhận (và ngược lại), kể cả khung ở cuối luồng.
7. Log ghi ra file; log không bao giờ chứa nội dung tin nhắn. Server dùng `NETCHAT_LOG` (mặc định `server.log`); lõi client ghi `audit.log` hoặc `audit-<profile>.log` trong thư mục `userData` của Electron (`%APPDATA%\netchat-<profile>\`). Lõi dùng chung `common/framelog.c` với server, và đẩy cùng các dòng đó lên thẻ "Mạng" của giao diện (3.17).

Định dạng dòng và ví dụ nằm ở protocol-v2.md, mục 9.

### 3.20 Đổi mật khẩu và tên hiển thị (mở rộng)

- C→S `CHANGE_PASSWORD` (`old_password`, `new_password` 6–64 ký tự): sai mật khẩu cũ thì `ERR_WRONG_PASSWORD` (1002); mật khẩu mới sai độ dài thì `ERR_BAD_REQUEST`. Server sinh salt mới, băm lại rồi lưu.
- C→S `UPDATE_PROFILE` (`display_name` 1–30 ký tự): trả `display_name` mới. Bạn bè thấy tên mới ở lần `FRIEND_LIST` kế tiếp, không có event.

---

## 4. Yêu cầu phi chức năng

| Mã | Yêu cầu |
|---|---|
| NF-1 | Server C dùng `epoll` không chặn, một thread xử lý được nhiều kết nối đồng thời. Truy vấn DB chạy đồng bộ trong chính thread này (DB cùng máy nên chấp nhận được); DB chậm hoặc mất kết nối thì mọi kết nối cùng chờ. |
| NF-2 | Xử lý đúng TCP là luồng byte ở **cả hai đầu C**: nhiều khung trong một `recv`, một khung chia nhiều `recv`, header bị cắt, `send` gửi thiếu. |
| NF-3 | Tuân thủ các giới hạn ở protocol-v2.md, mục 7 (payload, tốc độ gửi, hàng đợi gửi...); vượt hàng đợi thì đóng kết nối. Hệ thống chỉ chuyển văn bản: không gửi tệp/ảnh, nên mọi message vừa một khung 64 KB. |
| NF-4 | Dọn tài nguyên đúng khi `recv` trả 0 hoặc lỗi: không rò fd/bộ nhớ; bạn bè và người đang chat được báo. |
| NF-5 | Ghi DB bằng transaction ngắn; lỗi DB trả `ERR_INTERNAL`, không làm sập server. |
| NF-6 | Phía mạng của client do code C quản lý; renderer không có quyền ra mạng. |
| NF-7 | Mọi dữ liệu trên dây đi qua lớp mã hóa đã thương lượng; mật khẩu không bao giờ được lưu thô. |
| NF-8 | Log khung chỉ là một dòng ghi file cho mỗi khung, không làm chậm đường dữ liệu đáng kể. |

## 5. Dữ liệu cần lưu

Thiết kế bảng cụ thể nằm ở [schema.sql](schema.sql). Các thực thể:

- **Người dùng:** username, tên hiển thị, băm mật khẩu, salt.
- **Phiên:** token, user, hạn sử dụng.
- **Quan hệ bạn bè:** hai user, trạng thái (chờ / đã chấp nhận).
- **Nhóm và thành viên:** tên, owner, thời điểm vào nhóm, trạng thái lời mời.
- **Tin nhắn:** người gửi, đích (user hoặc nhóm), nội dung, thời gian, `msg_id` tăng dần.
- **Trạng thái giao:** tin nào đã giao cho người nhận nào.

Nhật ký của hệ thống là log khung: **file** ở mỗi bên (`NETCHAT_LOG`, mặc định `server.log` ở server), không nằm trong DB. Bảng `activity_logs` trong schema.sql hiện không dùng.

## 6. Phụ thuộc giữa các chức năng

```
Khung + HELLO + mã hóa + log khung ──> Đăng ký ──> Đăng nhập ──> Danh sách online
                                                          ├─> Bạn bè (mời → chấp nhận) ──> Chat 1-1
                                                          │                              └─> Mời vào nhóm ──> Chat nhóm
                                                          └─> Tin offline (tự đẩy sau đăng nhập)
```

Thứ tự xây dựng: khung + `PING` → mã hóa + `HELLO` → log khung → tài khoản/đăng nhập → bạn bè → chat 1-1 → offline → nhóm → giao diện hoàn thiện (giao diện dựng song song từ bước đăng nhập). Các bước chi tiết ở protocol-v2.md, mục 13.

## 7. Kiểm thử chấp nhận

| Tình huống | Kết quả mong đợi |
|---|---|
| Gửi 2 khung liền trong một lần `send` | Server xử lý cả hai, đúng thứ tự. |
| Gửi 1 khung cắt thành nhiều mảnh, kể cả giữa header | Server ghép đúng, xử lý một lần. |
| `length` = 0 hoặc > 65536 | `ERR_PROTOCOL`, kết nối bị đóng, log ghi dòng lỗi giao thức. |
| Lệnh cần đăng nhập khi chưa xác thực | `ERR_NOT_AUTHENTICATED`. |
| `HELLO` rồi gửi khung chưa mã hóa | Server không parse được, trả `ERR_BAD_REQUEST`; kết nối không lệch pha. |
| Quan sát bằng `tcpdump` | Payload không đọc được thành chữ; header (`length`, `seq`, `ack`) đọc được. |
| Xóa tay một dòng `RX` trong log client (`audit-<profile>.log`) rồi chạy `merge.py` | In đúng `LOST S->C conn=… seq=… type=…` của khung đó. |
| Hai cửa sổ `--profile=1` và `--profile=2`: đăng ký, kết bạn, nhắn, tạo nhóm, mời, nhắn nhóm | Mỗi bên thấy đúng tin/sự kiện; thẻ "Mạng" của mỗi cửa sổ có `TX`/`RX` tương ứng; `merge.py server.log audit-1.log` báo "không có khung nào mất". |
| Dừng server vài giây rồi bật lại khi đang chat | Banner "Đang khôi phục phiên..." rồi biến mất; danh sách và lịch sử tự làm mới; log có `CLOSE` rồi kết nối mới với `RESUME`. |
| Rút mạng khi đang gửi | Hai bên ghi `CLOSE` với `tx_seq`/`rx_seq`; `merge.py` liệt kê khung không tới; sau đó `RESUME` thành công. |
| Đăng nhập cùng tài khoản từ hai cửa sổ | Cửa sổ cũ nhận `EVT_KICKED`. |
| Tắt ứng dụng khi đang chat 1-1 | Bên kia nhận `EVT_PEER_DISCONNECTED` (cả khi chưa kết bạn), bạn bè nhận `EVT_USER_OFFLINE`. |
| Reload renderer trong 60 giây | Không đứt TCP; giao diện lấy lại phiên từ main. |
| Nhắn cho bạn offline, bạn đó đăng nhập | Nhận `EVT_OFFLINE_MSGS`, sau `OFFLINE_ACK` không nhận lại. |
| Rớt mạng trước khi `OFFLINE_ACK` | Lần đăng nhập sau nhận lại tin. |
| Nhắn cho người chưa kết bạn | Gửi được; giao diện hiện badge "Chưa kết bạn". |
| `cd client && npm run test:contract && npm run check:activity` | Nhánh giả lập khớp bảng lỗi của protocol (`rules.test.ts`), ánh xạ lưu lượng → sự kiện khớp bảng (`activity.test.ts`), và bảng sự kiện khớp mọi dòng `net_log` của server (`activity_check.py --static`). |
| Hai cửa sổ `--profile=1/2`, xuất log ở thẻ "Hoạt động" rồi `python3 tools/audit/activity_check.py server.log activity.json` | Không thiếu/thừa: mỗi dòng hoạt động của server về tài khoản ở cửa sổ đã xuất log có đúng một mục cùng `conn`, `msg_id`. |
| Không phải owner gọi `GROUP_KICK` | `ERR_PERMISSION`. |
| Gửi > 20 message/giây | `ERR_RATE_LIMIT`. |
| Client không đọc, hàng đợi vượt 1 MB | Log ghi `QUEUE_FULL`, `CLOSE ... unsent_bytes`; server đóng kết nối đó, các kết nối khác không bị ảnh hưởng. |
