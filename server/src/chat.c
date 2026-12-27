/*
 * chat.c - ONLINE_LIST, USER_SEARCH, bạn bè, chat 1-1, tin offline (OFFLINE_ACK) và các event đi kèm.
 * Mọi hàm chạy trong thread epoll duy nhất (xem net.h), không cần khóa.
 */
#include "chat.h"

#include <stdio.h>
#include <string.h>

#include "auth.h"
#include "msg.h"

/* ---------------------------------------------------------------- tiện ích */

bool chat_push_to(const store_user_t *u, const char *evt, json_builder_t *d)
{
    if (d && store_user_online(u))
        return msg_push_event(u->conn, evt, d) == 0;
    jb_free(d);
    return false;
}

/* Event {username[, display_name]} cho `to`; display_name NULL thì bỏ. */
static bool push_user(const store_user_t *to, const char *evt, const char *username,
                      const char *display_name)
{
    json_builder_t *d = jb_object();
    jb_put_str(d, "username", username);
    if (display_name)
        jb_put_str(d, "display_name", display_name);
    return chat_push_to(to, evt, d);
}

bool chat_get_user(const msg_request_t *req, const char *key, char *out)
{
    const char *raw;
    return msg_get_str(req, key, &raw) && auth_normalize_username(raw, out);
}

bool chat_check_text(net_conn_t *c, const msg_request_t *req, const char *text)
{
    if (strlen(text) > CHAT_TEXT_MAX_BYTES) {          /* giới hạn tính theo byte */
        msg_reply_error(c, req, ERR_TOO_LARGE, NULL);
        return false;
    }
    if (!msg_str_len_between(text, 1, CHAT_TEXT_MAX_BYTES)) {   /* rỗng hoặc UTF-8 hỏng */
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return false;
    }
    return true;
}

store_user_t *chat_find_user(net_conn_t *c, const msg_request_t *req, const char *name)
{
    store_user_t *u = store_user_find(name);
    if (!u)
        msg_reply_error(c, req, ERR_NOT_FOUND, "Không có người dùng này");
    return u;
}

store_user_t *chat_friend(net_conn_t *c, const msg_request_t *req, const char *name)
{
    store_user_t *u = chat_find_user(c, req, name);
    if (u && !store_are_friends(auth_conn_user(c)->username, name)) {
        msg_reply_error(c, req, ERR_NOT_FRIENDS, NULL);
        return NULL;
    }
    return u;
}

bool chat_store_ok(net_conn_t *c, const msg_request_t *req, store_status_t st, const char *msg)
{
    static const err_code_t CODE[] = {
        [STORE_NOT_FOUND] = ERR_NOT_FOUND,
        [STORE_EXISTS]    = ERR_ALREADY_EXISTS,
        [STORE_FULL]      = ERR_TOO_LARGE,
        [STORE_ERROR]     = ERR_INTERNAL,
    };
    if (st == STORE_OK)
        return true;
    if (st == STORE_FULL)
        msg = "Nhóm đã đủ 100 người";
    msg_reply_error(c, req, CODE[st], st == STORE_ERROR ? NULL : msg);
    return false;
}

/* {username, display_name, online}: dạng một user trong FRIEND_LIST và USER_SEARCH. */
static json_builder_t *user_json(const char *username, const char *display_name, bool online)
{
    json_builder_t *o = jb_object();
    jb_put_str(o, "username", username);
    jb_put_str(o, "display_name", display_name);
    jb_put_bool(o, "online", online);
    return o;
}

void chat_user_cb(const char *username, const char *display_name, void *ud)
{
    jb_add_obj(ud, user_json(username, display_name, store_user_online(store_user_find(username))));
}

json_builder_t *chat_msg_json(long long msg_id, const char *from, const char *text,
                              long long ts_ms)
{
    json_builder_t *o = jb_object();
    jb_put_int(o, "msg_id", msg_id);
    jb_put_str(o, "from", from);
    jb_put_str(o, "text", text);
    jb_put_int(o, "ts", ts_ms);
    return o;
}

void chat_history_cb(long long msg_id, const char *from, const char *text,
                     long long ts_ms, void *ud)
{
    jb_add_obj(ud, chat_msg_json(msg_id, from, text, ts_ms));
}

/* ---------------------------------------------------------------- ONLINE_LIST */

/* ONLINE_LIST chỉ có username và display_name (mọi user ở đây đều đang online). */
static void online_cb(const char *username, const char *display_name, void *ud)
{
    json_builder_t *o = jb_object();
    jb_put_str(o, "username", username);
    jb_put_str(o, "display_name", display_name);
    jb_add_obj(ud, o);
}

struct online_sum {
    int      count;
    uint32_t hash;
};

static void online_sum_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    struct online_sum *s = ud;
    s->count++;
    for (const char *p = username; *p; p++)
        s->hash = (s->hash ^ (uint8_t)*p) * 16777619u;
    s->hash = (s->hash ^ '/') * 16777619u;
}

static void handle_online_list(net_conn_t *c, const msg_request_t *req)
{
    json_builder_t *d = jb_object(), *arr = jb_array();
    store_online_each(online_cb, arr);
    jb_put_arr(d, "users", arr);
    /* Giao diện hỏi lại mỗi 5 giây: chỉ ghi khi danh sách đổi so với lần trước. */
    store_user_t *me = auth_conn_user(c);
    struct online_sum sum = { 0, 2166136261u };
    store_online_each(online_sum_cb, &sum);
    if (!store_failed() && (sum.hash != me->online_hash || me->conn != me->online_conn)) {
        me->online_hash = sum.hash;
        me->online_conn = me->conn;
        net_log(c, "xem người đang online user=%s số người=%d", me->username, sum.count);
    }
    msg_reply_ok(c, req, d);
}

/* ---------------------------------------------------------------- USER_SEARCH */

#define SEARCH_QUERY_MAX_CHARS 30     /* bằng display_name dài nhất */
#define SEARCH_LIMIT_DEFAULT   20
#define SEARCH_LIMIT_MAX       50

static void search_cb(const char *username, const char *display_name, bool online,
                      store_rel_t rel, void *ud)
{
    static const char *const REL[] = {
        [REL_NONE] = "none", [REL_FRIEND] = "friend",
        [REL_PENDING_OUT] = "pending_out", [REL_PENDING_IN] = "pending_in",
    };
    json_builder_t *o = user_json(username, display_name, online);
    jb_put_str(o, "relation", REL[rel]);
    jb_add_obj(ud, o);
}

/* Tham số tùy chọn: vắng thì dùng `def`; có mà sai kiểu hoặc ngoài [min, max] thì false. */
static bool optional_int(const msg_request_t *req, const char *key, int64_t min, int64_t max,
                         int64_t def, int64_t *out)
{
    *out = def;
    if (!msg_has(req, key))
        return true;
    return msg_get_int(req, key, out) && *out >= min && *out <= max;
}

/* Tìm trong mọi user đã đăng ký (không riêng người online); xem protocol-v2.md mục 5.2. */
static void handle_user_search(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    const char *query = "";
    int64_t limit, offset;
    if ((msg_has(req, "query") && !msg_get_str(req, "query", &query)) ||
        !msg_str_len_between(query, 0, SEARCH_QUERY_MAX_CHARS) ||
        !optional_int(req, "limit", 1, SEARCH_LIMIT_MAX, SEARCH_LIMIT_DEFAULT, &limit) ||
        !optional_int(req, "offset", 0, INT32_MAX, 0, &offset)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }

    json_builder_t *d = jb_object(), *arr = jb_array();
    long long total = 0;
    if (!store_user_search(me->username, query, (int)limit, (int)offset, search_cb, arr, &total)) {
        jb_free(d);
        jb_free(arr);
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    jb_put_arr(d, "users", arr);
    jb_put_int(d, "total", total);
    if (!store_failed())
        net_log(c, "tìm người dùng user=%s số kết quả=%lld", me->username, total);
    msg_reply_ok(c, req, d);
}

/* ---------------------------------------------------------------- presence */

struct notify_ctx {
    store_user_t *me;
    bool          login;       /* true: vừa online; false: vừa offline */
};

static void notify_friend_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    struct notify_ctx *x = ud;
    store_user_t *f = store_user_find(username);
    if (!store_user_online(f))    /* kết nối đang đóng dở: không gửi, khỏi sinh dòng DROP */
        return;

    push_user(f, x->login ? "EVT_USER_ONLINE" : "EVT_USER_OFFLINE", x->me->username, NULL);
    /* Bạn đang mở chat 1-1 với người vừa rớt: báo riêng (protocol 4.5). */
    if (!x->login && strcmp(f->chat_with, x->me->username) == 0) {
        push_user(f, "EVT_PEER_DISCONNECTED", x->me->username, NULL);
        f->chat_with[0] = '\0';
    }
}

void chat_on_login(store_user_t *u)
{
    struct notify_ctx x = { .me = u, .login = true };
    store_friends_each(u->username, notify_friend_cb, &x);
}

/* Người không phải bạn bè nhưng đang mở chat 1-1 với `ud` (bạn bè đã xử lý ở notify_friend_cb và
 * đã bị xóa chat_with, nên còn khớp ở đây thì chắc chắn không phải bạn). Chỉ nhận PEER_DISCONNECTED,
 * không nhận USER_OFFLINE: người lạ không theo dõi trạng thái online của nhau. */
static void notify_stranger_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    const store_user_t *me = ud;
    store_user_t *u = store_user_find(username);
    if (u == me || !store_user_online(u) || strcmp(u->chat_with, me->username) != 0)
        return;
    push_user(u, "EVT_PEER_DISCONNECTED", me->username, NULL);
    u->chat_with[0] = '\0';
}

void chat_on_disconnect(store_user_t *u)
{
    struct notify_ctx x = { .me = u, .login = false };
    store_friends_each(u->username, notify_friend_cb, &x);
    store_online_each(notify_stranger_cb, u);   /* phải sau vòng bạn bè: dựa vào chat_with đã xóa */
    u->chat_with[0] = '\0';
}

/* ---------------------------------------------------------------- bạn bè */

static void handle_friend_request(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    char to[STORE_USERNAME_MAX + 1];
    if (!chat_get_user(req, "to", to) || strcmp(to, me->username) == 0) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    store_user_t *peer = chat_find_user(c, req, to);
    if (!peer || !chat_store_ok(c, req, store_friend_request(me->username, to),
                                "Đã là bạn bè hoặc đã gửi lời mời"))
        return;

    net_log(c, "kết bạn: %s mời %s", me->username, to);
    msg_reply_ok(c, req, NULL);
    json_builder_t *d = jb_object();
    jb_put_str(d, "from", me->username);
    jb_put_str(d, "display_name", me->display_name);
    chat_push_to(peer, "EVT_FRIEND_REQUEST", d);
}

/* FRIEND_ACCEPT và FRIEND_REJECT dùng chung: khác nhau ở hàm store và event gửi lại. */
static void handle_friend_respond(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    bool accept = msg_req_type(req) == MSG_FRIEND_ACCEPT;
    char from[STORE_USERNAME_MAX + 1];
    if (!chat_get_user(req, "from", from)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }

    store_status_t st = accept ? store_friend_accept(me->username, from)
                               : store_friend_reject(me->username, from);
    if (!chat_store_ok(c, req, st, "Không có lời mời từ người này"))
        return;

    net_log(c, "kết bạn: %s %s lời mời của %s", me->username,
            accept ? "chấp nhận" : "từ chối", from);
    msg_reply_ok(c, req, NULL);
    push_user(store_user_find(from), accept ? "EVT_FRIEND_ACCEPTED" : "EVT_FRIEND_REJECTED",
              me->username, accept ? me->display_name : NULL);
}

static void handle_friend_remove(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    char other[STORE_USERNAME_MAX + 1];
    if (!chat_get_user(req, "username", other)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!chat_store_ok(c, req, store_friend_remove(me->username, other),
                       "Hai người không phải bạn bè"))
        return;

    net_log(c, "hủy kết bạn: %s - %s", me->username, other);
    msg_reply_ok(c, req, NULL);
    push_user(store_user_find(other), "EVT_FRIEND_REMOVED", me->username, NULL);
}

static void name_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    jb_add_str(ud, username);
}

static void handle_friend_list(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    json_builder_t *d = jb_object(), *fr = jb_array(), *in = jb_array(), *out = jb_array();
    store_friends_each(me->username, chat_user_cb, fr);
    store_pending_in_each(me->username, name_cb, in);
    store_pending_out_each(me->username, name_cb, out);
    jb_put_arr(d, "friends", fr);
    jb_put_arr(d, "pending_in", in);
    jb_put_arr(d, "pending_out", out);
    if (!store_failed())
        net_log(c, "xem danh sách bạn bè user=%s bạn=%d (online=%d) lời mời đến=%d đã gửi=%d", me->username,
                jb_count(fr, NULL), jb_count(fr, "online"), jb_count(in, NULL), jb_count(out, NULL));
    msg_reply_ok(c, req, d);
}

/* ---------------------------------------------------------------- chat 1-1 */

static void handle_msg_send(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    char to[STORE_USERNAME_MAX + 1];
    const char *text;
    if (!chat_get_user(req, "to", to) || !msg_get_str(req, "text", &text) ||
        strcmp(to, me->username) == 0) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!chat_check_text(c, req, text))
        return;
    store_user_t *peer = chat_find_user(c, req, to);   /* nhắn được cho cả người chưa kết bạn */
    if (!peer)
        return;

    /* Kết nối đang đóng (bị đá, vừa LOGOUT) không nhận được nữa: tính là offline. */
    bool delivered = store_user_online(peer);
    long long msg_id, ts;
    if (!store_msg_save(me->username, to, text, delivered, &msg_id, &ts)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "tin nhắn %s -> %s msg_id=%lld %s", me->username, to, msg_id,
            delivered ? "(đã giao)" : "(lưu offline)");   /* không ghi nội dung */

    json_builder_t *d = jb_object();
    jb_put_int(d, "msg_id", msg_id);
    jb_put_int(d, "ts", ts);
    jb_put_bool(d, "delivered", delivered);
    msg_reply_ok(c, req, d);

    if (delivered)
        chat_push_to(peer, "EVT_MSG", chat_msg_json(msg_id, me->username, text, ts));
}

static void handle_chat_open(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    char with[STORE_USERNAME_MAX + 1];
    if (!chat_get_user(req, "with", with) || strcmp(with, me->username) == 0) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!chat_find_user(c, req, with))
        return;

    /* Chuyển sang người khác chỉ là mở lại với người mới (protocol 5.4). */
    snprintf(me->chat_with, sizeof me->chat_with, "%s", with);
    json_builder_t *d = jb_object(), *arr = jb_array();
    store_msg_history(me->username, with, CHAT_HISTORY_LIMIT, chat_history_cb, arr);
    jb_put_arr(d, "history", arr);
    if (!store_failed())
        net_log(c, "mở chat: %s - %s, lịch sử %d tin", me->username, with, jb_count(arr, NULL));
    msg_reply_ok(c, req, d);
}

static void handle_chat_close(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    char with[STORE_USERNAME_MAX + 1];
    if (!chat_get_user(req, "with", with)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }

    if (strcmp(me->chat_with, with) == 0)
        me->chat_with[0] = '\0';
    net_log(c, "dừng chat: %s - %s", me->username, with);
    msg_reply_ok(c, req, NULL);

    /* Bên còn lại chỉ cần biết nếu họ đang mở chat với mình. Cuộc trò chuyện coi như dừng
     * ở cả hai phía: xóa chat_with của họ để CHAT_CLOSE lặp lại không báo lần nữa và để
     * họ không nhận EVT_PEER_DISCONNECTED về một cuộc chat đã dừng. */
    store_user_t *peer = store_user_find(with);
    if (store_user_online(peer) && strcmp(peer->chat_with, me->username) == 0) {
        peer->chat_with[0] = '\0';
        push_user(peer, "EVT_CHAT_CLOSED", me->username, NULL);
    }
}

/* ---------------------------------------------------------------- tin offline */

#define OFFLINE_BATCH      100
/* EVT_OFFLINE_MSGS phải vừa một khung (65536 byte). Quá mức này thì dừng batch ở tin trước đó,
 * phần còn lại đi ở batch kế (sau OFFLINE_ACK). Chừa chỗ cho phần bọc của event. */
#define OFFLINE_MAX_BYTES  60000
#define OFFLINE_ITEM_FIXED 160     /* phần cố định của một tin: khóa, msg_id, group_id, ts, dấu ngoặc */

struct offline_ctx {
    json_builder_t *arr;
    int             count;
    long long       last;      /* msg_id lớn nhất trong batch (batch tăng dần) */
    size_t          bytes;     /* ước lượng dung lượng JSON của batch */
    bool            full;      /* đã dừng nhận thêm tin vào batch */
};

/* Độ dài chuỗi sau khi cJSON thoát ký tự (", \, ký tự điều khiển). */
static size_t json_len(const char *s)
{
    size_t n = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p == '"' || *p == '\\' || *p == '\b' || *p == '\f' || *p == '\n' ||
            *p == '\r' || *p == '\t')
            n += 2;
        else
            n += *p < 0x20 ? 6 : 1;
    }
    return n;
}

static void offline_cb(long long msg_id, long long group_id, const char *from,
                       const char *text, long long ts, void *ud)
{
    struct offline_ctx *x = ud;
    size_t need = OFFLINE_ITEM_FIXED + json_len(from) + json_len(text);
    /* Đã dừng thì bỏ mọi tin sau (không chen tin ngắn hơn: `last` phải là mốc liên tục). */
    if (x->full || (x->count > 0 && x->bytes + need > OFFLINE_MAX_BYTES)) {
        x->full = true;
        return;
    }
    json_builder_t *o = chat_msg_json(msg_id, from, text, ts);
    if (!o || !x->arr) {                 /* hết bộ nhớ: không đánh dấu đã gửi tin này */
        jb_free(o);
        x->full = true;
        return;
    }
    jb_put_str(o, "kind", group_id ? "group" : "direct");
    if (group_id)
        jb_put_int(o, "group_id", group_id);
    jb_add_obj(x->arr, o);
    x->count++;
    x->bytes += need;
    x->last = msg_id;
}

void chat_send_offline(store_user_t *u, bool always)
{
    json_builder_t *d = jb_object(), *arr = jb_array();
    struct offline_ctx x = { .arr = arr };
    store_offline_each(u->username, OFFLINE_BATCH, offline_cb, &x);
    if (x.count == 0 && !always) {
        jb_free(d);
        jb_free(arr);
        return;
    }
    u->offline_sent = x.last;
    jb_put_arr(d, "messages", arr);
    if (x.count > 0)
        net_log(u->conn, "gửi tin offline user=%s số tin=%d%s", u->username, x.count,
                x.full ? " (còn tin, chờ batch kế)" : "");
    chat_push_to(u, "EVT_OFFLINE_MSGS", d);
}

/* Chỉ đánh dấu đã giao tới mốc của batch đã gửi, rồi đẩy batch kế nếu còn. */
static void handle_offline_ack(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    int64_t up_to;
    if (!msg_get_int(req, "up_to_msg_id", &up_to) || up_to < 0) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (up_to > me->offline_sent)
        up_to = me->offline_sent;
    if (!store_offline_ack(me->username, up_to)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "OFFLINE_ACK user=%s up_to=%lld", me->username, (long long)up_to);
    msg_reply_ok(c, req, NULL);
    chat_send_offline(me, false);
}

void chat_init(void)
{
    msg_register_handler(MSG_OFFLINE_ACK,    handle_offline_ack);
    msg_register_handler(MSG_ONLINE_LIST,    handle_online_list);
    msg_register_handler(MSG_USER_SEARCH,    handle_user_search);
    msg_register_handler(MSG_FRIEND_REQUEST, handle_friend_request);
    msg_register_handler(MSG_FRIEND_ACCEPT,  handle_friend_respond);
    msg_register_handler(MSG_FRIEND_REJECT,  handle_friend_respond);
    msg_register_handler(MSG_FRIEND_REMOVE,  handle_friend_remove);
    msg_register_handler(MSG_FRIEND_LIST,    handle_friend_list);
    msg_register_handler(MSG_MSG_SEND,       handle_msg_send);
    msg_register_handler(MSG_CHAT_OPEN,      handle_chat_open);
    msg_register_handler(MSG_CHAT_CLOSE,     handle_chat_close);
}
