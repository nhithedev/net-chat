/*
 * framelog.h - ghi log từng khung ra file, để server và client đối chiếu với nhau
 * xem khung nào đã gửi mà bên kia không nhận (protocol-v2.md mục 9).
 *
 * Mỗi dòng: "<YYYY-MM-DD HH:MM:SS.mmm> conn=<n> <nội dung>". Dòng khung:
 *   TX seq=5 ack=4 len=89 type=EVT_MSG     vừa đưa vào hàng đợi gửi
 *   RX seq=5 ack=4 len=89 type=MSG_SEND    vừa nhận đủ một khung
 * `conn` luôn là conn_id do SERVER cấp (client lấy từ HELLO_RES), nên hai file log
 * ghép được với nhau theo (conn, seq). Dòng bất thường kết thúc bằng " !!".
 *
 * Dùng chung cho server và lõi client. Chưa mở file và chưa có sink thì mọi hàm ghi không làm gì.
 */
#ifndef FRAMELOG_H
#define FRAMELOG_H

#include <stddef.h>
#include <stdint.h>

void framelog_open(const char *path);      /* nối thêm vào file; NULL hoặc lỗi = tắt */
void framelog_close(void);

/*
 * Đăng ký hàm nhận thêm một bản của mỗi dòng log (dạng "<thời gian> conn=... ...", không có
 * '\n'), dù đã mở file hay chưa. Lõi client dùng để gửi dòng log về Electron main. Server không
 * đăng ký nên hành vi không đổi. fn có thể bị gọi từ nhiều thread. NULL = bỏ.
 */
void framelog_set_sink(void (*fn)(const char *line));

/* "YYYY-MM-DD HH:MM:SS.mmm" (đồng hồ hệ thống), buf cần >= 32 byte. */
void framelog_stamp(char *buf, size_t cap);

/* Ghi một dòng "<thời gian> <text>". */
void framelog_text(const char *text);

/*
 * Ghi dòng khung; what = "TX", "RX" hoặc "DROP" (khung bị bỏ, không có seq).
 * payload là bản RÕ (TX: trước khi mã hóa, RX: sau khi giải mã), dùng để lấy "type".
 */
void framelog_frame(uint64_t conn, const char *what, uint32_t seq, uint32_t ack,
                    const char *payload, uint32_t len);

#endif /* FRAMELOG_H */
