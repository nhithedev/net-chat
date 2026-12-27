# Đặc tả giao thức ứng dụng Chat

Tài liệu mô tả toàn bộ cách các thành phần của hệ thống nói chuyện với nhau: khung dữ liệu trên TCP, mã hóa đường truyền, cấu trúc message, phiên làm việc, log khung, lõi mạng C ở phía client. Chức năng của hệ thống nằm ở [chuc-nang.md](chuc-nang.md).

## 1. Kiến trúc

```
React (renderer) ──IPC──> Electron main ──pipe──> netchat-core (C) ──TCP──> Server C (epoll) ──> PostgreSQL
 giao diện               chuyển tiếp,              socket, khung,           nghiệp vụ
                         không có socket           mã hóa, heartbeat,
                                                   reconnect, log khung
```

| Thành phần | Ngôn ngữ | Trách nhiệm |
|---|---|---|
| Renderer | React/TypeScript | Giao diện và trạng thái hiển thị. Không có quyền ra mạng (CSP `connect-src 'none'`). |
| Electron main | JavaScript | Khởi chạy `netchat-core` (trên Windows qua `wsl.exe`), chuyển tiếp IPC ↔ pipe, ghép `id` của request với `Promise`, đệm các `EVT_*` tới trước khi giao diện kịp đăng ký nghe. Không mở socket. |
| **netchat-core** | **C** | `connect`, đọc/ghi socket, ghép/tách khung, `seq`/`ack`, mã hóa, `HELLO`, `PING`, kết nối lại + `RESUME`, log khung phía client. |
| **Server C** | **C** | `epoll` một thread, khung, giải mã, nghiệp vụ, phiên, định tuyến tin, rate limit, ghi DB, log khung phía server. |
| PostgreSQL | SQL | Lưu user, bạn bè, nhóm, tin nhắn, trạng thái giao. Chạy trong Docker. |

- Đường dữ liệu giữa client và server chỉ có **TCP thuần** tại cổng mặc định `9000`. Không có HTTP, không có WebSocket.
- Kiểm tra được: `grep -rE "node:net|fetch\(|WebSocket|XMLHttpRequest" client/src client/electron` không có kết quả.
- Server chạy trong WSL (Linux, vì dùng `epoll`); PostgreSQL chạy bằng Docker (`docker compose up -d db`, cổng 5432).
- `netchat-core` cũng là chương trình Linux, build và chạy trong WSL; Electron (Windows) khởi chạy nó bằng `wsl.exe --exec` và dùng stdin/stdout của `wsl.exe` làm pipe nhị phân (mục 10.5). Lõi kết nối `127.0.0.1:9000`, cùng máy với server; để chạy client trên máy khác trong LAN, đặt `NETCHAT_SERVER=<IP máy server>[:cổng]` trong file `client/.env` hoặc trong biến môi trường khi mở Electron (biến môi trường được ưu tiên; main dùng làm `host`/`port` mặc định cho `connect`). Cách cài đặt: [README.md](README.md).

---

## 2. Khung dữ liệu trên TCP

TCP là luồng byte, không có ranh giới message, nên mỗi message được đóng khung:

```
+---------------+---------------+---------------+-------------------------------+
| length (4 B)  | seq (4 B)     | ack (4 B)     | payload (length byte)         |
| uint32 BE     | uint32 BE     | uint32 BE     | JSON UTF-8, đã mã hóa (mục 8) |
+---------------+---------------+---------------+-------------------------------+
```

| Trường | Ý nghĩa |
|---|---|
| `length` | Độ dài **chỉ của payload** (không tính 12 byte header). `1 ≤ length ≤ 65536`. |
| `seq` | Số thứ tự của khung này trong chiều gửi của kết nối. Khung đầu tiên mỗi bên gửi có `seq = 1`, mỗi khung sau tăng 1. Tính theo modulo 2³². |
| `ack` | `seq` lớn nhất mà bên gửi **đã nhận được** từ bên kia trên kết nối này (0 nếu chưa nhận khung nào). |

- `seq` và `ack` do tầng mạng (`net.c` ở server, `netchat-core` ở client) tự điền ở mọi khung, tầng nghiệp vụ không biết tới chúng. Mục đích: phát hiện ngay khung bị mất (mục 9).
- Header luôn ở dạng rõ; chỉ payload được mã hóa.
- Mọi số nguyên trong header là big-endian (`htonl`/`ntohl`).
- Người nhận phải tự ghép/tách:
  - Một lần `recv` có thể chứa **nhiều** khung liền nhau.
  - Một khung có thể bị **chia** qua nhiều lần `recv`, kể cả header bị cắt (ví dụ mới nhận 5/12 byte header).
- **Giới hạn**: `length` bằng 0 hoặc lớn hơn 65536 là lỗi giao thức: gửi `ERR_PROTOCOL` (nếu còn gửi được) rồi **đóng kết nối**, vì không thể đồng bộ lại ranh giới khung.
- Khung nhỏ nhất là 13 byte (12 header + 1 payload); khung điển hình `MSG_SEND` dài 12 + 70 = 82 byte, trong đó header chiếm khoảng 15 %.

Ví dụ khung `PING` (payload 26 byte, `seq = 5`, `ack = 4`), chưa mã hóa và đã mã hóa với khóa 3:

```
header : 00 00 00 1A  00 00 00 05  00 00 00 04
rõ     : 7B 22 74 79 70 65 22 3A 22 50 49 4E 47 22 2C 22 69 64 22 3A 22 6B 2D 31 22 7D
mã hóa : 7E 25 77 7C 73 68 25 3D 25 53 4C 51 4A 25 2F 25 6C 67 25 3D 25 6E 30 34 25 80
```

---

## 3. Cấu trúc message (JSON)

Có 3 loại message, phân biệt bằng trường `type`.

### 3.1 Request (client → server)

```json
{ "type": "LOGIN", "id": "c-17", "data": { "username": "an", "password": "123456" } }
```

| Trường | Bắt buộc | Mô tả |
|---|---|---|
| `type` | có | Tên lệnh, IN HOA (mục 5). |
| `id` | có | Chuỗi duy nhất trong một kết nối. Giao diện dùng tiền tố `c-` (`c-1`, `c-2`...), `netchat-core` dùng `k-` cho message do nó tự gửi (`HELLO`, `PING`, `RESUME`). Server trả lại nguyên trong response. Riêng `PING` được bỏ `id` (khi đó `PONG` cũng không có `id`). |
| `data` | tùy lệnh | Đối tượng tham số. |

### 3.2 Response (server → client, trả lời một request)

```json
{ "type": "LOGIN_RES", "id": "c-17", "ok": true, "data": { "token": "..." } }
{ "type": "LOGIN_RES", "id": "c-17", "ok": false, "error": { "code": 1002, "message": "Sai mật khẩu" } }
```

- `type` = tên request + `_RES`; `id` = `id` của request; `ok` = `true`/`false`.
- `ok = false` thì có `error`; ngược lại có `data` (có thể vắng nếu không có gì trả về).

### 3.3 Event (server → client, tự đẩy)

```json
{ "type": "EVT_MSG", "data": { "msg_id": 42, "from": "an", "text": "hi", "ts": 1761412345678 } }
```

`type` luôn bắt đầu bằng `EVT_`; không có `id` và `ok`.

### 3.4 Quy ước chung

- Tên trường JSON dùng `snake_case`; `type` dùng `UPPER_SNAKE_CASE`.
- Thời gian `ts` là **Unix epoch tính bằng mili giây** (số nguyên).
- `msg_id`, `group_id` là số nguyên do server cấp, tăng dần (an toàn trong JavaScript vì < 2⁵³).
- Người dùng được định danh bằng `username` (duy nhất, server lưu chữ thường).
- Server **bỏ qua** trường lạ trong `data`; thiếu trường bắt buộc hoặc sai kiểu thì trả `ERR_BAD_REQUEST` (code 1).
- `text` tối đa 4000 byte UTF-8.

---

## 4. Phiên làm việc

### 4.1 Trạng thái kết nối

```
CONNECTED ──LOGIN/RESUME ok──> AUTHENTICATED ──LOGOUT / đóng / timeout──> CLOSED
    │
    └── 30 s không đăng nhập ──> CLOSED
```

- Ngay sau khi kết nối, kết nối ở trạng thái `CONNECTED`. Chỉ được gửi `HELLO`, `REGISTER`, `LOGIN`, `RESUME`, `PING`. Lệnh khác trả `ERR_NOT_AUTHENTICATED` (code 2). Ngược lại, kết nối đã `AUTHENTICATED` mà gửi `REGISTER`/`LOGIN`/`RESUME` thì nhận `ERR_BAD_REQUEST`.
- Kết nối chưa xác thực quá **30 giây** bị server đóng.

### 4.2 HELLO: thương lượng mã hóa và nhịp heartbeat

```json
C→S {"type":"HELLO","id":"k-1","data":{"proto":1,"client":"core/0.1","enc":["caesar"],"ping_ms":1000}}
S→C {"type":"HELLO_RES","id":"k-1","ok":true,"data":{"proto":1,"enc":"caesar","ping_ms":1000,"conn_id":17,"max_payload":65536}}
```

| Trường | Ý nghĩa |
|---|---|
| `enc` (request) | Danh sách thuật toán mã hóa client hỗ trợ: `"caesar"`. Rỗng hoặc vắng là không mã hóa. |
| `enc` (response) | Thuật toán server chọn: `"caesar"` hoặc `"none"`. |
| `ping_ms` | Chu kỳ `PING` đề nghị (500–60000, mặc định 20000). Server chọn giá trị cuối. |
| `conn_id` | Số định danh kết nối ở server; dùng để ghép log hai phía (mục 9.2). |

- `HELLO` là tùy chọn và chỉ gửi **một lần** (lần hai trả `ERR_BAD_REQUEST`). Kết nối không gửi `HELLO` chạy ở chế độ `enc = none`, `ping_ms = 20000`.
- `HELLO` và `HELLO_RES` luôn ở dạng rõ. Client **gửi `HELLO` một mình và chờ `HELLO_RES`**; từ khung kế tiếp, mỗi chiều mã hóa payload theo `enc` đã chọn. (Nếu client gửi thêm khung trước khi nhận `HELLO_RES`, server không biết khung đó rõ hay đã mã hóa.)

### 4.3 Token và khôi phục phiên

- `LOGIN` thành công trả về `token` (chuỗi ngẫu nhiên 32 byte hex), gắn với `username`.
- Khi mất kết nối đột ngột, phiên được **giữ 60 giây**. Trong thời gian đó client mở kết nối mới, gửi `HELLO` rồi `RESUME` với `token` để vào lại mà không cần mật khẩu.
- `LOGOUT` hoặc hết 60 giây thì token bị hủy.
- Client **tự đóng** khi đang đăng nhập (tắt app, đóng cửa sổ, `Ctrl+C` ở terminal, lệnh `close`): lõi gửi `LOGOUT` trước khi đóng socket (chờ `LOGOUT_RES` tối đa 1 giây) nên phiên không bị giữ. Chỉ kết nối mất mà không có `LOGOUT` (rớt mạng, tiến trình bị hủy đột ngột, server đóng vì im lặng) mới giữ phiên.
- Cài đặt: token có hạn **1 ngày** khi kết nối còn mở (mỗi `RESUME` thành công gia hạn lại 1 ngày); khi kết nối đóng, hạn bị rút còn 60 giây. Kết nối mở liên tục quá 1 ngày rồi rớt thì token đã hết hạn nên `RESUME` thất bại.
- Trạng thái online/offline của user tính theo **kết nối đang mở**, không tính theo thời gian giữ phiên.
- Mỗi kết nối TCP mới có không gian `seq`/`ack` riêng, bắt đầu lại từ 1.

### 4.4 Đăng nhập trùng

Mỗi tài khoản chỉ có **một kết nối** hoạt động. Khi đăng nhập từ nơi thứ hai, kết nối cũ nhận `EVT_KICKED` với `reason = "login_elsewhere"` rồi bị đóng; kết nối mới đăng nhập bình thường.

### 4.5 Heartbeat và timeout

- `PING` chỉ đi từ client tới server; server trả `PONG` ngay (giữ nguyên `id`). Server không tự gửi `PING`.
- Client gửi `PING` khi đã `ping_ms` không gửi khung nào, để server không đóng kết nối vì im lặng. Khi đang đăng nhập, giao diện hỏi `ONLINE_LIST` mỗi 5 giây nên `PING` hiếm khi xuất hiện.
- Server đóng kết nối nếu **60 giây** không nhận được byte nào từ client (gửi `EVT_KICKED` `timeout` trước).
- **Giới hạn đã biết:** client **không chờ và không kiểm tra `PONG`**. Server bị treo, hoặc đường mạng đứt mà TCP chưa báo lỗi, thì client không tự phát hiện: nó tiếp tục gửi `PING`, các request hết hạn sau 10 giây, và chỉ nối lại khi socket báo lỗi hoặc bị đóng. Trong log client thấy các dòng `gửi PING` không có `nhận PONG` theo sau.
- Khi server đóng một kết nối đã xác thực, server đẩy `EVT_USER_OFFLINE` cho các bạn bè đang online và `EVT_PEER_DISCONNECTED` cho những ai đang mở chat 1-1 với user đó (chưa `CHAT_CLOSE`; **kể cả người chưa kết bạn**, họ không nhận `EVT_USER_OFFLINE`). Thành viên nhóm không có event online/offline: giao diện hỏi lại `ONLINE_LIST`.

### 4.6 Kết nối lại phía client

`netchat-core` tự kết nối lại khi mất kết nối:

1. Báo `STATUS reconnecting` lên giao diện.
2. Thử lại theo **backoff mũ có jitter**: 0.5 s, 1 s, 2 s... tối đa 5 s, cộng ngẫu nhiên ±20 %.
3. Kết nối được thì gửi `HELLO`, rồi `RESUME` với `token` đã được main đưa cho lõi (`set_session`). Lõi dựng `RESUME` bằng `snprintf` (token là hex nên không cần escape).
4. Thành công báo `restored`, sau đó `open`. Không khôi phục được thì báo `closed` kèm `reason` (bảng dưới) để giao diện về màn đăng nhập.

| `STATUS` | `reason` | Ý nghĩa | Lõi nối lại? |
|---|---|---|---|
| `connecting` | — | đang mở kết nối + `HELLO` | — |
| `open` | — | kết nối sẵn sàng | — |
| `reconnecting` | — | mất kết nối, đang thử lại | có, tối đa 60 s |
| `restored` | — | `RESUME` thành công (ngay sau đó là `open`) | — |
| `closed` | `client_closed` | giao diện yêu cầu đóng (lệnh `close`) | không |
| `closed` | `connect_failed` | lần kết nối đầu không được (server chưa chạy, không trả lời `HELLO`...) | không |
| `closed` | `connection_lost` | mất kết nối khi chưa có `token` (chưa đăng nhập) | không |
| `closed` | `token_invalid` | `RESUME` bị `ERR_TOKEN_INVALID` (1003) | không |
| `closed` | `resume_timeout` | quá 60 s không khôi phục được | không |
| `closed` | `kicked` | nhận `EVT_KICKED` `login_elsewhere`: lõi chuyển event lên main rồi đóng, **không** thử lại để khỏi giành lại tài khoản | không |
| `closed` | `logout` | `LOGOUT_RES` ok rồi server đóng | không |

`EVT_KICKED` với `timeout` hoặc `server_shutdown` thì lõi vẫn thử lại như mất kết nối thường. Main thêm hai lý do khi chính lõi không chạy được: `core_missing` (thiếu `wsl.exe` hoặc file lõi) và `core_exit` (lõi thoát bất ngờ).

Token chỉ nằm trong bộ nhớ của main và lõi. Tải lại renderer không làm đứt kết nối TCP.

---

## 5. Danh sách message

Ký hiệu: **C→S** request của client, **S→C** response hoặc event. Mọi request đều có response `<TYPE>_RES` với `ok`/`error`; các bảng chỉ liệt kê `data` của request và `data` khi thành công. Chỗ ghi `{}` nghĩa là không có gì trả về: server **bỏ hẳn** trường `data` (mục 3.2), client không được giả định `data` luôn có.

### 5.1 Tài khoản

| Type | Cần đăng nhập | `data` request | `data` response (ok) |
|---|---|---|---|
| `REGISTER` | không | `username` (3–20 ký tự `a-z 0-9 _`), `password` (6–64 ký tự), `display_name` (1–30 ký tự) | `{}` |
| `LOGIN` | không | `username`, `password` | `token`, `username`, `display_name` |
| `RESUME` | không | `token` | `username`, `display_name` |
| `LOGOUT` | có | — | `{}` (sau đó server đóng kết nối) |
| `CHANGE_PASSWORD` | có | `old_password`, `new_password` | `{}` |
| `UPDATE_PROFILE` | có | `display_name` | `display_name` |

`CHANGE_PASSWORD`: sai `old_password` thì `ERR_WRONG_PASSWORD` (1002); `new_password` ngoài 6–64 ký tự thì `ERR_BAD_REQUEST`. `UPDATE_PROFILE`: `display_name` 1–30 ký tự; bạn bè thấy tên mới ở lần `FRIEND_LIST` kế tiếp (không có event).

Mật khẩu nằm trong payload nên đi trên dây ở dạng đã mã hóa (mục 8). Server **băm SHA-256 + salt ngẫu nhiên theo từng user** trước khi lưu, không bao giờ lưu mật khẩu thô.

### 5.2 Hiện diện (presence)

| Type | `data` request | `data` response (ok) |
|---|---|---|
| `ONLINE_LIST` | — | `users`: mảng `{ "username", "display_name" }` của mọi user đang online |
| `USER_SEARCH` | `query` (chuỗi 0–30 ký tự, mặc định rỗng), `limit` (1–50, mặc định 20), `offset` (≥ 0, mặc định 0); cả ba tùy chọn | `users`: mảng `{ "username", "display_name", "online", "relation" }`; `total`: số user khớp (không tính phân trang) |

`USER_SEARCH` tìm trong **mọi user đã đăng ký**, kể cả đang offline (khác `ONLINE_LIST`, vốn chỉ dựng từ bảng kết nối trong bộ nhớ). Khớp khi `username` hoặc `display_name` chứa `query`, không phân biệt hoa thường (`query` rỗng = khớp hết); `%`, `_`, `\` trong `query` chỉ là ký tự thường. Không bao giờ trả chính người gọi. `relation` là quan hệ của người gọi với user đó: `none`, `friend`, `pending_out` (người gọi đã mời, chờ trả lời), `pending_in` (user đó đã mời người gọi). Thứ tự: `username` trùng hẳn `query`, rồi `username` bắt đầu bằng `query`, rồi theo `username` tăng dần (so theo mã ký tự). `offset` vượt quá `total` thì `users` rỗng nhưng `total` vẫn đúng. `query` không phải chuỗi hoặc quá 30 ký tự, `limit` hoặc `offset` sai kiểu / ngoài khoảng thì `ERR_BAD_REQUEST`.

| Event | Khi nào | `data` |
|---|---|---|
| `EVT_USER_ONLINE` | một **bạn bè** đăng nhập | `username` |
| `EVT_USER_OFFLINE` | một **bạn bè** ngắt kết nối | `username` |

### 5.3 Bạn bè

| Type | `data` request | `data` response (ok) |
|---|---|---|
| `FRIEND_REQUEST` | `to` (username) | `{}` |
| `FRIEND_ACCEPT` | `from` (username đã gửi lời mời) | `{}` |
| `FRIEND_REJECT` | `from` | `{}` |
| `FRIEND_REMOVE` | `username` | `{}` |
| `FRIEND_LIST` | — | `friends`: mảng `{ "username", "display_name", "online" }`; `pending_in`: mảng username đã mời mình; `pending_out`: mảng username mình đã mời |

| Event | Gửi cho | `data` |
|---|---|---|
| `EVT_FRIEND_REQUEST` | người nhận lời mời | `from`, `display_name` |
| `EVT_FRIEND_ACCEPTED` | người đã mời | `username`, `display_name` |
| `EVT_FRIEND_REJECTED` | người đã mời | `username` |
| `EVT_FRIEND_REMOVED` | người bị hủy kết bạn | `username` |

Quy tắc: không tự kết bạn với chính mình (`ERR_BAD_REQUEST`); đã là bạn hoặc đã có lời mời đang chờ (kể cả chiều ngược lại) thì `ERR_ALREADY_EXISTS` (6); lời mời gửi lúc người kia offline vẫn được lưu và hiện trong `pending_in` khi họ đăng nhập. `FRIEND_REJECT` đánh dấu lời mời là đã từ chối (không còn trong `pending_in`/`pending_out`); sau đó mời lại được. `EVT_FRIEND_ACCEPTED` không kèm trạng thái online, nên client lấy trạng thái bạn mới bằng `FRIEND_LIST`.

### 5.4 Chat 1-1

Nhắn được cho **mọi người dùng**, kể cả người chưa kết bạn (giao diện đánh dấu "Chưa kết bạn"). Thứ tự kiểm tra của `MSG_SEND`: nhắn cho chính mình hoặc thiếu/sai kiểu `text` (`ERR_BAD_REQUEST`) → `text` quá 4000 byte (`ERR_TOO_LARGE`) → `text` rỗng hoặc UTF-8 sai (`ERR_BAD_REQUEST`) → người nhận không tồn tại (`ERR_NOT_FOUND`). `CHAT_OPEN` kiểm tra tương tự (chính mình `ERR_BAD_REQUEST`, không tồn tại `ERR_NOT_FOUND`).

| Type | `data` request | `data` response (ok) |
|---|---|---|
| `MSG_SEND` | `to` (username), `text` | `msg_id`, `ts`, `delivered` (`true` nếu người nhận đang online và đã được đẩy tin; `false` nếu đã lưu offline) |
| `CHAT_OPEN` | `with` (username) | `history`: tối đa 50 tin gần nhất `{ "msg_id","from","text","ts" }`, tăng dần theo thời gian |
| `CHAT_CLOSE` | `with` | `{}` |

`CHAT_OPEN` dùng khi người dùng chuyển sang một cuộc trò chuyện khác; `CHAT_CLOSE` là yêu cầu **dừng cuộc trò chuyện** và luôn trả `ok` (không kiểm tra `with` có phải bạn không). Nếu bên kia đang mở chat với mình thì họ nhận `EVT_CHAT_CLOSED` và cuộc trò chuyện coi như dừng ở **cả hai phía** (server xóa trạng thái "đang chat" của họ): `CHAT_CLOSE` lặp lại không báo lại, và sau đó một bên rớt mạng thì bên kia không nhận `EVT_PEER_DISCONNECTED`. Bên kia không mở chat với mình thì không có event nào.

| Event | Gửi cho | `data` |
|---|---|---|
| `EVT_MSG` | người nhận | `msg_id`, `from`, `text`, `ts` |
| `EVT_CHAT_CLOSED` | bên còn lại, khi một bên gửi `CHAT_CLOSE` | `username` |
| `EVT_PEER_DISCONNECTED` | bên còn lại đang mở chat với người rớt (bạn bè hoặc không), khi một bên ngắt kết nối hoặc rớt mạng | `username` |

### 5.5 Nhóm chat

Chỉ **thành viên** mới gửi tin/xem được nhóm; không phải thành viên trả `ERR_NOT_MEMBER` (5). Người tạo nhóm là `owner`.

| Type | Ai được gọi | `data` request | `data` response (ok) |
|---|---|---|---|
| `GROUP_CREATE` | mọi user | `name` (1–40 ký tự) | `group_id` |
| `GROUP_INVITE` | thành viên | `group_id`, `username` (phải là bạn của người mời) | `{}` |
| `GROUP_ACCEPT` | người được mời | `group_id` | `members` |
| `GROUP_DECLINE` | người được mời | `group_id` | `{}` |
| `GROUP_KICK` | **owner** | `group_id`, `username` | `{}` |
| `GROUP_LEAVE` | thành viên | `group_id` | `{}` |
| `GROUP_LIST` | mọi user | — | `groups`: mảng `{ "group_id","name","owner" }`; `invites`: mảng `{ "group_id","name","from" }` |
| `GROUP_MEMBERS` | thành viên | `group_id` | `members`: mảng `{ "username","display_name","online" }` |
| `GROUP_MSG_SEND` | thành viên | `group_id`, `text` | `msg_id`, `ts` |
| `GROUP_HISTORY` | thành viên | `group_id` | `history`: tối đa 50 tin gần nhất `{ "msg_id","from","text","ts" }` |

Nếu `owner` rời nhóm thì quyền owner chuyển cho thành viên vào nhóm sớm nhất; nhóm hết người thì bị xóa. Chuyển owner **không** có event; client thấy owner mới ở `GROUP_LIST` kế tiếp.

Mã lỗi cụ thể của từng lệnh:

| Lệnh | Điều kiện | Lỗi |
|---|---|---|
| mọi lệnh cần là thành viên | nhóm không tồn tại, hoặc người gọi chưa vào / đã bị đuổi / mới được mời | `ERR_NOT_MEMBER` |
| `GROUP_INVITE` | `username` không tồn tại | `ERR_NOT_FOUND` |
| `GROUP_INVITE` | `username` không phải bạn của người mời | `ERR_NOT_FRIENDS` |
| `GROUP_INVITE` | nhóm đã đủ 100 người (tính cả người đang được mời); kiểm tra trước điều kiện dưới | `ERR_TOO_LARGE` |
| `GROUP_INVITE` | đã là thành viên hoặc đã được mời | `ERR_ALREADY_EXISTS` |
| `GROUP_ACCEPT`, `GROUP_DECLINE` | không có lời mời vào nhóm này | `ERR_NOT_FOUND` |
| `GROUP_KICK` | không phải owner | `ERR_PERMISSION` |
| `GROUP_KICK` | `username` là chính mình (owner dùng `GROUP_LEAVE`) | `ERR_BAD_REQUEST` |
| `GROUP_KICK` | `username` không phải thành viên đang hoạt động | `ERR_NOT_FOUND` |
| `GROUP_MSG_SEND` | `text` quá 4000 byte / rỗng (chỉ xét sau khi đã qua kiểm tra thành viên) | `ERR_TOO_LARGE` / `ERR_BAD_REQUEST` |

`GROUP_DECLINE` không có event cho người mời. Người bị mời lại sau khi từ chối được mời bình thường.

| Event | Gửi cho | `data` |
|---|---|---|
| `EVT_GROUP_INVITE` | người được mời | `group_id`, `name`, `from` |
| `EVT_GROUP_JOINED` | các thành viên hiện có | `group_id`, `username` |
| `EVT_GROUP_LEFT` | các thành viên còn lại | `group_id`, `username` |
| `EVT_GROUP_KICKED` | người bị đuổi (các thành viên còn lại nhận `EVT_GROUP_LEFT`) | `group_id` |
| `EVT_GROUP_MSG` | mọi thành viên **trừ người gửi** | `group_id`, `msg_id`, `from`, `text`, `ts` |

### 5.6 Tin nhắn offline

- Khi `MSG_SEND`/`GROUP_MSG_SEND` mà người nhận **không có kết nối**, server lưu tin vào DB với trạng thái chưa giao.
- Ngay sau khi `LOGIN`/`RESUME` thành công, server đẩy các tin chưa giao bằng một event:

```json
{ "type": "EVT_OFFLINE_MSGS", "data": { "messages": [
  { "kind": "direct", "msg_id": 40, "from": "binh", "text": "alo", "ts": 1761410000000 },
  { "kind": "group",  "msg_id": 41, "group_id": 3, "from": "chi", "text": "họp nhé", "ts": 1761410100000 }
] } }
```

- Mỗi batch tối đa 100 tin, sắp theo `msg_id` tăng dần, và tổng JSON không quá khoảng 60000 byte để vừa một khung (mục 7). Tin dài khiến batch ngắn hơn 100 tin; phần còn lại nằm ở batch kế (đẩy sau `OFFLINE_ACK`), thứ tự và mốc `msg_id` vẫn liên tục.
- Client xử lý xong thì gửi `OFFLINE_ACK`:

| Type | `data` request | `data` response (ok) |
|---|---|---|
| `OFFLINE_ACK` | `up_to_msg_id` (số lớn nhất client đã nhận trong batch) | `{}` |

- Server đánh dấu đã giao các tin **của riêng người này** có `msg_id` ≤ mốc trong batch vừa gửi (`up_to_msg_id` lớn hơn msg_id cuối của batch thì bị cắt về msg_id đó; số âm là `ERR_BAD_REQUEST`), rồi đẩy tiếp batch kế **chỉ khi còn tin** (batch ngay sau `LOGIN`/`RESUME` luôn được đẩy, kể cả rỗng).
- Tin nhóm chỉ được đẩy cho người còn là thành viên của nhóm lúc đó. Tin gửi khi kết nối của người nhận đang đóng dở (vừa bị đá, vừa `LOGOUT`) được tính là offline (`delivered: false`).
- Client rớt trước khi gửi ACK thì tin vẫn chưa giao và được gửi lại ở lần đăng nhập sau (giao ít nhất một lần; client khử trùng theo `msg_id`).

### 5.7 Hệ thống

| Type | Hướng | Ghi chú |
|---|---|---|
| `HELLO` | C→S | Mục 4.2 |
| `PING` | C→S | `data` không bắt buộc |
| `PONG` | phản hồi của `PING` | giữ nguyên `id` |
| `EVT_KICKED` | S→C | `data.reason`: `login_elsewhere` \| `timeout` \| `server_shutdown`. Lỗi khung thì server gửi `ERROR_RES` (`ERR_PROTOCOL`) rồi đóng, không dùng `EVT_KICKED`. |

---

## 6. Mã lỗi

| Code | Tên | Ý nghĩa |
|---|---|---|
| 1 | `ERR_BAD_REQUEST` | JSON hỏng, thiếu trường, sai kiểu, giá trị ngoài phạm vi, `type` không biết |
| 2 | `ERR_NOT_AUTHENTICATED` | Chưa đăng nhập mà gửi lệnh cần đăng nhập |
| 3 | `ERR_PERMISSION` | Không đủ quyền (ví dụ không phải owner mà `GROUP_KICK`) |
| 4 | `ERR_NOT_FRIENDS` | Mời nhóm cho người không phải bạn bè |
| 5 | `ERR_NOT_MEMBER` | Không phải thành viên nhóm |
| 6 | `ERR_ALREADY_EXISTS` | Trùng: username đã dùng, đã là bạn, đã là thành viên, đã gửi lời mời |
| 7 | `ERR_NOT_FOUND` | Không có user/nhóm/lời mời tương ứng |
| 8 | `ERR_TOO_LARGE` | Vượt giới hạn kích thước (mục 7) |
| 9 | `ERR_RATE_LIMIT` | Gửi quá nhanh |
| 10 | `ERR_PROTOCOL` | Lỗi khung; sau lỗi này kết nối bị đóng |
| 11 | `ERR_INTERNAL` | Lỗi phía server (DB, hết bộ nhớ...) |
| 1001 | `ERR_USER_NOT_FOUND` | `LOGIN` với username không tồn tại |
| 1002 | `ERR_WRONG_PASSWORD` | Sai mật khẩu |
| 1003 | `ERR_TOKEN_INVALID` | `RESUME` với token sai hoặc đã hết hạn |

Mã **1–99** là lỗi chung, mã **1000+** là lỗi riêng của nhóm tài khoản. `message` là chuỗi cho người đọc; client dựa vào `code`.

---

## 7. Giới hạn

| Mục | Giá trị |
|---|---|
| Kích thước payload tối đa | 65536 byte (mọi request, response và event; server không chia nhỏ một message qua nhiều khung) |
| Header khung | 12 byte |
| `text` tối đa | 4000 byte |
| Tệp / ảnh | không hỗ trợ; hệ thống chỉ chuyển văn bản |
| Thời gian chờ đăng nhập | 30 giây |
| Thời gian không hoạt động tối đa | 60 giây |
| Thời gian giữ phiên sau khi rớt | 60 giây |
| Tốc độ gửi tối đa mỗi kết nối | 20 message/giây (vượt thì `ERR_RATE_LIMIT`); `NETCHAT_RATE_LIMIT=<n>` đổi giá trị, `0` là không giới hạn |
| Hàng đợi gửi tối đa mỗi kết nối | 1 MB; vượt thì server đóng kết nối (client đọc quá chậm) |
| Số thành viên tối đa một nhóm | 100 |
| Số tin trong `history` | 50 |
| Số tin trong một batch `EVT_OFFLINE_MSGS` | 100, và tổng JSON ≤ khoảng 60000 byte (server tự cắt, mục 5.6) |

Hệ quả của giới hạn 65536 byte: phản hồi `CHAT_OPEN` / `GROUP_HISTORY` chứa 50 tin; nếu các tin đó dài tới mức JSON vượt 65536 byte (ví dụ 50 tin gần 4000 byte) thì server **không gửi được** phản hồi này (log ghi `không gửi được message len=... !!`) và request không nhận được `_RES`. Giới hạn này được chấp nhận vì tin nhắn thông thường ngắn; request đó hết hạn ở client sau 10 giây. `EVT_OFFLINE_MSGS` đã được server cắt theo dung lượng nên không gặp tình trạng này.

---

## 8. Mã hóa đường truyền (Caesar)

Khi `HELLO_RES.enc = "caesar"`, **toàn bộ payload** (không phải header) được dịch từng byte:

```c
void cipher_encode(uint8_t *p, size_t n) { for (size_t i = 0; i < n; i++) p[i] = (uint8_t)(p[i] + NETCHAT_CAESAR_KEY); }
void cipher_decode(uint8_t *p, size_t n) { for (size_t i = 0; i < n; i++) p[i] = (uint8_t)(p[i] - NETCHAT_CAESAR_KEY); }
```

- `NETCHAT_CAESAR_KEY` là hằng số cố định (3), định nghĩa một lần trong `common/cipher.h`; client và server cùng include. Không cấu hình, không trao đổi khóa.
- Dịch theo **byte** nên chạy đúng với tiếng Việt UTF-8 và mọi ký tự JSON; độ dài payload không đổi, nên `length` và giới hạn 65536 không bị ảnh hưởng.
- Mã hóa và giải mã **tại chỗ**, không cấp phát thêm bộ nhớ.
- Vị trí gọi:
  - **Nhận**: ngay sau khi `frame_decoder_next` trả `FRAME_OK`, giải mã trong buffer của decoder (dấu `\0` kết thúc nằm sau payload nên không bị đổi; cJSON đọc trực tiếp được).
  - **Gửi**: ngay sau khi `frame_encode` đã chép payload vào hàng đợi gửi, mã hóa phần sau header.
- Tầng nghiệp vụ (`msg`, handler, giao diện) không biết mã hóa tồn tại.
- Mật khẩu đi trong payload nên được che theo cùng cách; việc lưu trữ vẫn dùng SHA-256 + salt ở server.
- Caesar là phép che dữ liệu đơn giản, **không phải bảo mật**: người nghe được đường truyền có thể thử 255 khóa trong thời gian rất ngắn. Phép mã hóa nằm trong hai hàm trên nên thay được bằng thuật toán khác (tên khác trong `HELLO.enc`) mà không đổi gì ở nơi khác.
- Test: mã hóa rồi giải mã trả đúng bản gốc với mọi giá trị byte, chuỗi rỗng, tiếng Việt, payload 65536 byte.

---

## 9. Log khung (đối chiếu client – server)

Mục đích: biết **khung nào đã gửi mà bên kia không nhận được**. Hai bên ghi log cùng một định dạng; so hai file với nhau (`tools/audit/merge.py`) là thấy khung mất. Không cần mô phỏng mất gói hay đọc thông số kernel: chỉ dùng `seq`/`ack` đã có trong khung (mục 2).

### 9.1 Khung "mất" xảy ra ở đâu

Trong một kết nối TCP, dữ liệu đến đủ và đúng thứ tự. Khung chỉ mất khi nó bị bỏ **trước khi tới socket** hoặc **kết nối đứt khi khung còn đang bay**:

| Tình huống | Ai thấy | Dòng log |
|---|---|---|
| Khung được gửi mà không tới (ứng dụng bỏ, lỗi) | Bên nhận, ngay khi khung kế tiếp tới: `seq` nhảy cóc | `GAP` |
| Khung ở **cuối luồng** (không có khung nào sau nó) | Chỉ lộ khi so hai file: có `TX` mà bên kia không có `RX` | `merge.py` in `LOST` |
| Khung bị nhận lại | Bên nhận | `DUP` (bỏ khung) |
| Gửi vào kết nối đã/đang đóng, khung bị bỏ | Bên gửi | `DROP` |
| Hàng đợi gửi vượt 1 MB, server đóng kết nối | Server | `QUEUE_FULL` |
| Kết nối đóng khi còn khung chưa gửi hoặc chưa tới | Cả hai bên | `CLOSE` (kèm `tx_seq`, `rx_seq`, `unsent_bytes`) |

### 9.2 Định dạng một dòng

```
<YYYY-MM-DD HH:MM:SS.mmm> conn=<n> <nội dung> [!!]
```

- `conn` luôn là `conn_id` do **server** cấp (mục 4.2). Client lấy từ `HELLO_RES` nên ghép được hai file theo `(conn, seq)`. Dòng không thuộc kết nối nào ghi `conn=-`.
- `!!` ở cuối dòng là sự kiện bất thường, lọc bằng `grep '!!$'`.
- Cùng một file còn có các dòng hoạt động (mục 9.6). Nội dung tin nhắn không bao giờ được ghi.

### 9.3 Các dòng

| Dòng | Khi nào | Bên |
|---|---|---|
| `TX seq=5 ack=4 len=89 type=EVT_MSG` | khung vừa được đưa vào hàng đợi gửi (đã có `seq`) | S, C |
| `RX seq=5 ack=4 len=89 type=MSG_SEND` | nhận đủ một khung (đã giải mã để đọc `type`) | S, C |
| `GAP expected=42 got=43 missing=1 !!` | `seq` nhận được lớn hơn `rx_last + 1`; khung vẫn được xử lý | S, C |
| `DUP seq=42 (đã nhận tới 45), bỏ khung !!` | `seq` nhỏ hơn hoặc bằng `rx_last`; bỏ khung | S, C |
| `DROP seq=0 ack=0 len=89 type=EVT_MSG !!` | muốn gửi vào kết nối đang đóng; khung không có `seq` | S, C |
| `QUEUE_FULL pending=... limit=... !!` | hàng đợi gửi vượt 1 MB, đóng kết nối | S |
| `CLOSE tx_seq=130 rx_seq=95 unsent_bytes=178 !!` | tổng kết khi đóng; `!!` nếu còn byte chưa gửi | S, C |

Quy tắc bên nhận (`rx_last` là `seq` khung cuối nhận được):

| Điều kiện | Việc làm |
|---|---|
| `s == rx_last + 1` | Bình thường. |
| `s > rx_last + 1` | Ghi `GAP`; vẫn xử lý khung; đặt `rx_last = s`. |
| `s ≤ rx_last` | Ghi `DUP`; bỏ khung. |

`type` lấy từ payload rõ nếu nó mở đầu bằng `{"type":"...`; không thì ghi `-`. Dòng `TX` ghi **trước** khi mã hóa, dòng `RX` ghi **sau** khi giải mã.

### 9.4 Cấu hình

| Biến môi trường | Ý nghĩa |
|---|---|
| `NETCHAT_LOG` | Đường dẫn file log (nối thêm vào cuối). Server mặc định `server/server.log` (tính từ vị trí file chạy, không phụ thuộc thư mục đang đứng). Lõi client ghi file riêng: main đưa đường dẫn qua `connect.log_file` (mục 10.3), mặc định `client/audit.log`, hoặc `client/audit-<profile>.log` khi chạy với `--profile=<tên>` (mục 10.5). Các dòng cũng được gửi về Electron main bằng khung `0x84 AUDIT`; main in ra terminal mọi dòng trừ `TX`/`RX`/`DROP`. |

Log luôn bật, mỗi dòng ghi ra file ngay. Dòng hoạt động thường (và `GAP`, `DUP`, `QUEUE_FULL`, `CLOSE`) vẫn in thêm ra stderr; dòng `TX`/`RX`/`DROP` chỉ vào file. Mã ghi log nằm ở `common/framelog.c`, dùng chung cho server và lõi client để hai bên cùng một định dạng.

### 9.5 Đối chiếu hai file

```
python3 tools/audit/merge.py server.log client.log
```

Với mỗi `conn` có ở cả hai file: khung `TX` của server không có `RX` cùng `seq` ở client thì in `LOST S->C conn=17 seq=42 type=EVT_MSG`, và ngược lại `LOST C->S`. Sau đó in mọi dòng `!!` của cả hai bên theo thời gian. Thoát với mã 1 nếu có khung mất. Khung được ghép theo `(conn, seq)`, không theo giờ, nên hai máy khác nhau vẫn so được (chép file log của client sang máy có repo); thứ tự in các dòng `!!` thì theo đồng hồ từng máy. Xóa log cũ trước mỗi lần chạy server, vì `conn_id` bắt đầu lại từ 1.

Ví dụ khi server gửi `seq=42` mà client không nhận:

```
LOST S->C conn=17 seq=42 type=EVT_MSG
2026-11-07 17:42:10.121 conn=17 GAP expected=42 got=43 missing=1 !!
```

Khung mất ở cuối luồng chỉ có dòng `LOST` (không có khung sau để lộ `GAP`). Khi kết nối đứt giữa chừng, so `tx_seq` của một bên với `rx_seq` của bên kia trong hai dòng `CLOSE`: chênh lệch là số khung không tới.

### 9.6 Dòng hoạt động của server và client

Ngoài dòng khung (mục 9.3), mỗi việc được ghi một dòng. Không bao giờ ghi mật khẩu, token hay nội dung tin. Giao diện không hiển thị log.

- **Server:** `net_log` ghi ra terminal (stderr) và `server.log`.
- **Client:** lõi ghi các dòng về kết nối; `client/electron/activity-log.cjs` mô tả mỗi request đã có kết quả, mỗi `EVT_*` và thay đổi trạng thái. Main gửi dòng đó cho lõi (`CTRL log`), lõi thêm thời gian và `conn=<n>`, ghi vào `audit-<profile>.log` rồi trả về bằng `AUDIT` để main in ra terminal Electron. Lõi chưa chạy thì main in thẳng. Sau phần `conn=<n>`, dòng của client bắt đầu bằng `<username>: ` khi đã đăng nhập.

**Request.** Cột server và client là phần đầu của dòng (bỏ thời gian, `conn=<n>` và tên người dùng ở client).

| Chức năng | Request | Dòng ở server | Dòng ở client |
|---|---|---|---|
| Đăng ký | `REGISTER` | `đăng ký user=` | `đăng ký user=` |
| Đăng nhập | `LOGIN` | `đăng nhập user=`; đăng nhập nơi thứ hai thêm `bị đá: user=` | `đăng nhập user=`; phía bị đá: `bị đá:` |
| Khôi phục phiên | `RESUME` | `RESUME user=` | `RESUME thành công` / `RESUME bị từ chối` / `RESUME thất bại` (lõi) |
| Đăng xuất, tắt app | `LOGOUT` | `đăng xuất user=`, rồi `ngắt kết nối user=... (đã đăng xuất)` | `đăng xuất`; tắt app: `client tự đóng kết nối: gửi LOGOUT` (lõi) |
| Đổi mật khẩu / tên | `CHANGE_PASSWORD`, `UPDATE_PROFILE` | `đổi mật khẩu user=`, `đổi tên hiển thị user=` | `đổi mật khẩu`, `đổi tên hiển thị` |
| Người đang online | `ONLINE_LIST` | `xem người đang online user=` (chỉ khi danh sách đổi) | `người đang online:` (chỉ khi danh sách đổi) |
| Tìm người dùng | `USER_SEARCH` | `tìm người dùng user=` | `tìm người dùng` |
| Danh sách bạn và trạng thái | `FRIEND_LIST` | `xem danh sách bạn bè user=` | `xem danh sách bạn bè` |
| Kết bạn | `FRIEND_REQUEST` | `kết bạn: A mời B` | `mời kết bạn` |
| Chấp nhận / từ chối | `FRIEND_ACCEPT`, `FRIEND_REJECT` | `kết bạn: B chấp nhận\|từ chối lời mời của A` | `chấp nhận kết bạn`, `từ chối kết bạn` |
| Hủy kết bạn | `FRIEND_REMOVE` | `hủy kết bạn:` | `hủy kết bạn` |
| Tin 1-1 | `MSG_SEND` | `tin nhắn A -> B msg_id= (đã giao)\|(lưu offline)` | `gửi tin nhắn` |
| Mở / dừng chat | `CHAT_OPEN`, `CHAT_CLOSE` | `mở chat:`, `dừng chat:` | `mở chat`, `dừng chat` |
| Tin offline | (tự đẩy), `OFFLINE_ACK` | `gửi tin offline user=`, `OFFLINE_ACK user=` | `nhận tin offline`, `xác nhận đã nhận tin offline` |
| Tạo nhóm | `GROUP_CREATE` | `tạo nhóm group_id=` | `tạo nhóm` |
| Thêm vào nhóm | `GROUP_INVITE`, `GROUP_ACCEPT`, `GROUP_DECLINE` | `mời vào nhóm`, `vào nhóm`, `từ chối lời mời nhóm` | như server |
| Xóa khỏi nhóm | `GROUP_KICK` | `đuổi khỏi nhóm group_id=` | `đuổi khỏi nhóm` |
| Rời nhóm | `GROUP_LEAVE` | `rời nhóm group_id=`; owner rời thêm `chuyển chủ nhóm` hoặc `xóa nhóm` | `rời nhóm` |
| Xem nhóm | `GROUP_LIST`, `GROUP_MEMBERS`, `GROUP_HISTORY` | `xem danh sách nhóm`, `xem thành viên nhóm`, `xem lịch sử nhóm` | như server |
| Tin nhóm | `GROUP_MSG_SEND` | `tin nhóm group_id=` | `gửi tin nhóm` |
| Mọi request thất bại | bất kỳ | `thất bại: <TYPE> user= mã=<code> (<message>)` | `<việc> -> thất bại: <message> (mã <code>)` |

**Kết nối, `PING`, timeout.**

| Việc | Dòng ở server | Dòng ở client |
|---|---|---|
| Mở kết nối, chọn mã hóa | `kết nối mới từ <ip:port>`, `HELLO enc= ping_ms=` | `kết nối tới <host:port>, HELLO enc= ping_ms=`; lỗi: `không kết nối được`, `HELLO với ... thất bại` |
| Heartbeat | `nhận PING, trả PONG` | `gửi PING (rảnh ... ms)`, `nhận PONG sau ... ms` |
| Im lặng quá 60 s | `không nhận được dữ liệu quá hạn (... giây), đóng kết nối` | `server đóng kết nối do im lặng quá hạn` |
| Chưa đăng nhập quá 30 s | `quá hạn chờ đăng nhập (30 giây), đóng kết nối` | như trên |
| Mất kết nối | `client đóng kết nối` hoặc `recv lỗi`, `CLOSE tx_seq= rx_seq=`, `ngắt kết nối user=..., giữ phiên 60s` | `kết nối TCP đã đóng` hoặc `recv lỗi`, `CLOSE`, `mất kết nối, đang nối lại` |
| Nối lại | `kết nối mới từ`, `RESUME user=` | `nối lại lần N`, `RESUME thành công`, `đã khôi phục phiên`; hết 60 s: `bỏ cuộc` |
| Sai khung / JSON hỏng / lệnh lạ | `lỗi giao thức (framing)`, `payload không phải JSON object hợp lệ`, `type không biết` | `lỗi khung nhận` |
| Lỗi database | `mất kết nối PostgreSQL`, `nối lại PostgreSQL thất bại`, `lỗi SQL`, và `thất bại: ... mã=11` | `... (mã 11)` |

**Event.** Server không ghi dòng riêng cho event đẩy đi: kiểm chứng bằng dòng `TX ... type=EVT_...` trong `server.log`. Client ghi một dòng cho mỗi event nhận được (trừ batch tin offline rỗng), và có dòng `RX ... type=EVT_...` trong `audit-<profile>.log`.

---

## 10. Lõi mạng C `netchat-core` và Electron

### 10.1 Chức năng của lõi

Lõi là một chương trình C độc lập, được Electron main khởi chạy. Nó thực hiện:

- `connect` tới server (`TCP_NODELAY`, `SO_KEEPALIVE`), `HELLO`, bật mã hóa.
- Đóng khung (gộp header + payload vào một buffer, một `send()`), lặp `send()` khi gửi thiếu; ghép khung khi nhận (dùng chính `frame_decoder` của server).
- Gán `seq`, điền `ack`, kiểm tra `seq` của khung nhận và ghi log khung (mục 9).
- `PING` theo `ping_ms`, kết nối lại + `RESUME` (mục 4.6), ghi log khung và log hoạt động (mục 9).
- Dùng cJSON (có sẵn trong repo) để đọc `type`/`id` và `HELLO_RES`; mọi message khác được chuyển nguyên văn.

Hai thread blocking: **RX** (chờ lệnh `connect`, mở kết nối + `HELLO`; rồi `recv` → ghép khung → giải mã → ghi ra stdout; khi mất kết nối thì chính thread này nối lại + `RESUME`) và **TX** (đọc stdin → mã hóa → đóng khung → `send`; cũng chạy bộ đếm giờ `PING` bằng `poll` stdin có timeout). Một mutex bảo vệ trạng thái kết nối (TX chỉ gửi khi trạng thái là `open`, nên RX không đóng fd giữa lúc TX đang gửi) và một mutex riêng cho stdout. `PING` mặc định đề nghị 5000 ms (`NETCHAT_PING_MS` hoặc `connect.ping_ms` để đổi; server chọn giá trị cuối).

### 10.2 Cấu trúc mã nguồn

Mỗi file một việc. File `.css` đi kèm component cùng tên (chỉ chứa style của component đó) nên không liệt kê riêng. Thư mục sinh ra khi build (`server/build*/`, `client/native/build*/`, `client/dist/`, `client/node_modules/`) cũng không liệt kê.

```
net-chat/
├─ README.md                    cài đặt, chạy một máy hoặc nhiều máy, xem log
├─ chuc-nang.md                 hệ thống làm gì và mỗi chức năng được thực hiện ra sao 
├─ protocol-v2.md               tài liệu này: khung, mã hóa, message, phiên, log, lõi mạng, server
├─ schema.sql                   schema PostgreSQL; server hiện dùng users, sessions, friend_requests, friendships,
│                               conversations, conversation_members, messages, message_receipts
├─ docker-compose.yml           PostgreSQL 17 (container netchat-db), tự nạp schema.sql lần đầu
├─ docs/bao-cao.html            báo cáo tiến độ
│
├─ common/                      mã C dùng chung cho server và lõi client (hai bên luôn khớp nhau)
│  ├─ frame.c / frame.h         khung 12 byte [length][seq][ack]: frame_encode, frame_decoder (ghép khung từ luồng TCP)
│  ├─ cipher.c / cipher.h       mã hóa Caesar (khóa cố định NETCHAT_CAESAR_KEY), mã/giải mã tại chỗ
│  └─ framelog.c / framelog.h   ghi log khung ra file (mục 9); framelog_set_sink cho lõi đẩy dòng log về Electron main
│
├─ server/                      Server C (Linux/WSL): `make` → build/netchat-server
│  ├─ Makefile                  build, `make test` (unit + tích hợp), `make asan`
│  ├─ include/
│  │  ├─ net.h                  API tầng mạng: net_server_create/run, net_send, net_close_*, net_log, rate limit
│  │  ├─ msg.h                  mã lỗi, bảng type (X-macro, kèm yêu cầu đăng nhập), parse request, builder JSON (jb_*), dispatch
│  │  ├─ store.h                API lưu trữ (user, token, bạn bè, tin nhắn, nhóm, tin offline) và kiểu store_user_t
│  │  ├─ auth.h                 auth_normalize_username, auth_conn_user, auth_init
│  │  ├─ chat.h                 chat_init, sự kiện presence, và các helper handler dùng chung với group.c
│  │  └─ group.h                group_init
│  ├─ src/
│  │  ├─ server.c               main: đọc NETCHAT_DB / NETCHAT_LOG, nối net với msg, đăng ký handler, bắt SIGINT/SIGTERM
│  │  ├─ net.c                  epoll một thread: accept, đọc/ghi từng phần, hàng đợi gửi, seq/ack, mã hóa, timeout, dọn kết nối
│  │  ├─ msg.c                  parse JSON, bảng type → handler, kiểm tra đăng nhập, rate limit, dựng response/event, HELLO, PING
│  │  ├─ auth.c                 REGISTER, LOGIN, RESUME, LOGOUT, CHANGE_PASSWORD, UPDATE_PROFILE; đá đăng nhập trùng; giữ phiên 60 giây khi rớt
│  │  ├─ chat.c                 ONLINE_LIST, USER_SEARCH, FRIEND_*, MSG_SEND, CHAT_OPEN/CLOSE, OFFLINE_ACK; EVT_USER_ONLINE/OFFLINE, EVT_OFFLINE_MSGS
│  │  ├─ group.c                GROUP_* (tạo, mời, vào, từ chối, đuổi, rời, danh sách, thành viên, tin nhóm, lịch sử)
│  │  ├─ store.c                toàn bộ SQL (libpq, PQexecParams): cache user, băm mật khẩu SHA-256 + salt, token, bạn bè, tin, nhóm; tự nối lại DB
│  │  └─ client.c               netchat-client: client dòng lệnh để thử tay, không thuộc ứng dụng
│  ├─ cJSON/                    thư viện JSON bên thứ ba
│  └─ tests/
│     ├─ test_frame.c           unit test khung 12 byte và Caesar (không socket)
│     ├─ test_msg.c             unit test tầng msg: parse, get_*, builder, build_*
│     ├─ integration.py         test tích hợp qua socket thật (cần DB): mạng, tài khoản, bạn bè, chat, offline, nhóm, timeout
│     └─ demo_chat.py           kịch bản demo hai người dùng, in luồng C→S / S→C để trình bày
│
├─ client/
│  ├─ README.md                 lệnh và cấu trúc phía client
│  ├─ package.json · vite.config.ts · tsconfig.json · .oxlintrc.json · index.html
│  │                            React + Vite + TypeScript (vite.config.ts còn chèn CSP khi build, mục 10.5)
│  ├─ assets/ · public/         ảnh mẫu, favicon, icon SVG
│  │
│  ├─ native/                   lõi mạng C `netchat-core` (Linux/WSL): `make` → build/netchat-core
│  │  ├─ Makefile               build, `make test`, `make asan`
│  │  ├─ src/core.c             main và vòng đời: thread RX (kết nối, HELLO, nhận, nối lại backoff + RESUME) và thread TX
│  │  │                         (đọc stdin, gửi, đếm giờ PING), báo STATUS cho Electron
│  │  ├─ src/conn.c / conn.h    mọi lời gọi socket: connect, send/recv, ghép khung, seq/ack, mã hóa, log khung
│  │  ├─ src/pipe.c / pipe.h    stdin/stdout với Electron main: khung [uint32 length][uint8 kind][body] (mục 10.3)
│  │  └─ tests/                 core_basic_test.py (lõi với server thật và server giả) · resume_test.py (nối lại + RESUME)
│  │
│  ├─ electron/                 tiến trình main của Electron (Node.js, CommonJS)
│  │  ├─ main.cjs               cửa sổ, chạy lõi (qua wsl.exe trên Windows), --profile, đường dẫn log
│  │  ├─ core-link.cjs          pipe với lõi: bảng id → Promise, đệm EVT_* khi chưa có ai nghe, giữ token phiên
│  │  ├─ activity-log.cjs       việc client làm → dòng log (mục 9.6)
│  │  └─ preload.cjs            cầu duy nhất sang giao diện: phơi window.netchat (mục 10.4)
│  │
│  ├─ tests/contract/           test Node (`npm run test:contract`)
│  │  ├─ rules.test.ts          nhánh giả lập theo đúng bảng lỗi và thứ tự kiểm tra của protocol
│  │  └─ list.test.ts           hàm xử lý danh sách của giao diện
│  │
│  └─ src/                      giao diện React
│     ├─ main.tsx               điểm vào, nạp font và style
│     ├─ App.tsx                chọn màn: đăng nhập / khôi phục phiên / chat / bị đá / mất kết nối
│     ├─ pages/
│     │  ├─ AuthPage.tsx        đăng nhập, đăng ký (REGISTER, LOGIN); ngoài Electron thì xác thực giả lập
│     │  ├─ ChatPage.tsx        màn chat chính: Sidebar + ChatView + các hộp thoại (thêm bạn, tạo nhóm, mời, thông tin)
│     │  └─ UserLayout.tsx      trang tài khoản: hồ sơ, danh sách bạn bè, đổi mật khẩu, đăng xuất
│     ├─ hooks/
│     │  ├─ useChatPrototype.ts      state màn chat (hội thoại, bạn bè, nhóm, thông báo); chọn nhánh live hay giả lập
│     │  ├─ useServerChat.ts         nhánh live: bạn bè, online, chat 1-1, tin offline và các EVT_* tương ứng
│     │  ├─ useServerGroups.ts       nhánh live: nhóm (mời, vào, đuổi, rời, tin nhóm, lịch sử)
│     │  ├─ useAccountPrototype.ts   đổi tên hiển thị, đổi mật khẩu
│     │  ├─ useConnectionStatus.ts   STATUS của lõi → trạng thái kết nối; hết phiên, bị đá, mất kết nối
│     │  ├─ ChatContext.ts                 React context cho store màn chat
│     │  ├─ useMockPresence.ts       trình duyệt: giả lập bạn bè lên/xuống mạng (thay EVT_USER_ONLINE/OFFLINE)
│     │  ├─ usePagination.ts · usePagedSearch.ts     phân trang và lọc danh sách trong hộp thoại
│     │  ├─ useUserSearch.ts         tìm người dùng (USER_SEARCH) theo từ khóa
│     │  └─ useToasts.ts             thông báo nổi
│     ├─ lib/
│     │  ├─ netchat.ts          kiểu window.netchat, hasServer(), request/call
│     │  ├─ errors.ts           mã lỗi (mục 6) → câu báo tiếng Việt
│     │  ├─ notice.ts           dòng thông báo trong cuộc trò chuyện
│     │  ├─ format.ts           định dạng giờ/ngày vi-VN
│     │  ├─ list.ts             addUnique, removeBy, matchesQuery
│     │  └─ cx.ts               ghép className
│     ├─ mocks/
│     │  ├─ chat.ts             dữ liệu mẫu cho chế độ trình duyệt (tài khoản demo)
│     │  └─ rules.ts            quy tắc server mà nhánh giả lập phải theo (có test)
│     ├─ types/
│     │  ├─ domain.ts           kiểu của giao diện (camelCase)
│     │  └─ protocol.ts         ErrorCode, Limits, KickReason theo protocol
│     ├─ styles/                tokens.css (biến màu, cỡ chữ) · base.css (reset) · ui.css (primitive dùng chung) · global.css (gom các file trên theo @layer)
│     └─ components/
│        ├─ auth/               LoginForm · RegisterForm · SessionRestoring (đang RESUME bằng token đã lưu)
│        ├─ chat/               ChatView (khung hội thoại) · ChatHeader · MessageList · MessageBubble · MessageInput ·
│        │                      ConversationList · ConversationItem · SearchBar · SystemMessage ·
│        │                      OfflineNotice (báo số tin nhận lúc offline) · PeerStatusBanner (bên kia rớt mạng)
│        ├─ friends/            FriendList · FriendProfile · FriendRequestCard · OnlineList (ONLINE_LIST) · AddFriendDialog (USER_SEARCH) · FriendsShortcut
│        ├─ groups/             GroupInfoPanel (thành viên, mời, đuổi, rời) · GroupInviteCard · GroupInviteActions ·
│        │                      CreateGroupDialog · InviteToGroupDialog · KickedNotice (bị đuổi khỏi nhóm)
│        ├─ layout/             Sidebar · SidebarTabs · SidebarContent · FriendFilterMenu · ConversationInfoDialog ·
│        │                      GlobalStatusArea · ConnectionBanner
│        ├─ settings/           ProfilePanel (UPDATE_PROFILE) · AccountInsightsPanel (danh sách bạn) ·
│        │                      ChangePasswordDialog · LogoutDialog
│        ├─ feedback/           Screen · KickedScreen (EVT_KICKED) · DisconnectedScreen
│        └─ common/             thành phần dùng chung: Avatar · Badge · Banner · Button · Card · Dialog · EmptyState · Hero ·
│                               Icon · ListRow · Overlay · PagedList · Pagination · RelationBadge · Spinner · TextField · ToastHost
│
└─ tools/audit/
   └─ merge.py                  đối chiếu log khung của server và client: khung nào mất, trùng, nhảy cóc (mục 9)
```

Các lớp phụ thuộc: React chỉ gọi `window.netchat` (`lib/netchat.ts`); `electron/` không mở socket, chỉ chuyển qua pipe; `conn.c` là nơi duy nhất trong lõi gọi socket và `pipe.c` là nơi duy nhất biết stdin/stdout. Làm vậy để sau này có thể thêm bản Windows (Winsock, bỏ `wsl.exe`, "cách a") mà chỉ đụng một chỗ; hiện **chưa làm**: lõi chỉ có bản Linux. Phía server, phân tầng mạng / message / nghiệp vụ ở mục 11.2.

### 10.3 Giao thức pipe giữa Electron main và lõi

Đây là kết nối cục bộ (cùng máy, qua stdin/stdout của lõi). Ống dẫn cũng là luồng byte nên dùng cùng cách đóng khung:

```
[uint32 BE length][uint8 kind][body]        length = 1 + len(body)
```

| Hướng | kind | Thân | Ý nghĩa |
|---|---|---|---|
| main → lõi | `0x01 SEND` | JSON gửi lên server | Lõi mã hóa, đóng khung, `send()` |
| main → lõi | `0x02 CTRL` | `{"cmd":"connect","host","port","log_file","ping_ms"}`, `{"cmd":"close"}`, `{"cmd":"set_session","token"}`, `{"cmd":"log","text"}` | Điều khiển |
| lõi → main | `0x81 RECV` | JSON server gửi về (đã giải mã) | Response hoặc `EVT_*` |
| lõi → main | `0x82 STATUS` | `{"state":"connecting\|open\|reconnecting\|restored\|closed","reason":"..."}` | Trạng thái kết nối |
| lõi → main | `0x84 AUDIT` | một dòng log khung (văn bản) | Ghi file, in ra terminal |

- `connect`: `host` mặc định `127.0.0.1`, `port` mặc định 9000, `log_file` (tùy chọn) là file log khung, theo đường dẫn mà **lõi** nhìn thấy (đường dẫn WSL như `/mnt/c/...` khi chạy qua `wsl.exe`); `ping_ms` (tùy chọn, 500–60000). Gọi khi lõi đang kết nối/mở thì bị bỏ qua.
- `log`: ghi một dòng hoạt động do main soạn vào file log (mục 9.6).
- `set_session`: lưu `token` (chỉ nhận ký tự `0-9a-zA-Z-_`) để `RESUME`. `close`: xóa `token`, đóng kết nối, báo `closed` (`client_closed`).
- `SEND` khi trạng thái không phải `open`: lõi bỏ khung và ghi `DROP`. Request quá 65536 byte không đóng khung được: lõi trả `<TYPE>_RES` lỗi `ERR_TOO_LARGE` đúng `id` thay vì để main chờ hết giờ.
- Bảng `STATUS`/`reason` ở mục 4.6. `0x84 AUDIT` mang văn bản thường (không phải JSON), đúng một dòng như trong file log.

`stderr` của lõi dành cho log chẩn đoán, không lẫn với dữ liệu. Lõi tự thoát khi stdin đóng (không để tiến trình mồ côi).

### 10.4 Giao diện `window.netchat` (renderer)

Chỉ có trong Electron (preload phơi ra). Chạy trên trình duyệt (`npm run dev`) thì không có `window.netchat` và giao diện dùng nhánh giả lập chạy cùng quy tắc của server (`client/src/mocks/rules.ts`, được test bằng `npm run test:contract`).

```ts
interface NetChatApi {
  connect(opts?: { host?: string; port?: number }): Promise<{ ok: true } | { ok: false; error: { code: number; message: string } }>
  disconnect(): Promise<void>
  request<T = unknown>(type: string, data?: object):
      Promise<{ ok: true; data: T } | { ok: false; error: { code: number; message: string } }>
  getSession(): Promise<{ username: string; display_name: string } | null>   // vào lại sau khi tải lại trang
  onEvent(cb: (evt: { type: `EVT_${string}`; data: any }) => void): () => void
  onStatus(cb: (s: { state: 'connecting' | 'open' | 'reconnecting' | 'restored' | 'closed'; reason?: string }) => void): () => void
}
```

Main giữ bảng `id → Promise` (tiền tố `c-`), đưa `token` cho lõi khi thấy `LOGIN_RES` thành công (`set_session`; `RESUME` do lõi tự lo và main không thấy `RESUME_RES`). Renderer chỉ thấy `error.code`; lỗi do main/lõi (không phải server) có `code` âm: `-1` chưa kết nối, `-2` mất kết nối khi request đang bay, `-3` quá hạn (request 10 s, kết nối 15 s), `-4` không chạy được lõi.

**Đệm event.** `EVT_OFFLINE_MSGS` tới ngay sau `LOGIN_RES`, có thể trước khi màn chat kịp dựng và gọi `onEvent`. Vì vậy main giữ các `EVT_*` tới khi chưa có hàm nghe nào (tối đa 200; bỏ khi kết nối đóng) và phát lại khi `onEvent` được gọi: preload báo main qua IPC `netchat:listening` (có/không còn hàm nghe), main cũng đặt lại về "không nghe" mỗi lần trang bắt đầu tải.

### 10.5 Thiết lập Electron

- `main.cjs`: `preload: path.join(__dirname, 'preload.cjs')`, `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`. Mở lõi bằng `child_process.spawn(command, args, { stdio: ['pipe','pipe','pipe'] })`, đóng lõi (`stdin.end()`) ở `before-quit`.
- Cách chạy lõi:
  - Windows (mặc định): `wsl.exe --exec <đường dẫn WSL của lõi>`; `C:\x\y` được đổi thành `/mnt/c/x/y`. `wsl.exe` có thể in cảnh báo (ví dụ "Failed to translate ...") nhưng chỉ ra **stderr**, còn stdin/stdout chuyển byte nguyên vẹn (đã kiểm: 256 giá trị byte). Lần chạy đầu khi WSL đang tắt mất vài giây nên thời hạn `connect` là 15 s.
  - `NETCHAT_CORE`: đường dẫn lõi (mặc định `client/native/build/netchat-core`).
  - `NETCHAT_CORE_WSL=0`: chạy thẳng, không qua `wsl.exe` (Linux/macOS, hoặc đã có lõi native).
  - Thiếu `wsl.exe` hoặc thiếu file lõi: `connect()` báo lỗi rõ (`core_missing`/`core_exit`) thay vì treo.
- `--profile=<tên>` (`npm run electron:dev -- --profile=1`): đặt `userData` riêng (`%APPDATA%\netchat-<tên>`) trước khi app `ready`, file log là `client/audit-<tên>.log` (không có `--profile` thì `client/audit.log`). Tiêu đề cửa sổ (taskbar, xem trước khi rê chuột) có dạng `Profile <tên> · <title trang>` để phân biệt các cửa sổ. Chạy hai profile để thử hai tài khoản thật trên một máy.
- `main.cjs` nạp `client/.env` nếu có (`process.loadEnvFile`); biến đã đặt sẵn trong terminal được ưu tiên.
- `preload.cjs` chỉ phơi các hàm ở mục 10.4; không phơi `ipcRenderer` thô.
- CSP bản build (plugin Vite `transformIndexHtml`, chỉ khi `vite build`): `default-src 'self'; connect-src 'none'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'` (`font-src data:` vì Vite có thể nhúng font nhỏ thành data URI).
- Bản dev (`npm run electron:dev`, nạp `http://localhost:5173`) **không áp CSP** để không chặn Vite HMR (WebSocket giữa renderer và dev server; công cụ phát triển, không chở dữ liệu ứng dụng). Bản build nạp bằng `loadFile` nên không cần.

### 10.6 Biên dịch và chạy

| Việc | Cách |
|---|---|
| PostgreSQL (Docker) | `docker compose up -d db` |
| Server C (WSL) | `cd server && make && ./build/netchat-server` |
| Lõi (WSL) | `cd client/native && make` → `build/netchat-core`; `make test` (~70 s, cần DB và server đã build); `make asan` (lõi + server với AddressSanitizer/UBSan) |
| Giao diện | `cd client && npm install && npm run build` (kiểm tra: `npm run typecheck`, `npm run lint`) |
| Electron | `cd client && npx electron . --profile=1` (sau `npm run build`); hoặc `npm run dev` rồi `npm run electron:dev -- --profile=1` |
| Kết nối Windows ↔ WSL | Lõi chạy trong WSL nên kết nối `127.0.0.1:9000` ngay trong WSL; không cần chuyển cổng |
| Client trên máy khác (LAN) | `NETCHAT_SERVER=<IP>:9000` trong `client/.env`; máy server bật WSL `networkingMode=mirrored` (hoặc `netsh portproxy`) và mở tường lửa cổng 9000 ([README.md](README.md)) |

---

## 11. Server C

### 11.1 Luồng xử lý

- `epoll` level-triggered, một thread, mọi callback chạy trong thread đó nên handler không cần khóa.
- Đọc: `epoll_wait` → `recv` vào buffer của kết nối → lặp: đủ 12 byte header thì đọc `length`/`seq`/`ack`, kiểm tra `1..65536`, đủ `length` byte thì giải mã payload, kiểm tra `seq` (mục 9.3), gọi `msg_dispatch`, dịch buffer; chưa đủ thì chờ lần `recv` sau.
- Ghi: `net_send` chỉ gán `seq`, điền `ack`, đóng khung, mã hóa và đưa vào hàng đợi gửi của kết nối; cuối mỗi vòng lặp epoll mới gọi `send()` một lần cho mỗi kết nối có dữ liệu, bật/tắt `EPOLLOUT` khi `send` trả `EAGAIN`. Nhờ vậy nhiều `EVT_*` sinh ra trong cùng một vòng đi chung một `send()`.
- `recv` trả `0` (client đóng) hoặc `-1` kèm `errno != EAGAIN` (lỗi) đều dẫn tới dọn kết nối: đóng fd, giải phóng bộ nhớ, báo bạn bè và người đang chat.
- Socket được accept với `TCP_NODELAY`; `NET_BACKLOG` = 128.
- Mỗi thao tác ghi DB chủ yếu là một câu lệnh SQL (tin + biên nhận chung một câu); nhưng `MSG_SEND` gồm 2 câu (tạo hội thoại nếu chưa có, rồi lưu tin), `FRIEND_REQUEST` 3 câu (kiểm tra tồn tại, kiểm tra đã là bạn, chèn lời mời) và tin nhóm kèm một `UPDATE` "đã giao" cho mỗi người nhận đang online. Các câu này không nằm trong transaction vì từng câu độc lập và chạy lại được. Riêng `GROUP_LEAVE` (cũng dùng cho `GROUP_KICK`) cần nhiều câu có thứ tự nên chạy trong một transaction (đứt kết nối giữa chừng thì DB hủy hết, trả `ERR_INTERNAL`). Lỗi DB trả `ERR_INTERNAL`, không làm sập server. Mất kết nối PostgreSQL thì server tự nối lại (`PQreset`) và thử lại lệnh đó một lần.
- Truy vấn DB (`PQexecParams`) chạy **đồng bộ** trong thread epoll. DB cùng máy nên chấp nhận được, nhưng khi DB chậm hoặc đang mất kết nối (nối lại tối đa 2 giây, `connect_timeout`), mọi kết nối cùng chờ.

### 11.2 Phân tầng mã

| Tầng | File | Biết gì | Không biết gì |
|---|---|---|---|
| mạng | `net.c`, `common/frame.c`, `common/cipher.c`, `common/framelog.c` | socket, epoll, khung, `seq`/`ack`, mã hóa, hàng đợi, timeout, log khung | parse JSON, `type` của request, user, DB (chỉ có sẵn 3 chuỗi JSON cố định để gửi trước khi đóng: `EVT_KICKED` timeout / shutdown và `ERROR_RES` lỗi giao thức; `framelog` chỉ đọc `type` ở đầu payload để ghi log) |
| message | `msg.c` | parse JSON, bảng `type → handler`, kiểm tra đăng nhập, rate limit, dựng response/event | socket |
| nghiệp vụ | `auth.c`, `chat.c`, `group.c`, `store.c` | user, phiên, bạn bè, nhóm, DB | khung, mã hóa |

## 12. Ví dụ luồng

### 12.1 Kết nối, đăng ký, đăng nhập

```
C→S {"type":"HELLO","id":"k-1","data":{"proto":1,"enc":["caesar"],"ping_ms":1000}}        (seq=1, rõ)
S→C {"type":"HELLO_RES","id":"k-1","ok":true,"data":{"enc":"caesar","ping_ms":1000,"conn_id":17,...}}   (rõ)
--- từ đây mọi payload đã mã hóa ---
C→S {"type":"REGISTER","id":"c-1","data":{"username":"an","password":"123456","display_name":"An"}}
S→C {"type":"REGISTER_RES","id":"c-1","ok":true}
C→S {"type":"LOGIN","id":"c-2","data":{"username":"an","password":"123456"}}
S→C {"type":"LOGIN_RES","id":"c-2","ok":true,"data":{"token":"9f2c...","username":"an","display_name":"An"}}
S→C {"type":"EVT_OFFLINE_MSGS","data":{"messages":[]}}
```

### 12.2 Kết bạn và nhắn tin

```
An   C→S {"type":"FRIEND_REQUEST","id":"c-3","data":{"to":"binh"}}
An   S→C {"type":"FRIEND_REQUEST_RES","id":"c-3","ok":true}
Bình S→C {"type":"EVT_FRIEND_REQUEST","data":{"from":"an","display_name":"An"}}
Bình C→S {"type":"FRIEND_ACCEPT","id":"c-9","data":{"from":"an"}}
Bình S→C {"type":"FRIEND_ACCEPT_RES","id":"c-9","ok":true}
An   S→C {"type":"EVT_FRIEND_ACCEPTED","data":{"username":"binh","display_name":"Bình"}}

An   C→S {"type":"MSG_SEND","id":"c-4","data":{"to":"binh","text":"chào Bình"}}
An   S→C {"type":"MSG_SEND_RES","id":"c-4","ok":true,"data":{"msg_id":42,"ts":1761412345678,"delivered":true}}
Bình S→C {"type":"EVT_MSG","data":{"msg_id":42,"from":"an","text":"chào Bình","ts":1761412345678}}
```

### 12.3 Nhắn khi người nhận offline

```
An   C→S {"type":"MSG_SEND","id":"c-5","data":{"to":"chi","text":"ngủ chưa?"}}
An   S→C {"type":"MSG_SEND_RES","id":"c-5","ok":true,"data":{"msg_id":43,"ts":...,"delivered":false}}
... Chi đăng nhập sau đó ...
Chi  S→C {"type":"EVT_OFFLINE_MSGS","data":{"messages":[{"kind":"direct","msg_id":43,"from":"an","text":"ngủ chưa?","ts":...}]}}
Chi  C→S {"type":"OFFLINE_ACK","id":"c-1","data":{"up_to_msg_id":43}}
Chi  S→C {"type":"OFFLINE_ACK_RES","id":"c-1","ok":true}
```

### 12.4 Nhóm chat

```
An   C→S {"type":"GROUP_CREATE","id":"c-6","data":{"name":"Nhóm LTM"}}
An   S→C {"type":"GROUP_CREATE_RES","id":"c-6","ok":true,"data":{"group_id":3}}
An   C→S {"type":"GROUP_INVITE","id":"c-7","data":{"group_id":3,"username":"binh"}}
Bình S→C {"type":"EVT_GROUP_INVITE","data":{"group_id":3,"name":"Nhóm LTM","from":"an"}}
Bình C→S {"type":"GROUP_ACCEPT","id":"c-10","data":{"group_id":3}}
An   S→C {"type":"EVT_GROUP_JOINED","data":{"group_id":3,"username":"binh"}}
Bình C→S {"type":"GROUP_MSG_SEND","id":"c-11","data":{"group_id":3,"text":"hello cả nhóm"}}
An   S→C {"type":"EVT_GROUP_MSG","data":{"group_id":3,"msg_id":44,"from":"binh","text":"hello cả nhóm","ts":...}}
```

### 12.5 Một bên rớt mạng khi đang chat

```
(An đang CHAT_OPEN với Bình, kết nối của An bị ngắt)
Bình S→C {"type":"EVT_PEER_DISCONNECTED","data":{"username":"an"}}
Bình S→C {"type":"EVT_USER_OFFLINE","data":{"username":"an"}}
```

---

## 13. Thứ tự xây dựng

| Bước | Việc | Xong khi | Tình trạng |
|---|---|---|---|
| 1 | Dựng môi trường: PostgreSQL (Docker), server trong WSL; `main.cjs` chạy lõi qua `wsl.exe` | Server chạy; cửa sổ Electron mở và có `window.netchat` | xong |
| 2 | Tách `common/frame.c` (khung 12 byte, `seq`/`ack`), `cipher.c`, `framelog.c`; cập nhật `net.c`, `test_frame.c` | Test khung và mã hóa xanh | xong |
| 3 | `netchat-core` (`connect`, `SEND`, `RECV`, `HELLO`, `PING`) và `core-link.cjs` | Log khung hai phía có `TX`/`RX` khớp `seq` | xong (`make -C client/native test`) |
| 4 | Log khung (mục 9); `tools/audit/merge.py` | Gửi vài tin, `merge.py` báo không mất khung; xóa tay một dòng `RX` thì báo đúng khung đó | xong (test `AuditLogTest`) |
| 5 | `REGISTER`/`LOGIN` thật từ giao diện; kết nối lại + `RESUME` | Rút server rồi bật lại, giao diện tự về `open` | xong (`resume_test.py`; thử tay trên Electron) |
| 6 | Server làm dần handler: bạn bè → `MSG_SEND` → offline → nhóm | Mỗi handler có test tích hợp xanh (`make test`) | xong |
| 7 | Giao diện nối server cho phần còn lại: tin offline, nhóm, đổi mật khẩu/tên | Hai cửa sổ `--profile` chạy trọn các kịch bản ở chuc-nang.md mục 7 | xong cho các phần giao diện có protocol; phần còn dữ liệu giả xem chuc-nang.md 3.17 |
