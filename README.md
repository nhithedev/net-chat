# net-chat

Ứng dụng chat nhiều người dùng (Lập trình mạng). Phía mạng viết bằng C (server `epoll` + lõi mạng của client), giao diện React trong Electron.

```
React ──IPC──> Electron main ──pipe──> netchat-core (C, WSL) ──TCP:9000──> Server C (epoll, WSL) ──> PostgreSQL (Docker)
```


Trong hướng dẫn này, khối **PowerShell** gõ trong PowerShell của Windows, khối **Ubuntu** gõ trong cửa sổ Ubuntu (WSL). `npm`, `npx`, `docker compose` chạy ở PowerShell; `make` và `./build/...` chạy ở Ubuntu. Ví dụ giả sử repo nằm ở `c:\github\net-chat` (trong Ubuntu là `/mnt/c/github/net-chat`).

## Yêu cầu

| Cần cài | Máy chạy server | Máy chỉ chạy client |
|---|---|---|
| WSL Ubuntu (`wsl --install`) | `sudo apt install build-essential libpq-dev libssl-dev python3` | `sudo apt install build-essential` |
| Docker Desktop (PostgreSQL) | Có | Không |
| Node.js 22 trở lên (trên Windows) | Nếu máy này cũng chat | Có |
| Mã nguồn | Có | Có, **cùng phiên bản** với server |

Server và lõi mạng là chương trình Linux nên build và chạy trong WSL. Giao diện là Electron, chạy trên Windows.

## Cách 1: chạy trên một máy

Client nối tới `127.0.0.1:9000`, không cần cấu hình gì. Nếu có file `client/.env` thì dòng `NETCHAT_SERVER` phải được ghi chú (`#`) hoặc xóa.

**Cửa sổ 1, PowerShell, thư mục gốc:** database (mở Docker Desktop trước)

```powershell
cd c:\github\net-chat
docker compose up -d db          # PostgreSQL :5432, tự nạp schema.sql lần đầu
```

**Cửa sổ 2, Ubuntu, thư mục `server`:** server, giữ cửa sổ này mở (`Ctrl+C` để dừng)

```bash
cd /mnt/c/github/net-chat/server
make
rm -f server.log                 # conn_id đếm lại từ 1 mỗi lần server chạy
./build/netchat-server           # cổng 9000; đổi cổng: ./build/netchat-server 9001
```

**Cửa sổ 3, Ubuntu, thư mục `client/native`:** build lõi mạng

```bash
cd /mnt/c/github/net-chat/client/native
make
```

**Cửa sổ 4, PowerShell, thư mục `client`:** giao diện

```powershell
cd c:\github\net-chat\client
npm install
npm run build
npx electron . --profile=1
```

Muốn thử hai tài khoản chat với nhau, mở thêm **cửa sổ 5** (PowerShell, thư mục `client`) và chạy `npx electron . --profile=2`. Mỗi profile có dữ liệu và file log riêng.

`NETCHAT_DB` đổi chuỗi kết nối DB của server (mặc định `chat/chat@127.0.0.1:5432`).

## Cách 2: nhiều máy trong mạng LAN

Một máy chạy database và server, các máy còn lại chạy client. Các máy phải cùng một mạng.

### Máy server: cài đặt một lần (Windows 11 22H2 trở lên)

1. Cho WSL dùng chung mạng với Windows. Tạo hoặc sửa file `%USERPROFILE%\.wslconfig`:

   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

   Thoát Docker Desktop, chạy `wsl --shutdown` trong PowerShell, rồi mở lại Docker Desktop.

2. Mở cổng 9000 và đặt mạng đang dùng là Private. **PowerShell (Run as administrator):**

   ```powershell
   New-NetFirewallRule -DisplayName netchat -Direction Inbound -Protocol TCP -LocalPort 9000 -Action Allow -Profile Private
   New-NetFirewallHyperVRule -Name netchat -DisplayName netchat -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 9000
   Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private    # đổi "Wi-Fi" theo tên card mạng
   ```

3. Nên làm: trong `docker-compose.yml` đổi `"5432:5432"` thành `"127.0.0.1:5432:5432"` để máy khác không vào được database.

Không dùng được mirrored thì chuyển tiếp cổng thay cho bước 1 (PowerShell admin, làm lại mỗi khi WSL đổi IP):

```powershell
$wslIp = (wsl hostname -I).Trim().Split()[0]
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=9000 connectaddress=$wslIp connectport=9000
```

Gỡ sau khi thử xong: `Remove-NetFirewallRule -DisplayName netchat`, `Remove-NetFirewallHyperVRule -Name netchat`.

### Máy server: mỗi lần chạy

Chạy **cửa sổ 1 (database)** và **cửa sổ 2 (server)** như cách 1. Lấy địa chỉ IP để gửi cho các máy client (dòng `IPv4 Address` của card mạng đang dùng):

```powershell
ipconfig
```

Máy server cũng muốn chat thì làm thêm cửa sổ 3 và 4 của cách 1.

### Máy client

**Ubuntu, thư mục `client/native`:** build lõi mạng

```bash
cd /mnt/c/github/net-chat/client/native
make
```

**PowerShell, thư mục `client`:** khai báo địa chỉ server (làm một lần)

```powershell
cd c:\github\net-chat\client
notepad .env
```

Ghi một dòng, thay bằng IP của máy server, rồi lưu:

```ini
NETCHAT_SERVER=192.168.1.25:9000
```

**Vẫn cửa sổ đó:** kiểm tra đường mạng rồi mở giao diện

```powershell
Test-NetConnection 172.20.10.2 -Port 9000    # phải ra TcpTestSucceeded : True
npm install
npm run build
npx electron . --profile=1
```

Những lần sau chỉ cần `npx electron . --profile=1` trong thư mục `client`. Biến `$env:NETCHAT_SERVER` đặt sẵn trong cửa sổ PowerShell được ưu tiên hơn `.env` (xóa bằng `Remove-Item Env:NETCHAT_SERVER`).

Giao thức chỉ "mã hóa" bằng Caesar nên người cùng mạng đọc được mật khẩu và tin nhắn: chỉ dùng mạng tin cậy và mật khẩu thử.

## Khi code thay đổi

| Sửa ở | Cần làm |
|---|---|
| `server/` | Ubuntu: `make` trong `server/`, chạy lại server |
| `client/native/` | Đóng app, `make` trong `client/native/`, mở lại |
| `client/src/` | `npm run build`, mở lại app |
| `client/electron/` hoặc `client/.env` | Đóng và mở lại app |
| `common/` | Build lại cả server và lõi mạng, trên mọi máy |

## Xem log và kiểm chứng


### Log ở đâu

| | Server | Client |
|---|---|---|
| Terminal: các việc đã làm | cửa sổ 2 (Ubuntu) | cửa sổ chạy `npx electron .` (PowerShell) |
| File: thêm từng khung `TX`/`RX`/`DROP` | `server/server.log` (đổi bằng `NETCHAT_LOG`) | `client/audit-<profile>.log`, hoặc `client/audit.log` khi không có `--profile` (đường dẫn in khi mở app) |

Từng khung chỉ ghi vào file, không in ra terminal, ở cả hai bên. Xem file trực tiếp:

```bash
# Ubuntu, thư mục server
tail -f server.log
grep '!!$' server.log            # chỉ các dòng bất thường
```

```powershell
# PowerShell, thư mục client (đổi 1 theo profile)
Get-Content .\audit-1.log -Wait -Tail 20 -Encoding UTF8
```

Tiếng Việt trong PowerShell bị lỗi font thì gõ `chcp 65001` trước khi mở app. Chế độ trình duyệt (`npm run dev`) không có log.

### Kiểm chứng cần thao tác riêng

**`PING`, timeout và nối lại.** Đang đăng nhập thì app hỏi server mỗi 5 giây nên ít khi thấy `PING`. Để thử timeout, cho lõi mạng đứng hình trên máy client (Ubuntu):

```bash
pkill -STOP -x netchat-core      # đợi khoảng 70 giây
pkill -CONT -x netchat-core      # cho chạy lại
```

Server ghi `không nhận được dữ liệu quá hạn (60 giây), đóng kết nối` rồi `giữ phiên 60s`; khi lõi chạy lại, client ghi `nối lại lần 1`, `RESUME thành công`, server ghi `RESUME user=`. Đứng hình quá khoảng 2 phút thì phiên hết hạn và phải đăng nhập lại.

Chiều ngược lại chưa có: **client không phát hiện được server bị treo** (protocol-v2.md mục 4.5).

**Mã hóa trên dây.** Server ghi `HELLO enc=caesar` cho mỗi kết nối. Trong Wireshark lọc `tcp.port == 9000`, chọn Follow → TCP Stream: chỉ `HELLO`/`HELLO_RES` đọc được, phần sau bị dịch ký tự.

**Mật khẩu được băm** (máy server, PowerShell):

```powershell
docker exec netchat-db psql -U chat -d chat -c "SELECT username, left(password_hash, 30) FROM users"
```

**Lỗi database.** Trên máy server chạy `docker compose stop db`, thao tác trên app: request báo lỗi máy chủ, log ghi `mã=11`. Bật lại bằng `docker compose start db`.

### Đối chiếu khung hai phía

Chạy trong Ubuntu trên máy có repo. Client ở máy khác thì chép file `client/audit-<profile>.log` của máy đó sang trước.

**1. Dọn log cũ** (tắt app và server trước, vì log được ghi nối tiếp còn số `conn` đếm lại từ 1):

```bash
cd /mnt/c/github/net-chat
rm -f server/server.log client/audit-*.log
```

**2. Chạy lại server và app, thao tác thử, rồi đối chiếu:**

```bash
cd /mnt/c/github/net-chat
python3 tools/audit/merge.py server/server.log client/audit-1.log
```

In `LOST S->C ...` / `LOST C->S ...` cho khung gửi đi mà bên kia không nhận, rồi các dòng bất thường (`!!`); in "không có khung nào mất" nếu hai bên khớp. Chi tiết: protocol-v2.md mục 9.

## Chế độ phát triển giao diện

```powershell
cd c:\github\net-chat\client
npm run dev                             # cửa sổ 1: http://localhost:5173
npm run electron:dev -- --profile=1     # cửa sổ 2: Electron nạp dev server (HMR)
```

Không chạy `npm run dev` trước thì cửa sổ `electron:dev` trắng. Mở `http://localhost:5173` trong trình duyệt thì giao diện chạy **nhánh giả lập theo quy tắc của server** (không cần server; tài khoản thử `demo / demo123`).

Electron chạy lõi bằng `wsl.exe --exec`; `NETCHAT_CORE` đổi đường dẫn lõi, `NETCHAT_CORE_WSL=0` chạy thẳng không qua `wsl.exe`.

## Kiểm thử

| Lệnh (trong WSL) | Nội dung |
|---|---|
| `cd server && make test` | unit test C + integration test qua socket thật (83 test) |
| `cd server && make asan` | như trên với AddressSanitizer + UBSan |
| `cd client/native && make test` | lõi mạng với server thật: kết nối lại + `RESUME`, mã hóa trên dây, ghép/tách khung, log khung + `merge.py`, `PING`, chat 1-1 và tin offline (~70 s; cần DB, `make` trong `server/` trước) |
| `cd client/native && make asan` | như trên, lõi và server build với sanitizer |
| `cd client && npm run typecheck && npm run lint && npm run build` | giao diện (trên Windows) |
| `cd client && npm run test:contract` | nhánh giả lập khớp quy tắc của protocol (không cần server) |

Thử tay: `server/build/netchat-client` (client dòng lệnh), `python3 server/tests/demo_chat.py` (kịch bản demo).

## Đo tải (hiệu năng)

`tools/loadtest/loadtest.py` tăng dần số khách đồng thời (mỗi khách là một kết nối thật: `HELLO` + mã hóa, `LOGIN`, `PING`, `MSG_SEND` giữa từng cặp) và báo mức lớn nhất vẫn đạt ngưỡng. Chạy **trong WSL** (cùng nơi với server, để đọc CPU/RAM/fd của server qua `/proc`), chỉ cần Python 3:

```bash
python3 tools/loadtest/loadtest.py --port 9000 --out report/                 # mặc định: 50 → 5000 khách, mỗi mức giữ 15 giây
python3 tools/loadtest/loadtest.py --levels 1000,5000,9000 --msg-rate 0 --keep-going   # chỉ giữ kết nối + PING (giới hạn số kết nối)
python3 tools/loadtest/loadtest.py --levels 100,250,500,1000 --msg-rate 1 --hold 30     # có gửi tin (giới hạn thông lượng)
```

Mỗi mức đo: tỉ lệ kết nối/đăng nhập lỗi, độ trễ `LOGIN`, `PING`, `MSG_SEND` và độ trễ giao tin (p50/p95/p99), tin/giây, số kết nối bị rớt, CPU/RAM/fd của server. Mức "đạt" khi lỗi < `--max-fail-pct` (1%) và p95 < `--max-p95-ms` (1000 ms). `--out` ghi `results.json`, `results.csv` và `summary.md` (bảng dán thẳng vào báo cáo).

Lưu ý khi đo:

- **Hai giới hạn khác nhau.** Chỉ giữ kết nối thì server (một thread `epoll`) chịu được rất nhiều khách; có gửi tin thì mỗi `MSG_SEND` ghi PostgreSQL đồng bộ trong thread đó nên thông lượng bị chặn bởi độ trễ DB (cpu% của server thấp mà độ trễ cao là dấu hiệu này). Nên đo cả hai chế độ.
- **Giới hạn fd:** server mặc định theo `ulimit -n` của shell chạy nó; mỗi khách tốn một fd, script cảnh báo khi mức đo gần giới hạn. Muốn đo hơn, nâng `ulimit -n` trước khi chạy server.
- **Cùng máy:** bộ tạo tải, server và PostgreSQL chia sẻ CPU nên là cận dưới. Script đo độ trễ vòng lặp của chính nó và dừng, báo "bộ tạo tải quá tải" nếu nó mới là nút thắt (tăng `--procs` hoặc chạy trên máy khác).
- **Log:** server ghi mỗi khung ra file log (dòng một `write`); chạy lại với `NETCHAT_LOG=/dev/null` để thấy chi phí của log khi báo cáo.
- **Dữ liệu thử:** tài khoản `lt000000...` (đổi bằng `--prefix`) được tạo lần đầu rồi dùng lại; tin thử được lưu trong DB như tin thật (dùng `--msg-rate 0` để không ghi tin). Lần chạy đầu chậm hơn vì phải `REGISTER`.
- Tin thử là chat giữa người chưa kết bạn nên cần bản server đã cho phép nhắn người lạ (bản hiện tại của repo).

## Xử lý sự cố

| Triệu chứng | Cách xử lý |
|---|---|
| Đăng nhập báo không chạy được lõi mạng / "thiếu `wsl.exe` hoặc chưa build netchat-core" | Bật WSL (`wsl --install`), rồi build lõi: `make` trong `client/native` (trong WSL). Kiểm tra `client/native/build/netchat-core` có tồn tại. |
| "Không kết nối được máy chủ" | Server chưa chạy hoặc không ở cổng 9000. Trên máy client của LAN, kiểm tra IP trong `client/.env` và chạy `Test-NetConnection <IP> -Port 9000`. |
| Server báo lỗi DB / không khởi động | `docker compose up -d db`, rồi `docker compose ps` xem `netchat-db` đã `Up` chưa; kiểm tra `NETCHAT_DB`. |
| Cổng 9000 đã dùng | Tìm server cũ còn chạy (`pkill -x netchat-server`), hoặc chạy cổng khác (`./build/netchat-server 9001`) và đặt `NETCHAT_SERVER=<IP>:9001` ở client. |
| Lần kết nối đầu chậm vài giây | `wsl.exe` đang đánh thức WSL; các lần sau nhanh. |
| In dòng `wsl: Failed to translate '...'` | Vô hại: `wsl.exe` không dịch được một mục trong `PATH` của Windows; chỉ ra stderr, không lẫn dữ liệu. |
| `merge.py` báo `LOST` ngay cả khi không rớt mạng | Dòng cuối luồng của một kết nối vừa đóng có thể chưa tới; hoặc quên xóa `server.log` cũ (so với `conn_id` của lần chạy trước). |

## Tình trạng

- **Server**: đủ `REGISTER`, `LOGIN`, `RESUME`, `LOGOUT`, `CHANGE_PASSWORD`, `UPDATE_PROFILE`, bạn bè, chat 1-1, nhóm, tin offline (`EVT_OFFLINE_MSGS`, `OFFLINE_ACK`).
- **Lõi mạng C** (`client/native`): `HELLO`, mã hóa Caesar, khung `seq`/`ack`, `PING`, kết nối lại + `RESUME`, log khung. Chỉ có bản Linux (chạy trong WSL); bản Windows để dành.
- **Giao diện (trong Electron)** nối server thật cho: đăng ký/đăng nhập, bạn bè, người online, tìm người dùng để kết bạn (`USER_SEARCH`, cả người offline), chat 1-1, tin offline, nhóm, đổi tên/mật khẩu, trạng thái kết nối. Các phần **protocol không có** đã gỡ ở cả hai chế độ: bio/avatar, "online lần cuối", xóa tài khoản, chặn, hủy lời mời. Server và client ghi log hoạt động ra terminal và file (protocol-v2.md mục 9.6).
- Chưa có: gửi file/ảnh (hệ thống chỉ chuyển văn bản).
- Giới hạn đã biết: client không phát hiện được server bị treo (không kiểm tra `PONG`).
