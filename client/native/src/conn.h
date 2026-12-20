/*
 * conn.h - kết nối TCP tới server: mọi lời gọi socket của lõi nằm ở đây
 * (để sau này port sang Winsock chỉ phải sửa conn.c).
 *
 * Một conn_t là một kết nối: số thứ tự khung riêng (seq/ack bắt đầu lại từ 1,
 * protocol-v2 mục 4.3), bộ ghép khung nhận, và cờ mã hóa. Mã hóa chỉ bật sau
 * HELLO_RES (conn_set_cipher), HELLO và HELLO_RES luôn ở dạng rõ.
 *
 * Log khung (protocol-v2 mục 9) dùng conn_id do SERVER cấp, mà client chỉ biết sau
 * HELLO_RES. Dòng TX/RX của chính HELLO được giữ lại tới khi conn_set_id.
 */
#ifndef CONN_H
#define CONN_H

#include <stddef.h>
#include <stdint.h>

#include "frame.h"

#define CONN_DEFER_MAX 4

typedef struct {
    int      kind;               /* 0 = TX, 1 = RX */
    uint32_t seq, ack, len;
    char     head[64];           /* đầu payload, đủ để lấy "type" */
} conn_deferred_t;

typedef struct {
    int             fd;          /* -1 = chưa/không mở */
    int             cipher;
    uint64_t        id;          /* conn_id của server; 0 = chưa biết */
    uint32_t        tx_seq;
    uint32_t        rx_last;     /* đọc/ghi bằng __atomic: thread TX đọc để điền ack */
    frame_decoder_t dec;
    conn_deferred_t defer[CONN_DEFER_MAX];
    int             ndefer;
} conn_t;

/* Mở kết nối TCP (TCP_NODELAY, SO_KEEPALIVE). Trả fd hoặc -1 (errno/mô tả ở err). */
int  conn_connect(const char *host, int port, int timeout_ms, char *err, size_t errcap);

/* Gắn fd vừa mở vào c và đặt lại seq/ack. */
void conn_attach(conn_t *c, int fd);

/* Ngắt chiều đọc/ghi để đánh thức thread đang recv (gọi được từ thread khác). */
void conn_shutdown(conn_t *c);

/* Ghi dòng CLOSE tổng kết (nếu biết conn_id), đóng fd, giải phóng bộ ghép khung. */
void conn_close(conn_t *c);

void conn_set_cipher(conn_t *c, int on);
void conn_set_id(conn_t *c, uint64_t id);      /* ghi các dòng log đang giữ */

/*
 * Gửi một khung: gán seq, điền ack, ghi log TX (trước khi mã hóa), mã hóa, send lặp tới hết.
 * Trả 0, -1 (lỗi socket) hoặc -2 (payload ngoài 1..65536 byte; chưa dùng seq).
 */
int  conn_send(conn_t *c, const char *payload, uint32_t len);

/* Ghi dòng DROP cho khung bị bỏ vì kết nối không mở (chưa có seq). */
void conn_log_drop(const conn_t *c, const char *payload, uint32_t len);

/*
 * Đọc thêm byte vào bộ ghép khung, chờ tối đa timeout_ms (âm = chờ mãi).
 * Trả số byte > 0; 0 = server đóng; -1 = lỗi; -2 = hết giờ.
 */
int  conn_recv(conn_t *c, int timeout_ms);

/*
 * Lấy một khung đã giải mã và đã ghi log RX. Khung có seq cũ (DUP) bị bỏ, nhảy cóc (GAP)
 * vẫn được trả. Trả 1 (có khung, *payload trỏ vào bộ đệm, có '\0' sau), 0 (chưa đủ), -1 (lỗi khung).
 */
int  conn_next(conn_t *c, char **payload, uint32_t *len);

/* Ghi một dòng hoạt động "conn=<id> ...". */
void conn_log(const conn_t *c, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

#endif /* CONN_H */
