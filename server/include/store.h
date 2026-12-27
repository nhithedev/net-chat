/*
 * store.h - nơi lưu user, token, bạn bè, tin nhắn và nhóm, lưu trong PostgreSQL
 * (schema.sql), tự nối lại khi mất kết nối. Handler chỉ gọi các hàm dưới đây, không biết SQL.
 * User đã tải được giữ trong cache RAM để con trỏ store_user_t* ổn định và
 * để có chỗ đặt trường `conn` (trạng thái online, không lưu vào DB).
 *
 * Một thread, không lock (xem net.h).
 */
#ifndef STORE_H
#define STORE_H

#include <stdbool.h>
#include <stddef.h>

#include "net.h"

#define STORE_USERNAME_MAX   20         /* username 3..20 ký tự, chữ thường */
#define STORE_SALT_HEX_LEN   32         /* 16 byte ngẫu nhiên */
#define STORE_HASH_HEX_LEN   64         /* SHA-256 */
#define STORE_TOKEN_HEX_LEN  64         /* 32 byte ngẫu nhiên (protocol 4.2) */
#define STORE_RESUME_HOLD_S  60         /* giữ phiên sau khi mất kết nối (protocol 4.2) */
#define STORE_GROUP_MAX      100        /* số thành viên (kể cả đang được mời) tối đa của nhóm */

typedef struct {
    long long    id;                    /* users.id trong DB */
    char         chat_with[STORE_USERNAME_MAX + 1];         /* đang mở chat 1-1 với ai ("" = không ai) */
    long long    offline_sent;          /* msg_id lớn nhất trong batch EVT_OFFLINE_MSGS vừa gửi */
    char         username[STORE_USERNAME_MAX + 1];          /* chữ thường, 3..20 */
    char         display_name[121];     /* 1..30 ký tự UTF-8 (tối đa 120 byte) */
    char         salt[STORE_SALT_HEX_LEN + 1]; /* salt riêng cho mỗi user, hex */
    char         hash[STORE_HASH_HEX_LEN + 1];
    net_conn_t  *conn;                  /* kết nối đang đăng nhập, NULL = offline */
    unsigned     online_hash;           /* ONLINE_LIST lần ghi log gần nhất */
    net_conn_t  *online_conn;
    bool         logged_out;            /* đã LOGOUT: đóng kết nối thì không giữ phiên */
} store_user_t;

typedef enum {
    STORE_OK = 0,
    STORE_EXISTS,                       /* username đã dùng */
    STORE_ERROR,                        /* hết bộ nhớ, lỗi sinh ngẫu nhiên... */
    STORE_NOT_FOUND,                    /* không có user / lời mời / quan hệ tương ứng */
    STORE_FULL                          /* nhóm đã đủ STORE_GROUP_MAX người */
} store_status_t;

/* Có lệnh SQL nào lỗi (mất database...) kể từ lần xóa gần nhất không. Dùng để không trả lời
 * nhầm "thành công" / "không tìm thấy" khi thật ra không đọc được dữ liệu. */
bool store_failed(void);
void store_clear_failed(void);

/* Tạo user; mật khẩu được băm SHA-256 + salt riêng, không lưu bản rõ. */
store_status_t store_user_create(const char *username, const char *display_name,
                                 const char *password);

/* Trả NULL nếu không có (hoặc lỗi DB). Con trỏ giữ hợp lệ tới store_shutdown. */
store_user_t *store_user_find(const char *username);

/* u có kết nối còn mở (đang nhận được event)? Kết nối đang đóng dở tính là offline. NULL = false. */
bool store_user_online(const store_user_t *u);

/* Mật khẩu nhập vào có đúng không? */
bool store_user_check_password(const store_user_t *u, const char *password);

/* Đổi mật khẩu (salt mới) / tên hiển thị của u, cả trong DB lẫn cache. */
bool store_user_set_password(store_user_t *u, const char *password);
bool store_user_set_display_name(store_user_t *u, const char *display_name);

/*
 * Sinh token ngẫu nhiên gắn với user để dùng cho RESUME sau này, ghi vào token_out (cần
 * STORE_TOKEN_HEX_LEN + 1 byte). Trả false nếu lỗi.
 */
bool store_token_create(const store_user_t *u, char *token_out);

/*
 * RESUME (protocol 4.2): token còn hạn thì trả user của nó và gia hạn lại (1 ngày,
 * vì kết nối mới đã thành kết nối đang mở). NULL nếu token sai, đã hết hạn hoặc lỗi DB.
 */
store_user_t *store_token_resume(const char *token);

/* LOGOUT: hủy mọi token của u (không RESUME được nữa). */
void store_token_revoke(const store_user_t *u);

/*
 * Kết nối của u vừa đóng: mọi token của u chỉ còn dùng được thêm STORE_RESUME_HOLD_S
 * giây (token hết hạn sớm hơn thì giữ nguyên). Gọi từ on_close.
 */
void store_token_hold(const store_user_t *u);

/* ---------------------------------------------------------------- bạn bè */

typedef void (*store_user_cb)(const char *username, const char *display_name,
                              void *ud);

/* STORE_OK | STORE_EXISTS (đã là bạn / đã có lời mời chờ) | STORE_NOT_FOUND (không có `to`). */
store_status_t store_friend_request(const char *from, const char *to);
/* `me` chấp nhận / từ chối lời mời của `from`. NOT_FOUND nếu không có lời mời chờ. */
store_status_t store_friend_accept(const char *me, const char *from);
store_status_t store_friend_reject(const char *me, const char *from);
/* Hủy kết bạn. NOT_FOUND nếu vốn không phải bạn. */
store_status_t store_friend_remove(const char *me, const char *other);

bool store_are_friends(const char *a, const char *b);

/* Duyệt bạn bè / lời mời đến / lời mời đã gửi của `me`, theo username tăng dần. */
void store_friends_each(const char *me, store_user_cb cb, void *ud);
void store_pending_in_each(const char *me, store_user_cb cb, void *ud);
void store_pending_out_each(const char *me, store_user_cb cb, void *ud);

/* Duyệt mọi user đang có kết nối (online). */
void store_online_each(store_user_cb cb, void *ud);

/* ------------------------------------------------------------ tìm người dùng */

#define STORE_SEARCH_QUERY_BYTES 128    /* từ khóa dài hơn (tính byte) bị từ chối */

/* Quan hệ của người tìm (me) với một kết quả. */
typedef enum {
    REL_NONE = 0,                       /* chưa liên quan */
    REL_FRIEND,                         /* đã là bạn */
    REL_PENDING_OUT,                    /* me đã mời, chờ họ trả lời */
    REL_PENDING_IN                      /* họ đã mời me */
} store_rel_t;

typedef void (*store_search_cb)(const char *username, const char *display_name,
                                bool online, store_rel_t rel, void *ud);

/*
 * Tìm trong MỌI user đã đăng ký (không riêng người đang online), trừ `me`: username hoặc
 * display_name chứa `keyword` (không phân biệt hoa thường; rỗng = khớp hết). Thứ tự: trùng
 * hẳn username, rồi username bắt đầu bằng `keyword`, rồi theo username tăng dần. Gọi cb cho
 * tối đa `limit` kết quả kể từ `offset`; *total là số kết quả khớp (không tính phân trang).
 * Trả false nếu lỗi DB hoặc `keyword` quá STORE_SEARCH_QUERY_BYTES.
 */
bool store_user_search(const char *me, const char *keyword, int limit, int offset,
                       store_search_cb cb, void *ud, long long *total);

/* --------------------------------------------------------------- tin nhắn */

typedef void (*store_msg_cb)(long long msg_id, const char *from, const char *text,
                             long long ts_ms, void *ud);

/*
 * Lưu một tin 1-1 (tự tạo hội thoại nếu chưa có). `delivered` = người nhận đang
 * online và đã được đẩy tin; false thì tin được đánh dấu chưa giao.
 */
bool store_msg_save(const char *from, const char *to, const char *text,
                    bool delivered, long long *msg_id, long long *ts_ms);

/* Tối đa `limit` tin gần nhất giữa a và b, thứ tự thời gian tăng dần. */
void store_msg_history(const char *a, const char *b, int limit,
                       store_msg_cb cb, void *ud);

/* ------------------------------------------------------------------ nhóm */

typedef enum {
    GM_NONE = 0,                        /* không có nhóm này, hoặc không liên quan */
    GM_INVITED,                         /* đang được mời, chưa vào */
    GM_MEMBER,
    GM_OWNER
} store_gm_t;

/* group_id (0 nếu lỗi). Người tạo là owner. */
long long store_group_create(const char *owner, const char *name);

store_gm_t store_group_role(long long gid, const char *username);
bool store_group_name(long long gid, char *out, size_t cap);   /* cap >= 161 */

/* OK | EXISTS (đã là thành viên / đã được mời) | FULL. `to` phải là user có thật. */
store_status_t store_group_invite(long long gid, const char *from, const char *to);
/* NOT_FOUND nếu không có lời mời. */
store_status_t store_group_accept(long long gid, const char *username);
store_status_t store_group_decline(long long gid, const char *username);
/*
 * Thành viên đang hoạt động rời nhóm (cũng dùng cho GROUP_KICK). Owner rời thì
 * quyền sang người vào sớm nhất; hết người thì xóa nhóm. NOT_FOUND nếu không phải thành viên.
 */
store_status_t store_group_leave(long long gid, const char *username);

void store_group_members_each(long long gid, store_user_cb cb, void *ud);

/* `who` = owner (danh sách nhóm) hoặc người mời (danh sách lời mời). */
typedef void (*store_group_cb)(long long gid, const char *name, const char *who, void *ud);
void store_group_list_each(const char *username, store_group_cb cb, void *ud);
void store_group_invites_each(const char *username, store_group_cb cb, void *ud);

/* Lưu tin nhóm, tạo biên nhận "chưa giao" cho mọi thành viên khác. */
bool store_group_msg_save(long long gid, const char *from, const char *text,
                          long long *msg_id, long long *ts_ms);
/* Lịch sử một hội thoại theo conversations.id: group_id, hoặc id hội thoại 1-1. */
void store_group_history(long long gid, int limit, store_msg_cb cb, void *ud);

/* ------------------------------------------------------------ tin offline */

/* group_id = 0 là tin 1-1. Tối đa `limit` tin chưa giao, msg_id tăng dần. */
typedef void (*store_offline_cb)(long long msg_id, long long group_id, const char *from,
                                 const char *text, long long ts_ms, void *ud);
void store_offline_each(const char *username, int limit, store_offline_cb cb, void *ud);

/* Đánh dấu đã giao mọi tin của username có msg_id <= up_to. */
bool store_offline_ack(const char *username, long long up_to);
/* Đánh dấu đã giao một tin cho một người (tin nhóm đã đẩy được cho người đang online). */
bool store_msg_mark_delivered(long long msg_id, const char *username);

/*
 * Kết nối PostgreSQL (conninfo của libpq, vd "host=127.0.0.1 dbname=chat
 * user=chat password=chat"). Gọi một lần trước khi nhận kết nối nào. Trả
 * false (và log lý do) nếu không kết nối được.
 */
bool store_init(const char *conninfo);

/* Đóng kết nối DB và giải phóng cache. */
void store_shutdown(void);

#endif /* STORE_H */
