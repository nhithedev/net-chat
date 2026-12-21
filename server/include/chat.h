/*
 * chat.h - handler nghiệp vụ: danh sách online, bạn bè, chat 1-1, tin offline
 *          (protocol-v2.md mục 5.2, 5.3, 5.4), cùng các helper dùng chung với group.c.
 *
 * Gọi chat_init() một lần lúc khởi động (sau auth_init). auth.c gọi
 * chat_on_login / chat_on_disconnect để báo bạn bè khi trạng thái online đổi.
 */
#ifndef CHAT_H
#define CHAT_H

#include "msg.h"
#include "store.h"

#define CHAT_TEXT_MAX_BYTES  4000       /* nội dung một tin, tính theo byte */
#define CHAT_HISTORY_LIMIT   50         /* số tin tối đa trong lịch sử trả về */

void chat_init(void);

/* ----------------------------------------------- helper cho handler (chat.c, group.c) */

/* Đẩy event cho u nếu u có kết nối còn mở. true = đã đưa vào hàng đợi gửi.
 * Luôn nhận sở hữu d; d NULL (hết bộ nhớ) thì không gửi gì. */
bool chat_push_to(const store_user_t *u, const char *evt, json_builder_t *d);

/* Đọc data[key] là username, chuẩn hóa chữ thường vào out (STORE_USERNAME_MAX + 1 byte). */
bool chat_get_user(const msg_request_t *req, const char *key, char *out);

/* Kiểm tra nội dung tin: quá CHAT_TEXT_MAX_BYTES -> ERR_TOO_LARGE; rỗng hoặc UTF-8 hỏng ->
 * ERR_BAD_REQUEST. Sai thì đã trả lỗi và trả false. */
bool chat_check_text(net_conn_t *c, const msg_request_t *req, const char *text);

/* Tìm user `name` (-> ERR_NOT_FOUND) / bạn của người gửi (-> ERR_NOT_FRIENDS). Không được thì
 * đã trả lỗi và trả NULL. Chat 1-1 chỉ cần chat_find_user; chat_friend dành cho GROUP_INVITE. */
store_user_t *chat_find_user(net_conn_t *c, const msg_request_t *req, const char *name);
store_user_t *chat_friend(net_conn_t *c, const msg_request_t *req, const char *name);

/*
 * Kết quả của một hàm store_*: OK thì trả true; không thì đã trả lỗi và trả false.
 * NOT_FOUND -> ERR_NOT_FOUND, EXISTS -> ERR_ALREADY_EXISTS, FULL -> ERR_TOO_LARGE, ERROR ->
 * ERR_INTERNAL. `msg` (NULL = mặc định) là lời nhắn cho ba lỗi đầu.
 */
bool chat_store_ok(net_conn_t *c, const msg_request_t *req, store_status_t st, const char *msg);

/* Callback cho store_*_each: thêm {username, display_name, online} vào mảng JSON `ud`. */
void chat_user_cb(const char *username, const char *display_name, void *ud);

/* Một tin {msg_id, from, text, ts}; caller gắn thêm trường rồi đưa đi (có thể NULL nếu hết bộ nhớ). */
json_builder_t *chat_msg_json(long long msg_id, const char *from, const char *text,
                              long long ts_ms);

/* Thêm một tin vào mảng JSON `ud` (dùng cho store_*_history). */
void chat_history_cb(long long msg_id, const char *from, const char *text,
                     long long ts_ms, void *ud);

/*
 * Đẩy EVT_OFFLINE_MSGS: tối đa 100 tin chưa giao của u (protocol-v2 5.6).
 * always = true thì đẩy cả khi rỗng (ngay sau LOGIN/RESUME).
 */
void chat_send_offline(store_user_t *u, bool always);

/* Vừa đăng nhập thành công: EVT_USER_ONLINE cho bạn bè đang online. */
void chat_on_login(store_user_t *u);

/*
 * Kết nối đã xác thực của u vừa đóng: EVT_USER_OFFLINE cho bạn bè đang online,
 * EVT_PEER_DISCONNECTED cho ai đang mở chat 1-1 với u (kể cả người chưa kết bạn).
 */
void chat_on_disconnect(store_user_t *u);

#endif /* CHAT_H */
