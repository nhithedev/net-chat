# N9. Giao diện đồ họa (3 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Mã nguồn:** `client/src/` (React), `client/electron/` (cửa sổ và cầu nối tới lõi mạng).
**Điều kiện:** An và Bình là bạn, đều online. Các hộp thoại và thông báo của từng chức năng đã được kiểm ở những ca trên; phần này kiểm giao diện nói chung.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N9.1 | Xem màn chính của An | Bên trái: tên và avatar của mình, ba tab **Tin nhắn**, **Bạn bè**, **Khám phá**, ô tìm kiếm, danh sách. Bên phải: khung chat. Chữ tiếng Việt không lỗi | |
| N9.2 | Mở hai cửa sổ với `--profile=1` và `--profile=2` | Mỗi cửa sổ một tài khoản riêng; tiêu đề có "Profile 1", "Profile 2" | |
| N9.3 | Tab **Tin nhắn** khi có cả chat 1-1 và nhóm | Cuộc có tin mới nhất nằm trên cùng; mỗi dòng có tên, tin cuối, giờ, số chưa đọc | |
| N9.4 | An gửi hơn 20 tin ngắn (chậm hơn 20 tin mỗi giây) | Khung chat tự cuộn xuống tin mới; tin gửi liền nhau được gom thành cụm | |
| N9.5 | Kéo cửa sổ hẹp dưới 760 px khi đang mở chat | Chuyển sang một cột, chỉ hiện khung chat; đóng cuộc trò chuyện thì hiện lại danh sách | |
| N9.6 | Nhấn **Ctrl+R** khi đang đăng nhập | Trang tải lại, vẫn đăng nhập, không phải nhập mật khẩu; `slog 5` không có kết nối mới | |
| N9.7 | Avatar → **Sửa hồ sơ** (biểu tượng bút) → đổi tên hiển thị → **Lưu thay đổi** | Toast "Đã lưu thay đổi hồ sơ."; tên mới hiện ở màn chính | |
| N9.8 | Avatar → **Đổi mật khẩu**, nhập sai mật khẩu cũ → **Cập nhật** | "Mật khẩu cũ chưa chính xác." | |
| N9.9 | Đổi mật khẩu đúng cách, đăng xuất, đăng nhập bằng mật khẩu mới | Toast "Đã đổi mật khẩu."; mật khẩu mới vào được, mật khẩu cũ thì không | |
| N9.10 | Tắt server, ở màn đăng nhập bấm **Đăng nhập** | "Không kết nối được máy chủ. Hãy kiểm tra server đang chạy."; ứng dụng không treo | |
| N9.11 | T3: `grep -rE "node:net\|fetch\(\|WebSocket\|XMLHttpRequest" client/src client/electron` | Không có kết quả: giao diện không tự mở kết nối mạng, mọi thứ đi qua lõi C | |

---

Trước: [N8](N08-tin-nhan-offline.md)
