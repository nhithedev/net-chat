# net-chat

Ứng dụng chat nhiều người dùng (Lập trình mạng). Phía mạng viết bằng C (server `epoll` + lõi mạng của client), giao diện React trong Electron.

```
React ──IPC──> Electron main ──pipe──> netchat-core (C, WSL) ──TCP:9000──> Server C (epoll, WSL) ──> PostgreSQL (Docker)
```

Đặc tả: [chuc-nang.md](chuc-nang.md) (chức năng), [protocol-v2.md](protocol-v2.md) (giao thức, log khung, lõi mạng).

## Yêu cầu

- Docker Desktop (PostgreSQL).
- WSL Ubuntu: `sudo apt install build-essential libpq-dev libssl-dev python3`. Server và lõi mạng đều là chương trình Linux nên **build và chạy trong WSL**.
- Node.js 22 trở lên (giao diện, Electron; chạy trên Windows; `npm run test:contract` dùng `--experimental-strip-types` của Node 22).
- Python 3 trên Windows chỉ cần nếu chạy `npm run check:activity`.

## Chạy nhanh (một lệnh)

Từ gốc repo, trong PowerShell (cần Docker Desktop đang chạy và đã cài các thứ ở mục trên):

```powershell
powershell -ExecutionPolicy Bypass -File .\dev.ps1                    # một cửa sổ Electron, profile "1"
powershell -ExecutionPolicy Bypass -File .\dev.ps1 -Profiles 1,2,3    # ba cửa sổ, ba tài khoản để thử chat với nhau
```

`dev.ps1` bật PostgreSQL, build server và lõi mạng trong WSL (`make`, chỉ build lại file đã đổi), chạy server (cổng 9000) và Vite (cổng 5173), rồi mở Electron. Đóng hết cửa sổ Electron hoặc nhấn Ctrl+C thì server và Vite do script mở được dừng, PostgreSQL để nguyên. Cổng 9000 hoặc 5173 đã có thứ chạy sẵn thì script dùng lại và không tắt nó. Log ghi vào `.devlogs/`.

| Tùy chọn | Việc |
|---|---|
| `-Profiles 1,2,3` | Mỗi profile một cửa sổ Electron, mặc định `1` (tên chỉ gồm `a-z`, `0-9`, `_`, `-`; nên dùng số cho gọn) |
| `-NoElectron` | Chỉ bật PostgreSQL, server, Vite (dùng khi muốn tự mở Electron hoặc mở trình duyệt) |
| `-Stop` | Dừng server và Vite còn sót, ví dụ khi lỡ đóng terminal giữa chừng |

Muốn tự làm từng bước (hoặc debug một thành phần) thì dùng mục dưới.

## Chạy toàn bộ từng bước

Ba việc, theo thứ tự. Đường dẫn dưới đây tính từ thư mục gốc của repo; trong WSL, ổ `C:` nằm ở `/mnt/c`.

**1. PostgreSQL và server (trong WSL)**

```bash
docker compose up -d db          # PostgreSQL :5432, tự nạp schema.sql lần đầu
cd server
make                             # build/netchat-server, build/netchat-client
rm -f server.log                 # conn_id bắt đầu lại từ 1 mỗi lần server chạy: xóa log cũ để đối chiếu cho đúng
./build/netchat-server [port]    # mặc định 9000; log khung ghi vào server.log (NETCHAT_LOG đổi đường dẫn)
```

`NETCHAT_DB` đổi chuỗi kết nối DB (mặc định `chat/chat@127.0.0.1:5432`).

**2. Lõi mạng của client (trong WSL)**

```bash
cd client/native
make                             # build/netchat-core
```

**3. Giao diện (Windows)**

```powershell
cd client
npm install
```

Chọn một trong hai cách chạy Electron (`--profile=<tên>` mỗi cửa sổ một tài khoản):

```powershell
# Cách A, phát triển (HMR): giữ một terminal chạy Vite, các terminal khác mở cửa sổ
npm run dev                                  # terminal 1: http://localhost:5173
npm run electron:dev -- --profile=1          # terminal 2: electron:dev nạp http://localhost:5173
npm run electron:dev -- --profile=2          # terminal 3: cửa sổ thứ hai, tài khoản khác

# Cách B, bản build (không cần dev server, có CSP)
npm run build                                # tạo client/dist
npx electron . --profile=1
npx electron . --profile=2
```

`electron:dev` đặt `ELECTRON_DEV=1` nên **luôn nạp dev server**; không chạy `npm run dev` trước thì cửa sổ trắng. `npx electron .` (không có biến đó) nạp `dist/index.html`.

Mỗi `--profile=<tên>` có thư mục dữ liệu riêng (`%APPDATA%\netchat-<tên>`) và file log khung riêng (`audit-<tên>.log`), nên chạy được nhiều tài khoản thật trên một máy. Electron chạy lõi bằng `wsl.exe --exec`; `NETCHAT_CORE` đổi đường dẫn lõi, `NETCHAT_CORE_WSL=0` chạy thẳng không qua `wsl.exe`.

`npm run dev` mở giao diện trong trình duyệt với **nhánh giả lập chạy theo quy tắc của server** (không cần server; tài khoản thử `demo / demo123`; quy tắc được kiểm bằng `npm run test:contract`).

## Đối chiếu log khung

Trong WSL, sau một lượt thử (đã `rm server.log` trước khi bật server):

```bash
python3 tools/audit/merge.py server/server.log /mnt/c/Users/<bạn>/AppData/Roaming/netchat-an/audit-an.log
```

In `LOST S->C ...` / `LOST C->S ...` cho khung gửi đi mà bên kia không nhận, rồi các dòng bất thường (`!!`); in "không có khung nào mất" nếu hai bên khớp. Cùng log đó hiện ở thẻ "Mạng" của panel log trong giao diện (nút "Bật log hoạt động" ở trang tài khoản). Chi tiết: protocol-v2.md mục 9.

Thẻ "Hoạt động" của panel (việc nghiệp vụ của chính client đó) đối chiếu với `server.log` bằng nút tải xuống ở thẻ này (xuất `activity.json`):

```bash
python3 tools/audit/activity_check.py server/server.log activity.json   # in thiếu/thừa; thoát mã 1 nếu lệch
python3 tools/audit/activity_check.py --static                          # bảng sự kiện còn khớp mã server không
```

## Kiểm thử

| Lệnh (trong WSL) | Nội dung |
|---|---|
| `cd server && make test` | unit test C + integration test qua socket thật (80 test) |
| `cd server && make asan` | như trên với AddressSanitizer + UBSan |
| `cd client/native && make test` | lõi mạng với server thật: kết nối lại + `RESUME`, mã hóa trên dây, ghép/tách khung, log khung + `merge.py`, `PING`, chat 1-1 và tin offline (~70 s; cần DB, `make` trong `server/` trước) |
| `cd client/native && make asan` | như trên, lõi và server build với sanitizer |
| `cd client && npm run typecheck && npm run lint && npm run build` | giao diện (trên Windows) |
| `cd client && npm run test:contract && npm run check:activity` | nhánh giả lập khớp quy tắc của protocol, ánh xạ lưu lượng → log hoạt động, bảng sự kiện khớp mã server (74 test, không cần server; `check:activity` cần `python` trên Windows) |

Thử tay: `server/build/netchat-client` (client dòng lệnh), `python3 server/tests/demo_chat.py` (kịch bản demo).

## Xử lý sự cố

| Triệu chứng | Cách xử lý |
|---|---|
| Đăng nhập báo không chạy được lõi mạng / "thiếu `wsl.exe` hoặc chưa build netchat-core" | Bật WSL (`wsl --install`), rồi build lõi: `make` trong `client/native` (trong WSL). Kiểm tra `client/native/build/netchat-core` có tồn tại. |
| "Không kết nối được máy chủ" | Server chưa chạy hoặc không ở cổng 9000. Chạy server (bước 1) và thử lại. |
| Server báo lỗi DB / không khởi động | `docker compose up -d db`, rồi `docker compose ps` xem `netchat-db` đã `Up` chưa; kiểm tra `NETCHAT_DB`. |
| Cổng 9000 đã dùng | Chạy server với cổng khác (`./build/netchat-server 9001`); Electron mặc định kết nối 9000 (`window.netchat.connect({ port })`). |
| Lần kết nối đầu chậm vài giây | `wsl.exe` đang đánh thức WSL; các lần sau nhanh. |
| In dòng `wsl: Failed to translate '...'` | Vô hại: `wsl.exe` không dịch được một mục trong `PATH` của Windows; chỉ ra stderr, không lẫn dữ liệu. |
| `merge.py` báo `LOST` ngay cả khi không rớt mạng | Dòng cuối luồng của một kết nối vừa đóng có thể chưa tới; hoặc quên xóa `server.log` cũ (so với `conn_id` của lần chạy trước). |

## Tình trạng

- **Server**: đủ `REGISTER`, `LOGIN`, `RESUME`, `LOGOUT`, `CHANGE_PASSWORD`, `UPDATE_PROFILE`, bạn bè, chat 1-1, nhóm, tin offline (`EVT_OFFLINE_MSGS`, `OFFLINE_ACK`).
- **Lõi mạng C** (`client/native`): `HELLO`, mã hóa Caesar, khung `seq`/`ack`, `PING`, kết nối lại + `RESUME`, log khung. Chỉ có bản Linux (chạy trong WSL); bản Windows để dành.
- **Giao diện (trong Electron)** nối server thật cho: đăng ký/đăng nhập, bạn bè, người online, tìm người dùng để kết bạn (`USER_SEARCH`, cả người offline), chat 1-1, tin offline, nhóm, đổi tên/mật khẩu, trạng thái kết nối, thẻ "Mạng". Các phần **protocol không có** đã gỡ ở cả hai chế độ: bio/avatar, "online lần cuối", xóa tài khoản, chặn, hủy lời mời. Thẻ "Hoạt động" suy ra từ lưu lượng thật (protocol-v2.md mục 9.6).
- Chưa có: gửi file/ảnh (hệ thống chỉ chuyển văn bản).
