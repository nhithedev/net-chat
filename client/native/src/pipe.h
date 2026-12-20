/*
 * pipe.h - đường ống giữa Electron main và lõi (protocol-v2.md mục 10.3).
 *
 * Ống dẫn là luồng byte nên dùng khung  [uint32 BE length][uint8 kind][body]
 * (length = 1 + độ dài body). Đây là nơi DUY NHẤT trong lõi biết stdin/stdout.
 */
#ifndef PIPE_H
#define PIPE_H

#include <stddef.h>
#include <stdint.h>

/* main -> lõi */
#define PK_SEND   0x01     /* JSON gửi lên server */
#define PK_CTRL   0x02     /* lệnh điều khiển (connect, close, set_session) */
/* lõi -> main */
#define PK_RECV   0x81     /* JSON server gửi về, đã giải mã */
#define PK_STATUS 0x82     /* trạng thái kết nối */
#define PK_AUDIT  0x84     /* một dòng log khung */

/*
 * Chờ một khung từ stdin tối đa timeout_ms (âm = chờ mãi). Chỉ gọi từ MỘT thread.
 * Trả 1: có khung (*body trỏ vào bộ đệm riêng, có '\0' ở cuối, hợp lệ tới lần gọi sau);
 *       0: hết giờ; -1: stdin đã đóng hoặc khung hỏng (lõi nên thoát).
 */
int pipe_next(int timeout_ms, uint8_t *kind, char **body, size_t *len);

/* Ghi một khung ra stdout (an toàn khi nhiều thread gọi). Trả 0 hoặc -1. */
int pipe_send(uint8_t kind, const char *body, size_t len);

#endif /* PIPE_H */
