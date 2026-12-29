# Testscript net-chat

Kịch bản kiểm thử cho 21 chức năng trong bảng phân công (26 điểm). Mỗi ca ghi thao tác, kết quả mong đợi và chỗ để đánh dấu. Mỗi chức năng một file.

**Thứ tự chạy:** A1 → A11, **N10**, N1 → N4, **N7**, **N8**, N5, N6, N9. N10 chạy ngay sau A11 vì nó đối chiếu log của các ca trước, mà N2 thì khởi động lại server. N7 và N8 chạy trước N5 và N6 vì cần nhóm còn đủ ba người. Muốn chạy riêng một file thì dựng đúng phần **Điều kiện** ở đầu file đó.

| Mã | Chức năng | Điểm | Mã | Chức năng | Điểm |
|---|---|---|---|---|---|
| | **Mai Trần Phương Anh** | **14** | | **Phạm Yến Nhi** | **12** |
| [A1](A01-vao-ra-socket.md) | Cơ chế vào/ra socket | 2 | [N1](N01-xu-ly-truyen-dong.md) | Xử lý truyền dòng | 1 |
| [A2](A02-dang-ky.md) | Đăng ký tài khoản | 2 | [N2](N02-ngat-khoi-phuc-ket-noi.md) | Ngắt và khôi phục kết nối | 1 |
| [A3](A03-dang-nhap.md) | Đăng nhập | 2 | [N3](N03-tao-nhom.md) | Tạo nhóm chat | 1 |
| [A4](A04-dang-xuat.md) | Đăng xuất | 1 | [N4](N04-them-nguoi-vao-nhom.md) | Thêm người vào nhóm | 1 |
| [A5](A05-danh-sach-online.md) | Danh sách người dùng online | 1 | [N5](N05-xoa-nguoi-khoi-nhom.md) | Xóa người khỏi nhóm | 1 |
| [A6](A06-moi-ket-ban.md) | Gửi lời mời kết bạn | 1 | [N6](N06-roi-nhom.md) | Rời nhóm chat | 1 |
| [A7](A07-chap-nhan-tu-choi-ket-ban.md) | Chấp nhận/từ chối lời mời | 1 | [N7](N07-nhan-tin-nhom.md) | Gửi nhận tin trong nhóm | 1 |
| [A8](A08-huy-ket-ban.md) | Hủy kết bạn | 1 | [N8](N08-thanh-vien-lich-su-nhom.md) | Danh sách thành viên và lịch sử tin nhóm | 1 |
| [A9](A09-danh-sach-ban-be.md) | Danh sách bạn bè và trạng thái | 1 | [N9](N09-giao-dien.md) | Giao diện đồ họa | 3 |
| [A10](A10-nhan-tin-1-1.md) | Nhắn tin giữa 2 người | 1 | [N10](N10-ghi-log.md) | Ghi log hoạt động | 1 |
| [A11](A11-tin-nhan-ngoai-tuyen.md) | Xử lý tin nhắn ngoại tuyến | 1 | | | |

## 0. Chuẩn bị

### 0.1 Build

```bash
cd ~/prj_ltm/net-chat
docker compose up -d db
make -C server all build/netchat-server-fast
make -C client/native
(cd client && npm install && npm run build)
```

### 0.2 Mở các terminal

Mỗi khối là một terminal, bắt đầu từ `~/prj_ltm/net-chat`. Xóa log cũ **trước khi** mở server và Electron, vì số `conn` đếm lại từ 1 mỗi lần server chạy.

```bash
# T1: server
rm -f server/server.log client/audit-*.log
cd server && ./build/netchat-server
```

```bash
# T2: ba cửa sổ. Mở lần lượt, cửa sổ 3 mở SAU CÙNG (ca N2 dựa vào thứ tự này)
cd client
npx electron . --profile=1 &
npx electron . --profile=2 &
npx electron . --profile=3 &
```

```bash
# T3: lệnh kiểm chứng. Dán hai hàm này trước
q() { docker exec netchat-db psql -U chat -d chat -c "$1"; }          # xem database
slog() { grep -vE ' (TX|RX) seq|PING' server/server.log | tail -"${1:-15}"; }   # log hoạt động của server
```

### 0.3 Dữ liệu test

| Vai | Cửa sổ | Tên hiển thị | Tên đăng nhập | Mật khẩu |
|---|---|---|---|---|
| An | 1 | An | `an01` | `123456` |
| Bình | 2 | Bình | `binh01` | `123456` |
| Chi | 3 | Chi | `chi01` | `123456` |

Tài khoản nằm lại trong database, nên mỗi lần chạy lại hãy đổi số đuôi (`02`, `03`...) ở mọi chỗ, kể cả trong câu SQL.

### 0.4 Test tự động

Một số ca không tạo được từ giao diện (ví dụ người không phải chủ nhóm vẫn gửi lệnh đuổi), nên dùng test có sẵn trong repo. Để không đổ tài khoản rác vào database demo, chạy chúng trên database riêng. Mở terminal T4:

```bash
# T4
cd ~/prj_ltm/net-chat/server
docker exec netchat-db psql -U chat -d chat -c "CREATE DATABASE chat_test"
docker exec -i netchat-db psql -q -U chat -d chat_test < ../schema.sql
export NETCHAT_DB="host=127.0.0.1 port=5432 dbname=chat_test user=chat password=chat"
t() { python3 -I tests/integration.py build/netchat-server build/netchat-server-fast "$@"; }
```

Gọi `t <Lớp>.<tên test>`; đạt khi dòng cuối là `OK`. Test tự mở server ở cổng trống nên không ảnh hưởng server ở T1.

Riêng `AuthTest.test_resume_expired_token` luôn sửa trực tiếp database `chat`, nên sẽ báo sai khi dùng `chat_test`. Chạy riêng nó bằng `(unset NETCHAT_DB; t AuthTest.test_resume_expired_token)`.

Xong hết thì xóa: `docker exec netchat-db psql -U chat -d chat -c "DROP DATABASE chat_test"`.

### 0.5 Quy ước

- Cột **KQ**: ghi `Đ` (đạt) hoặc `K` (không đạt), kèm mô tả ở [mục 1](#1-tổng-hợp-kết-quả).
- "Toast" là thông báo nổi, tự ẩn sau vài giây.
- Dòng log trong tài liệu đã bỏ phần thời gian và `conn=<số>` ở đầu.

---

## 1. Tổng hợp kết quả

Người chạy: ........................ Ngày: ........................ Phiên bản (`git rev-parse --short HEAD`): ........................

| Chức năng | Số ca | Đạt | Không đạt | Chức năng | Số ca | Đạt | Không đạt |
|---|---|---|---|---|---|---|---|
| A1 | 7 | | | N1 | 8 | | |
| A2 | 6 | | | N2 | 14 | | |
| A3 | 7 | | | N3 | 5 | | |
| A4 | 5 | | | N4 | 7 | | |
| A5 | 4 | | | N5 | 7 | | |
| A6 | 8 | | | N6 | 5 | | |
| A7 | 6 | | | N7 | 4 | | |
| A8 | 5 | | | N8 | 5 | | |
| A9 | 5 | | | N9 | 11 | | |
| A10 | 7 | | | N10 | 6 | | |
| A11 | 8 | | | | | | |
| **Cộng** | **68** | | | **Cộng** | **72** | | |

Ca không đạt:

| Mã | Kết quả thực tế | Ghi chú (dòng log, ảnh chụp) |
|---|---|---|
| | | |
| | | |
