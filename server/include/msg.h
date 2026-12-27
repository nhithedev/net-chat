/*
 * msg.h - tầng message: JSON <-> struct, dựng response/event, mã lỗi
 *         (protocol-v2.md mục 3, 5, 6)
 *
 * Trách nhiệm:
 *   - parse payload thành msg_t, kiểm tra cấu trúc chung (type, id)
 *   - bảng tra type -> handler, kiểm tra trạng thái xác thực
 *   - dựng response / error / event thành chuỗi JSON để đưa cho net_send
 *
 * KHÔNG làm: socket, epoll, framing. Hàm build_* trả chuỗi JSON thô; ghép
 * thêm header 12 byte (length, seq, ack) là việc của net_send().
 *
 * Thư viện JSON: cJSON (một file .c/.h, dễ vendoring). Mọi hàm get_* dưới
 * đây bọc cJSON để handler không phụ thuộc trực tiếp vào nó.
 */
#ifndef MSG_H
#define MSG_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

#include "net.h"

/* ================================================================
 * 1. Mã lỗi (protocol-v2.md mục 6)
 * ================================================================ */

typedef enum {
    ERR_NONE              = 0,
    ERR_BAD_REQUEST       = 1,
    ERR_NOT_AUTHENTICATED = 2,
    ERR_PERMISSION        = 3,
    ERR_NOT_FRIENDS       = 4,
    ERR_NOT_MEMBER        = 5,
    ERR_ALREADY_EXISTS    = 6,
    ERR_NOT_FOUND         = 7,
    ERR_TOO_LARGE         = 8,
    ERR_RATE_LIMIT        = 9,
    ERR_PROTOCOL          = 10,
    ERR_INTERNAL          = 11,
    /* nhóm tài khoản 1000+ */
    ERR_USER_NOT_FOUND    = 1001,
    ERR_WRONG_PASSWORD    = 1002,
    ERR_TOKEN_INVALID     = 1003
} err_code_t;

/* ================================================================
 * 2. Danh sách type request
 *    Dùng X-macro để enum, chuỗi tên và yêu cầu đăng nhập luôn khớp nhau.
 *    X(TÊN, yêu_cầu_đăng_nhập)
 * ================================================================ */

typedef enum {
    MSG_AUTH_ANY      = 0,              /* đăng nhập hay chưa đều được */
    MSG_AUTH_REQUIRED = 1,              /* phải đăng nhập rồi */
    MSG_AUTH_ANON     = 2               /* chỉ khi chưa đăng nhập (REGISTER, LOGIN, RESUME) */
} msg_auth_t;

#define MSG_TYPES(X)                                \
    X(HELLO,           MSG_AUTH_ANY)                \
    X(REGISTER,        MSG_AUTH_ANON)               \
    X(LOGIN,           MSG_AUTH_ANON)               \
    X(RESUME,          MSG_AUTH_ANON)               \
    X(PING,            MSG_AUTH_ANY)                \
    X(LOGOUT,          MSG_AUTH_REQUIRED)           \
    X(CHANGE_PASSWORD, MSG_AUTH_REQUIRED)           \
    X(UPDATE_PROFILE,  MSG_AUTH_REQUIRED)           \
    X(ONLINE_LIST,     MSG_AUTH_REQUIRED)           \
    X(USER_SEARCH,     MSG_AUTH_REQUIRED)           \
    X(FRIEND_REQUEST,  MSG_AUTH_REQUIRED)           \
    X(FRIEND_ACCEPT,   MSG_AUTH_REQUIRED)           \
    X(FRIEND_REJECT,   MSG_AUTH_REQUIRED)           \
    X(FRIEND_REMOVE,   MSG_AUTH_REQUIRED)           \
    X(FRIEND_LIST,     MSG_AUTH_REQUIRED)           \
    X(MSG_SEND,        MSG_AUTH_REQUIRED)           \
    X(CHAT_OPEN,       MSG_AUTH_REQUIRED)           \
    X(CHAT_CLOSE,      MSG_AUTH_REQUIRED)           \
    X(GROUP_CREATE,    MSG_AUTH_REQUIRED)           \
    X(GROUP_INVITE,    MSG_AUTH_REQUIRED)           \
    X(GROUP_ACCEPT,    MSG_AUTH_REQUIRED)           \
    X(GROUP_DECLINE,   MSG_AUTH_REQUIRED)           \
    X(GROUP_KICK,      MSG_AUTH_REQUIRED)           \
    X(GROUP_LEAVE,     MSG_AUTH_REQUIRED)           \
    X(GROUP_LIST,      MSG_AUTH_REQUIRED)           \
    X(GROUP_MEMBERS,   MSG_AUTH_REQUIRED)           \
    X(GROUP_MSG_SEND,  MSG_AUTH_REQUIRED)           \
    X(GROUP_HISTORY,   MSG_AUTH_REQUIRED)           \
    X(OFFLINE_ACK,     MSG_AUTH_REQUIRED)

typedef enum {
    MSG_UNKNOWN = 0,
#define X(name, auth) MSG_##name,
    MSG_TYPES(X)
#undef X
    MSG_TYPE_COUNT
} msg_type_t;

/* "LOGIN" -> MSG_LOGIN; không biết thì MSG_UNKNOWN. */
msg_type_t  msg_type_from_str(const char *s);
const char *msg_type_name(msg_type_t t);            /* MSG_LOGIN -> "LOGIN" */
bool        msg_type_needs_auth(msg_type_t t);      /* true = MSG_AUTH_REQUIRED */

/* ================================================================
 * 3. Request đã parse
 * ================================================================ */

typedef struct msg_request msg_request_t;           /* opaque, giữ cây JSON */

/*
 * Parse 1 payload. Trả NULL (và *err_out = ERR_BAD_REQUEST) chỉ khi payload
 * không phải một JSON object hợp lệ. Nếu là object thì luôn trả về request,
 * kể cả khi thiếu "type"/"id" hay "type" lạ (msg_req_type = MSG_UNKNOWN),
 * để còn trả lỗi kèm đúng id. msg_dispatch tự kiểm tra các trường hợp đó;
 * handler luôn nhận request đã hợp lệ: "type" biết, "id" là chuỗi không
 * rỗng (riêng PING có thể không có id: msg_req_id trả NULL), "data" (nếu
 * có) là object.
 */
msg_request_t *msg_parse(const char *payload, uint32_t len,
                         err_code_t *err_out);
void           msg_request_free(msg_request_t *r);

msg_type_t  msg_req_type(const msg_request_t *r);
const char *msg_req_id(const msg_request_t *r);

/*
 * Lấy tham số từ "data". Trả true nếu có và đúng kiểu; ngược lại false và
 * handler trả ERR_BAD_REQUEST. Chuỗi trả về do request giữ, không free,
 * hết hạn khi msg_request_free. Trường lạ bị bỏ qua (mục 3.4).
 */
bool msg_get_str (const msg_request_t *r, const char *key, const char **out);
bool msg_get_int (const msg_request_t *r, const char *key, int64_t *out);
bool msg_get_bool(const msg_request_t *r, const char *key, bool *out);

/* "data" có trường `key` (bất kể kiểu)? Dùng cho tham số tùy chọn: có mà sai kiểu thì phải báo lỗi. */
bool msg_has(const msg_request_t *r, const char *key);

/* Chuỗi là UTF-8 hợp lệ và có số ký tự (không phải byte) trong [min_chars, max_chars]. */
bool msg_str_len_between(const char *s, size_t min_chars, size_t max_chars);

/* ================================================================
 * 4. Dựng JSON gửi đi
 *    "data" được dựng bằng builder để handler không nối chuỗi tay
 *    (tránh lỗi escape: dấu ", \, xuống dòng, tiếng Việt).
 * ================================================================ */

typedef struct json_builder json_builder_t;         /* opaque */

/*
 * Hết bộ nhớ thì jb_object/jb_array trả NULL, và mọi hàm jb_* nhận NULL (ở vị trí cha
 * hoặc con) cho qua mà không làm gì, nên handler không cần kiểm tra từng bước. Con bị
 * từ chối vì cha NULL được giải phóng luôn, không rò rỉ.
 */
json_builder_t *jb_object(void);                    /* {} */
json_builder_t *jb_array(void);                     /* [] */
void jb_put_str (json_builder_t *o, const char *key, const char *v);
void jb_put_int (json_builder_t *o, const char *key, int64_t v);
void jb_put_bool(json_builder_t *o, const char *key, bool v);
void jb_put_arr (json_builder_t *o, const char *key, json_builder_t *child);  /* mảng hoặc object con */
void jb_add_obj (json_builder_t *arr, json_builder_t *child);
void jb_add_str (json_builder_t *arr, const char *v);
/* Số phần tử của mảng; key != NULL thì chỉ đếm phần tử có trường đó bằng true. */
int  jb_count(const json_builder_t *arr, const char *key);
void jb_free(json_builder_t *j);                    /* chỉ khi chưa gắn vào cha */

/*
 * Các hàm build_* trả chuỗi malloc'd (caller free), *out_len là độ dài
 * (có thể truyền NULL nếu không cần; chuỗi luôn NUL-terminated).
 * `data` được SỞ HỮU bởi hàm (đã gắn vào kết quả); truyền NULL nếu không có.
 * Trả NULL nếu hết bộ nhớ.
 */

/* {"type":"<req>_RES","id":..,"ok":true[,"data":..]} */
char *msg_build_ok(const msg_request_t *req, json_builder_t *data,
                   uint32_t *out_len);

/* {"type":"<req>_RES","id":..,"ok":false,"error":{"code":..,"message":..}} */
char *msg_build_error(const msg_request_t *req, err_code_t code,
                      const char *message, uint32_t *out_len);

/* Lỗi khi không có request hợp lệ (JSON hỏng): type "ERROR_RES", id nếu có. */
char *msg_build_error_raw(const char *id, err_code_t code,
                          const char *message, uint32_t *out_len);

/* {"type":"EVT_...","data":..}  - type_name phải bắt đầu bằng "EVT_". */
char *msg_build_event(const char *evt_type, json_builder_t *data,
                      uint32_t *out_len);

/* {"type":"PONG"[,"id":..]} */
char *msg_build_pong(const msg_request_t *ping, uint32_t *out_len);

/* Thông báo mặc định cho mã lỗi, vd ERR_NOT_FRIENDS -> "Hai người chưa là bạn bè". */
const char *msg_err_default_message(err_code_t code);

/* ================================================================
 * 5. Gửi tiện lợi: build + net_send + free trong một lệnh
 *    Trả 0 nếu ok, âm nếu lỗi (cùng quy ước net_send).
 * ================================================================ */

int msg_reply_ok   (net_conn_t *c, const msg_request_t *req,
                    json_builder_t *data);
int msg_reply_error(net_conn_t *c, const msg_request_t *req,
                    err_code_t code, const char *message /* NULL = mặc định */);
int msg_push_event (net_conn_t *c, const char *evt_type, json_builder_t *data);

/* ================================================================
 * 6. Dispatch
 * ================================================================ */

/*
 * Handler của một lệnh. Tự validate data bằng msg_get_*, tự trả lời bằng
 * msg_reply_ok / msg_reply_error (đúng một lần). Người dùng của kết nối lấy bằng
 * auth_conn_user(c) (auth.h); lệnh MSG_AUTH_REQUIRED luôn có.
 */
typedef void (*msg_handler_t)(net_conn_t *c, const msg_request_t *req);

/* Đăng ký handler cho từng type; gọi lúc khởi động. */
void msg_register_handler(msg_type_t t, msg_handler_t h);

/*
 * Cho msg biết kết nối đã xác thực chưa (do tầng session cài vào).
 * Chưa cài (NULL) thì mọi kết nối coi như chưa đăng nhập.
 */
typedef int (*msg_auth_fn)(net_conn_t *c);
void msg_set_auth_fn(msg_auth_fn f);

/* Tên đăng nhập của kết nối (NULL nếu chưa đăng nhập), chỉ dùng cho dòng log. */
typedef const char *(*msg_who_fn)(net_conn_t *c);
/* failed() = true: dữ liệu vừa đọc không tin được, mọi response thành ERR_INTERNAL.
 * reset() được gọi trước mỗi request. */
void msg_set_hooks(msg_who_fn who, bool (*failed)(void), void (*reset)(void));

/*
 * Điểm vào duy nhất từ net: dán thẳng vào net_callbacks_t.on_payload.
 *   1. msg_parse                    -> không phải JSON object: ERR_BAD_REQUEST
 *   2. rate limit 20 msg/s          -> ERR_RATE_LIMIT
 *   3. "PONG" từ client             -> bỏ qua (không trả lời)
 *   4. thiếu type/id, sai kiểu data -> ERR_BAD_REQUEST (PING được thiếu id)
 *      type lạ                      -> ERR_BAD_REQUEST
 *   5. MSG_AUTH_REQUIRED mà chưa đăng nhập -> ERR_NOT_AUTHENTICATED
 *      MSG_AUTH_ANON mà đã đăng nhập        -> ERR_BAD_REQUEST
 *   6. PING chưa có handler riêng   -> PONG (xử lý sẵn); HELLO xử lý sẵn:
 *      thương lượng mã hóa/nhịp PING rồi bật mã hóa cho kết nối (protocol-v2 4.2)
 *   7. gọi handler đã đăng ký       -> chưa đăng ký: ERR_INTERNAL
 * Request chỉ sống trong lúc handler chạy; muốn giữ thì copy dữ liệu ra.
 */
void msg_dispatch(net_conn_t *c, const char *payload, uint32_t len,
                  void *userdata);

#endif /* MSG_H */
