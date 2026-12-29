# Kịch bản demo net-chat (18 phút, tối đa 20)

| Thời điểm | Phần | Thời lượng |
|---|---|---|
| 0:00 | 1. Kiến trúc hệ thống | 3 phút |
| 3:00 | 2. Tính năng trên giao diện | 8 phút |
| 11:00 | 3. Tính năng không thấy trên giao diện (log, raw packet) | 5 phút |
| 16:00 | 4. Mã nguồn và kết | 2 phút |
| 18:00 | Dự phòng, câu hỏi của thầy | 2 phút |

Ba vai, một người có thể giữ nhiều vai: **Nói** (thuyết trình), **Máy** (thao tác giao diện), **Log** (terminal, Wireshark, mở mã nguồn).

---

## 0. Chuẩn bị

### Trước buổi demo

- [ ] `git diff server/src/msg.c` không in gì. Nếu có dòng `+ caesar = false;` thì mã hóa đang **tắt**: sửa **dòng 440** (trong `if (strcmp(...))`) thành `caesar = true;` rồi `make`. Giữ nguyên dòng khai báo `bool caesar = false;` ở đầu hàm.
- [ ] Build xong từ trước:
  ```bash
  cd ~/prj_ltm/net-chat
  docker compose up -d db
  make -C server && make -C client/native
  (cd client && npm run build)
  ```
- [ ] Tạo sẵn tài khoản **An** (`an_demo`) và **Chi** (`chi_demo`), cho hai người kết bạn. **Bình** sẽ đăng ký trực tiếp; mỗi lần tập dùng một tên mới (`binh1`, `binh2`...). Kịch bản có bước An hủy kết bạn với Chi, nên sau mỗi lần tập phải cho hai người kết bạn lại.
- [ ] Không chạy `make test` trên database này: mỗi lần chạy để lại nhiều tài khoản rác trong ô tìm bạn.
- [ ] Tập đủ hai lần, có bấm giờ.

### 10 phút trước giờ demo

Mỗi khối là một terminal WSL, bắt đầu từ `~/prj_ltm/net-chat`. Phải xóa log cũ **trước khi** mở server và Electron, nếu không bước đối chiếu log sẽ sai.

```bash
# T1: server
docker compose up -d db
rm -f server/server.log ~/.config/netchat-*/audit-*.log
cd server && ./build/netchat-server
```
```bash
# T2: log server, ẩn PING/PONG cho dễ nhìn
tail -F server/server.log | grep --line-buffered -vE 'type=(PING|PONG)'
```
```bash
# T3: ba cửa sổ ứng dụng
cd client
npx electron . --profile=1 &
npx electron . --profile=2 &
npx electron . --profile=3 &
```
```bash
# T4: lệnh chứng minh. Khai báo sẵn hàm q để xem database
q() { docker exec netchat-db psql -U chat -d chat -c "$1"; }
sudo -v        # nhập mật khẩu trước để lúc demo không phải gõ
```

- [ ] Cửa sổ 1 đăng nhập An, cửa sổ 3 đăng nhập Chi, cửa sổ 2 để ở màn đăng nhập.
- [ ] Ở cửa sổ An: bấm avatar → **Bật log hoạt động** → thẻ **Mạng**, rồi quay lại màn chat.
- [ ] T2 có dòng `HELLO enc=caesar`. Nếu là `enc=none` thì xem lại mục đầu tiên ở trên.
- [ ] VS Code mở sẵn các tab: `net.c`, `frame.c`, `msg.c`, `chat.c`, `core.c`.
- [ ] Phóng to chữ terminal, tắt thông báo Windows.

---

## 1. Kiến trúc (0:00 – 3:00)

Chiếu sơ đồ này suốt phần nói:

```
  CLIENT (mỗi người dùng)                                        SERVER
┌───────────┐  IPC  ┌───────────────┐ pipe ┌──────────────┐ TCP 9000 ┌────────────────┐ SQL ┌────────────┐
│ React     │ ────> │ Electron main │ ───> │ netchat-core │ ───────> │ netchat-server │ ──> │ PostgreSQL │
│ giao diện │ <──── │ chuyển tiếp   │ <─── │ C, poll      │ <─────── │ C, epoll       │ <── │ (Docker)   │
└───────────┘       └───────────────┘      └──────────────┘          └────────────────┘     └────────────┘

  Khung trên TCP:  [ length 4B | seq 4B | ack 4B | payload JSON, mã hóa Caesar ]
```

**Lời nói (đọc vừa phải khoảng 2 phút 45 giây):**

> **[Tổng thể]** Thưa thầy, nhóm em làm ứng dụng chat theo mô hình client – server. Đường truyền giữa hai bên là TCP thuần với giao thức nhóm tự thiết kế, không dùng HTTP hay WebSocket.
>
> **[Thành phần]** Phía client có ba phần. Giao diện viết bằng React, không có quyền ra mạng. Electron main chỉ chuyển tiếp. Toàn bộ việc mạng nằm ở `netchat-core`, một tiến trình viết bằng C: mở socket, đóng và tách khung, mã hóa, gửi PING và tự kết nối lại. Phía server là một chương trình C chạy một luồng, dùng `epoll` với socket không chặn để phục vụ nhiều kết nối. Dữ liệu lưu ở PostgreSQL.
>
> **[Cách tương tác]** Giao diện gọi Electron main qua IPC, main nói chuyện với lõi C qua pipe, lõi C nói chuyện với server qua TCP, server gọi PostgreSQL bằng thư viện libpq.
>
> **[Giao thức, thư viện]** TCP là luồng byte, không có ranh giới message, nên nhóm tự định nghĩa khung: 12 byte header gồm độ dài, số thứ tự và số xác nhận, sau đó là nội dung JSON. Bên nhận dựa vào độ dài để ghép khung bị cắt và tách khung bị dính. Thư viện ngoài gồm cJSON để đọc JSON, OpenSSL để băm mật khẩu SHA-256, và libpq.
>
> **[Luồng dữ liệu]** Ví dụ An gửi tin cho Bình. Giao diện tạo yêu cầu `MSG_SEND`. Lõi C đóng khung, mã hóa rồi gửi. Server được `epoll` báo có dữ liệu, ghép đủ khung, giải mã, đọc JSON, gọi hàm xử lý và lưu tin vào database. Sau đó server trả kết quả cho An, đồng thời đẩy sự kiện `EVT_MSG` cho Bình nếu Bình đang online. Nếu Bình offline, tin nằm lại trong database và được đẩy khi Bình đăng nhập.
>
> Có ba loại message: yêu cầu, phản hồi mang cùng `id` với yêu cầu, và sự kiện do server chủ động đẩy. Sau đây nhóm em xin demo.

---

## 2. Tính năng trên giao diện (3:00 – 11:00)

Người giữ vai Log chỉ vào T2 mỗi khi có dòng tương ứng.

| Giờ | Thao tác | Kết quả trên màn hình | Bằng chứng trong log |
|---|---|---|---|
| **3:00** Tài khoản | Cửa sổ 2: **Đăng ký** Bình. Đăng nhập sai mật khẩu một lần, rồi nhập đúng | Báo lỗi tiếng Việt, sau đó vào màn chat | `đăng ký user=…`, `đăng nhập thất bại: sai mật khẩu`, `đăng nhập user=…` |
| | T4: chạy lệnh **SQL-1** bên dưới | Mật khẩu chỉ lưu dạng băm kèm salt | |
| **4:15** Online, bạn bè | An: tab **Khám phá** thấy Bình online. Tab **Bạn bè** → **+ Thêm bạn** → tìm Bình → **Gửi lời mời** | Bình nhận lời mời ngay | `type=EVT_FRIEND_REQUEST` |
| | Bình **từ chối**. An mời lại, Bình **chấp nhận** | Hai bên thấy nhau trong danh sách bạn, có chấm online | `EVT_FRIEND_REJECTED`, `EVT_FRIEND_ACCEPTED` |
| **5:30** Chat 1-1 | An và Bình nhắn qua lại, có một tin tiếng Việt có dấu | Tin tới ngay, ghi **Đã giao** | `MSG_SEND` → `tin nhắn … (đã giao)` → `EVT_MSG` |
| | An: chỉ thẻ **Mạng** trên panel log | Cùng khung đó, nhìn từ phía client | `TX/RX seq=… ack=…` |
| **6:15** Tin offline | Bình: avatar → **Đăng xuất**. An nhắn 2 tin | An thấy "… đã ngắt kết nối", tin ghi **Chưa giao** | `đăng xuất user=…`, `(lưu offline)` |
| | T4: chạy **SQL-2** | 2 tin có `delivered_at` trống | |
| | Bình đăng nhập lại | "Bạn có 2 tin nhắn mới khi offline" | `gửi tin offline … số tin=2`, `OFFLINE_ACK` |
| **7:30** Nhóm | An: tab **Tin nhắn** → **+ Tạo nhóm** → nút thông tin → **Mời thêm** → Bình, Chi. Hai người chấp nhận | Nhóm có 3 thành viên | `EVT_GROUP_INVITE`, `EVT_GROUP_JOINED` |
| | An nhắn trong nhóm | Bình và Chi cùng nhận | một `GROUP_MSG_SEND`, hai `EVT_GROUP_MSG` khác `conn` |
| | An **Đuổi** Chi. Bình **Rời nhóm** | Chi thấy "Bạn đã bị xóa khỏi nhóm" | `EVT_GROUP_KICKED`, `EVT_GROUP_LEFT` |
| **9:30** Dừng chat, hủy bạn | An mở chat với Chi, nhắn một tin; Chi mở chat đó. An bấm **Đóng cuộc trò chuyện** | Chi thấy "… đã dừng cuộc trò chuyện" | `EVT_CHAT_CLOSED` |
| | An: tab Bạn bè → thông tin Chi → **Hủy kết bạn** | Chi biến mất khỏi danh sách bạn | `EVT_FRIEND_REMOVED` |
| **10:15** Đăng nhập trùng | Cửa sổ 3: Chi đăng xuất, đăng nhập bằng tài khoản **Bình** | Cửa sổ 2 hiện "Đã đăng nhập ở nơi khác" | `bị đá: user=… đăng nhập ở nơi khác`, `EVT_KICKED` |

Từ đây Bình dùng cửa sổ 3.

```bash
# SQL-1: mật khẩu không lưu dạng rõ
q "SELECT username, salt, password_hash FROM users ORDER BY id DESC LIMIT 1"

# SQL-2: tin chưa giao (thay binh1 bằng tên Bình đang dùng)
q "SELECT m.id, m.text, r.delivered_at FROM message_receipts r JOIN messages m ON m.id=r.message_id JOIN users u ON u.id=r.user_id WHERE u.username='binh1' ORDER BY m.id DESC LIMIT 3"
```

---

## 3. Tính năng không thấy trên giao diện (11:00 – 16:00)

Làm **đúng thứ tự**. Cảnh khởi động lại server phải để cuối, vì khi đó số `conn` đếm lại từ 1 và không đối chiếu log được nữa.

### 3.1 Mã hóa trên đường truyền: raw packet (11:00, 1 phút 15 giây)

```bash
# T4
sudo tcpdump -i lo -nn -X 'tcp port 9000'
```

An gửi `xin chao` cho Bình, rồi Ctrl+C dừng tcpdump. Tìm chuỗi `{lq#fkdr` trong gói tin.

> Trên giao diện là "xin chao", trên dây là `{lq#fkdr`: mỗi byte cộng 3. 12 byte đầu là header, để rõ vì bên nhận cần độ dài để tách khung. Caesar chỉ minh họa vị trí của lớp mã hóa trong giao thức, không phải bảo mật thật; thực tế phải dùng TLS.

Muốn chiếu Wireshark: thay lệnh trên bằng `sudo tcpdump -i lo -w /tmp/netchat.pcap tcp port 9000`, sau đó `cp /tmp/netchat.pcap /mnt/c/Users/Public/`, mở file bằng Wireshark và lọc `tcp.port == 9000 && tcp.len > 0`.

Không dùng được `sudo`: `python3 tools/demo/raw_demo.py hex` in header từng trường, payload trên dây và bản giải mã.

### 3.2 Đối chiếu log hai phía để tìm khung mất (12:15, 45 giây)

```bash
# Log thật của server và của An: khớp hoàn toàn
python3 tools/audit/merge.py server/server.log ~/.config/netchat-1/audit-1.log

# Giả lập mất một khung: xóa một dòng nhận trong BẢN SAO log của An
sed '0,/ RX .*type=EVT_MSG$/{/ RX .*type=EVT_MSG$/d}' ~/.config/netchat-1/audit-1.log > /tmp/mat.log
python3 tools/audit/merge.py server/server.log /tmp/mat.log
```

Lần một in `không có khung nào mất`. Lần hai in `LOST S->C conn=… seq=… type=EVT_MSG`.

> Mỗi khung có số thứ tự nên so log hai bên là biết chính xác khung nào mất, ở chiều nào.

### 3.3 Xử lý luồng TCP (13:00, 1 phút 30 giây)

Script này nói đúng giao thức bằng socket thô và in từng bước. Nó in ra số `conn`; xem log phía server bằng `grep 'conn=<số> ' server/server.log`.

| Lệnh | Thầy sẽ thấy | Chứng minh |
|---|---|---|
| `python3 tools/demo/raw_demo.py cat` | Gửi 5 byte, 15 byte, rồi 20 byte, mỗi lần cách 1 giây; chỉ có một phản hồi sau mảnh cuối | Ghép được khung bị cắt, kể cả cắt giữa header |
| `python3 tools/demo/raw_demo.py dinh` | Một lần gửi 190 byte, nhận 5 phản hồi đúng thứ tự | Tách được khung bị dính |
| `python3 tools/demo/raw_demo.py seq` | Khung trùng không có phản hồi; log có `DUP … !!` và `GAP … !!` | Kiểm tra số thứ tự |

### 3.4 Chống dữ liệu sai và gửi dồn dập (14:30, 30 giây)

| Lệnh | Thầy sẽ thấy |
|---|---|
| `python3 tools/demo/raw_demo.py sai` | Gửi `GET / HTTP/1.1`: server trả lỗi mã 10 rồi đóng; kết nối khác vẫn được phục vụ |
| `python3 tools/demo/raw_demo.py spam` | Gửi 40 message một lúc: khoảng 20 được xử lý, phần còn lại bị từ chối "Gửi quá nhanh" |

### 3.5 Mất kết nối và tự khôi phục phiên (15:00, 1 phút)

1. T1: nhấn **Ctrl+C** tắt server. Các cửa sổ hiện **"Đang khôi phục phiên..."**.
2. T1: chạy lại `./build/netchat-server` trong khoảng 10 giây. Các cửa sổ hiện **"Đã kết nối lại"**, không phải nhập mật khẩu.
3. An nhắn thêm một tin để thấy vẫn hoạt động.
4. Chỉ log T2: `HELLO` → `RESUME user=…`.

> Khi rớt mạng, server giữ phiên 60 giây. Lõi C thử lại sau 0,5 giây, 1 giây, 2 giây, tối đa 5 giây, có cộng ngẫu nhiên để các client không dồn vào cùng lúc. Kết nối được thì gửi token để vào lại.

---

## 4. Mã nguồn và kết (16:00 – 18:00)

Nếu thầy chưa yêu cầu file nào, mở lần lượt ba chỗ, mỗi chỗ 30 giây:

1. [net.c:614](../server/src/net.c#L614) `net_server_run`: vòng lặp `epoll_wait`, trái tim của server.
2. [frame.c:74](../common/frame.c#L74) `frame_decoder_next`: chưa đủ 12 byte header hoặc chưa đủ payload thì trả `FRAME_NEED_MORE`.
3. [chat.c:328](../server/src/chat.c#L328) `handle_msg_send`: kiểm tra, lưu database, trả kết quả, đẩy cho người nhận.

> Tóm lại, nhóm em đã làm đủ tài khoản, bạn bè, chat 1-1, chat nhóm và tin offline trên giao thức TCP tự thiết kế, có xử lý luồng, phát hiện khung mất và tự khôi phục phiên. Hạn chế hiện tại: mã hóa chỉ để minh họa, chưa gửi được file, và truy vấn database chạy chung luồng với `epoll` nên database chậm thì server chậm theo.

---

## 5. Tra cứu: thầy hỏi phần nào, mở chỗ nào

Trong VS Code: Ctrl+P, gõ `net.c:614` để nhảy thẳng tới dòng.

### Mạng, giao thức

| Thầy hỏi | Mở | Nói một câu |
|---|---|---|
| Khởi động server ở đâu? | [server.c:30](../server/src/server.c#L30) | Mở database, đăng ký các hàm xử lý, chạy vòng lặp mạng |
| Socket, bind, listen? | [net.c:522](../server/src/net.c#L522) `net_server_create` | Socket không chặn, đăng ký vào `epoll` |
| Vòng lặp epoll? | [net.c:614](../server/src/net.c#L614) `net_server_run` | Một luồng, chờ sự kiện rồi xử lý, cuối vòng gửi dữ liệu và dọn kết nối đóng |
| Nhận kết nối mới? | [net.c:407](../server/src/net.c#L407) `accept_all` | Accept tới khi hết hàng chờ |
| Nhận dữ liệu? | [net.c:335](../server/src/net.c#L335) `handle_read` | `recv`, ghép khung, giải mã, kiểm tra seq, chuyển lên tầng message |
| Gửi dữ liệu, gửi thiếu? | [net.c:257](../server/src/net.c#L257) `net_send`, [net.c:177](../server/src/net.c#L177) `flush_conn` | Đưa vào hàng đợi; socket đầy thì chờ `EPOLLOUT` gửi tiếp |
| Khung 12 byte? | [frame.h](../common/frame.h), [frame.c:110](../common/frame.c#L110) `frame_encode` | Ba số 4 byte big-endian: length, seq, ack |
| Khung bị cắt, bị dính? | [frame.c:42](../common/frame.c#L42), [frame.c:74](../common/frame.c#L74) | Dồn byte vào bộ đệm, lấy ra từng khung khi đủ |
| Mã hóa? | [cipher.c](../common/cipher.c), thương lượng ở [msg.c:418](../server/src/msg.c#L418) `handle_hello` | HELLO đi dạng rõ, mọi khung sau đó được mã hóa |
| Phân loại message, giới hạn tốc độ? | [msg.c:490](../server/src/msg.c#L490) `msg_dispatch` | Đọc JSON, kiểm tra tốc độ, kiểm tra đăng nhập, gọi hàm xử lý |
| Dọn kết nối đóng? | [net.c:461](../server/src/net.c#L461) `reap_dead` | Đóng fd, ghi log `CLOSE`, báo tầng trên |
| Timeout? | [net.c:504](../server/src/net.c#L504) `check_timeouts` | 30 giây chưa đăng nhập hoặc 60 giây im lặng thì đóng |
| Ghi log khung? | [framelog.c:59](../common/framelog.c#L59) | Server và client dùng chung một file mã nguồn |

### Tính năng trên server

| Thầy hỏi | Mở |
|---|---|
| Đăng ký, đăng nhập | [auth.c:40](../server/src/auth.c#L40), [auth.c:105](../server/src/auth.c#L105) |
| Đá phiên cũ khi đăng nhập nơi khác | [auth.c:78](../server/src/auth.c#L78) `start_session` |
| Khôi phục phiên, đăng xuất | [auth.c:147](../server/src/auth.c#L147), [auth.c:165](../server/src/auth.c#L165) |
| Khi client ngắt kết nối | [auth.c:223](../server/src/auth.c#L223) `auth_net_on_close`: giữ token 60 giây, báo bạn bè |
| Băm mật khẩu | [store.c:61](../server/src/store.c#L61) `hash_password` |
| Danh sách online, tìm người | [chat.c:130](../server/src/chat.c#L130), [chat.c:167](../server/src/chat.c#L167) |
| Mời, trả lời, hủy kết bạn | [chat.c:246](../server/src/chat.c#L246), [chat.c:268](../server/src/chat.c#L268), [chat.c:290](../server/src/chat.c#L290) |
| Gửi tin 1-1, dừng chat | [chat.c:328](../server/src/chat.c#L328), [chat.c:383](../server/src/chat.c#L383) |
| Tin offline | [chat.c:462](../server/src/chat.c#L462) `chat_send_offline`, [chat.c:481](../server/src/chat.c#L481) `handle_offline_ack` |
| Nhóm: tạo, mời, đuổi, rời, gửi tin | [group.c:62](../server/src/group.c#L62), [81](../server/src/group.c#L81), [151](../server/src/group.c#L151), [181](../server/src/group.c#L181), [262](../server/src/group.c#L262) |
| Truy vấn database, cấu trúc bảng | [store.c](../server/src/store.c), [schema.sql](../schema.sql) |

### Client

| Thầy hỏi | Mở |
|---|---|
| Kết nối, gửi, nhận khung | [conn.c:30](../client/native/src/conn.c#L30), [conn.c:187](../client/native/src/conn.c#L187), [conn.c:243](../client/native/src/conn.c#L243) |
| Tự kết nối lại | [core.c:391](../client/native/src/core.c#L391) `reconnect` |
| Gửi PING | [core.c:562](../client/native/src/core.c#L562) `send_ping` |
| Electron nói chuyện với lõi C | [core-link.cjs:149](../client/electron/core-link.cjs#L149) (nhận), [core-link.cjs:215](../client/electron/core-link.cjs#L215) (gửi, ghép `id`) |
| Giao diện xử lý sự kiện | [useServerChat.ts:332](../client/src/hooks/useServerChat.ts#L332), [useServerGroups.ts:321](../client/src/hooks/useServerGroups.ts#L321) |

---

## 6. Câu hỏi thầy có thể hỏi

- **TCP đã có seq/ack, sao còn tự làm?** Seq của TCP đếm byte và ứng dụng không nhìn thấy. `send` thành công chỉ nghĩa là dữ liệu đã vào bộ đệm của kernel; nếu kết nối đứt lúc đó, seq của nhóm cho biết khung nào bên kia chưa nhận. Nhóm chỉ dùng nó để phát hiện, không tự gửi lại khung.
- **Vậy tin có bị mất khi rớt mạng không?** Tin đã lưu nhưng người nhận offline sẽ nằm trong database tới khi có `OFFLINE_ACK`. Trường hợp còn hở: tin vừa đẩy qua `EVT_MSG` đúng lúc kết nối đứt đã được ghi là "đã giao"; người nhận vẫn thấy khi mở lại lịch sử chat.
- **Vì sao dùng epoll, không tạo luồng cho mỗi client?** Một luồng phục vụ được nhiều kết nối, không cần khóa dữ liệu chung. Xem bằng `ps -o nlwp,cmd -C netchat-server`: số luồng là 1.
- **Client không đọc dữ liệu thì sao?** Hàng đợi gửi của riêng client đó vượt 1 MB thì server ghi `QUEUE_FULL` và đóng, người khác không bị ảnh hưởng.
- **Vì sao cần PING?** Để server phân biệt client im lặng với client đã chết. Quá 60 giây không nhận byte nào thì server đóng kết nối.
- **Chịu được bao nhiêu client?** Lần đo thử trên máy phát triển: 500 kết nối cùng lúc chỉ gửi PING, không lỗi, server dùng khoảng 14 MB RAM. Có gửi tin thì giới hạn nằm ở tốc độ ghi database. Demo trực tiếp mất khoảng 20 giây, và tạo 500 tài khoản `lt…` trong database:
  ```bash
  python3 tools/loadtest/loadtest.py --levels 200,500 --hold 5 --msg-rate 0
  ```

## 7. Khi có sự cố

| Sự cố | Xử lý |
|---|---|
| Server không nối được database | `docker compose up -d --force-recreate db`. Nếu cổng 5432 bị PostgreSQL của Windows chiếm: PowerShell quyền Admin, `Stop-Service postgresql-x64-18` |
| Cổng 9000 đã được dùng | `pkill -x netchat-server` rồi chạy lại |
| Giao diện hỏng hẳn | `python3 -I server/tests/demo_chat.py`: chạy đăng ký, kết bạn, chat, rớt mạng, tin offline trên terminal, in từng message |
| Khôi phục phiên thất bại (quá 60 giây) | Đăng nhập lại và nói rõ: phiên chỉ được giữ 60 giây |
| Chậm hơn kế hoạch | Bỏ theo thứ tự: dừng chat và hủy bạn (9:30), cảnh 3.4, từ chối kết bạn. **Không bỏ** 3.1, 3.3 và 3.5 |
