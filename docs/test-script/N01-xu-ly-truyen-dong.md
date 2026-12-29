# N1. Xử lý truyền dòng (1 điểm)

**Phụ trách:** Phạm Yến Nhi. **Chuẩn bị:** mở terminal, dữ liệu test và các hàm `q`, `slog`, `t` theo [README](README.md#0-chuẩn-bị).

**Mục tiêu:** TCP là luồng byte không có ranh giới, nên phải tự đóng khung `[length 4B][seq 4B][ack 4B][payload]`, ghép được khung bị cắt và tách được khung bị dính.
**Mã nguồn:** `common/frame.c` (`frame_encode`, `frame_decoder_next`), `common/cipher.c`.
**Điều kiện:** server chạy ở cổng 9000. Chạy ở T3; script in số `conn` để tìm trong log.

| Mã | Thao tác | Kết quả mong đợi | KQ |
|---|---|---|---|
| N1.1 | `python3 tools/demo/raw_demo.py hex` | In header tách ra `length`, `seq`, `ack`; payload của `PING` không đọc được thành chữ (`~%w\|sh%=%SLQJ%...`), bản giải mã là `{"type":"PING","id":"c-1"}` | |
| N1.2 | `python3 tools/demo/raw_demo.py cat` | Gửi 5, 15 rồi 20 byte, cách nhau 1 giây (mảnh đầu cắt giữa header). Chỉ có **một** `PONG`, sau mảnh cuối | |
| N1.3 | `python3 tools/demo/raw_demo.py dinh` | Gửi 5 khung (190 byte) trong một lần `send`, nhận đủ 5 `PONG` từ `c-1` đến `c-5` đúng thứ tự | |
| N1.4 | `python3 tools/demo/raw_demo.py seq` | Khung trùng `seq=2` không có phản hồi; khung `seq=6` vẫn được trả lời | |
| N1.5 | `grep -E 'DUP\|GAP' server/server.log` | `DUP seq=2 (đã nhận tới 2), bỏ khung !!` và `GAP expected=3 got=6 missing=3 !!` | |
| N1.6 | `python3 tools/demo/raw_demo.py sai` | Gửi `GET / HTTP/1.1`: nhận mã lỗi 10, server đóng kết nối đó; kết nối khác vẫn nhận `PONG` | |
| N1.7 | `python3 tools/demo/raw_demo.py spam` | Gửi 40 message một lúc: khoảng 20 được xử lý, phần còn lại nhận mã lỗi 9 "Gửi quá nhanh" | |
| N1.8 | T4: `t NetTest.test_header_split_byte_by_byte NetTest.test_max_size_payload_accepted NetTest.test_zero_length_is_protocol_error_and_closes NetTest.test_oversize_length_is_protocol_error_and_closes` | `OK`: gửi từng byte vẫn ghép đúng; payload 65536 byte được nhận; `length` = 0 hoặc 65537 thì báo lỗi và đóng | |

---

Trước: [A11](A11-ghi-log.md) · Tiếp theo: [N2](N02-ngat-khoi-phuc-ket-noi.md)
