/*
 * auth.c - REGISTER, LOGIN, RESUME, LOGOUT, CHANGE_PASSWORD, UPDATE_PROFILE.
 */
#include "auth.h"

#include <ctype.h>
#include <string.h>

#include "chat.h"
#include "msg.h"
#include "store.h"

store_user_t *auth_conn_user(net_conn_t *c)
{
    return net_conn_get_data(c);
}

static int is_authed(net_conn_t *c)
{
    store_user_t *u = auth_conn_user(c);
    return u && u->conn == c;
}

/* username: 3..STORE_USERNAME_MAX ký tự [a-z0-9_] sau khi đổi sang chữ thường. */
bool auth_normalize_username(const char *in, char *out)
{
    size_t n = strlen(in);
    if (n < 3 || n > STORE_USERNAME_MAX)
        return false;
    for (size_t i = 0; i < n; i++) {
        unsigned char ch = (unsigned char)tolower((unsigned char)in[i]);
        if (!(ch >= 'a' && ch <= 'z') && !(ch >= '0' && ch <= '9') && ch != '_')
            return false;
        out[i] = (char)ch;
    }
    out[n] = '\0';
    return true;
}

static void handle_register(net_conn_t *c, const msg_request_t *req)
{
    const char *username, *password, *display_name;
    char name[STORE_USERNAME_MAX + 1];
    if (!msg_get_str(req, "username", &username) ||
        !msg_get_str(req, "password", &password) ||
        !msg_get_str(req, "display_name", &display_name) ||
        !auth_normalize_username(username, name) ||
        !msg_str_len_between(password, 6, 64) ||
        !msg_str_len_between(display_name, 1, 30)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }

    switch (store_user_create(name, display_name, password)) {
    case STORE_OK:
        net_log(c, "đăng ký user=%s", name);
        msg_reply_ok(c, req, NULL);
        break;
    case STORE_EXISTS:
        msg_reply_error(c, req, ERR_ALREADY_EXISTS, "Tên đăng nhập đã được dùng");
        break;
    default:
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        break;
    }
}

/*
 * Gắn kết nối c vào u, trả LOGIN_RES / RESUME_RES (token = NULL khi RESUME), rồi đẩy tin offline
 * và báo bạn bè. `how` chỉ dùng cho dòng log.
 *
 * Đăng nhập trùng (protocol 4.3): đá kết nối cũ. Gán u->conn = c trước để kết nối cũ mất
 * quyền ngay; on_close của nó sẽ không đụng tới u->conn. Kết nối cũ bị đá thì user vẫn
 * online, không báo bạn bè lần nữa.
 */
static void start_session(net_conn_t *c, const msg_request_t *req, store_user_t *u,
                          const char *how, const char *token)
{
    net_conn_t *old = u->conn;
    u->conn = c;
    u->logged_out = false;
    net_conn_set_data(c, u);
    if (old) {
        net_log(old, "bị đá: user=%s đăng nhập ở nơi khác", u->username);
        json_builder_t *kick = jb_object();
        jb_put_str(kick, "reason", "login_elsewhere");
        msg_push_event(old, "EVT_KICKED", kick);
        net_close_after_flush(old);
    }

    net_log(c, "%s user=%s", how, u->username);
    json_builder_t *d = jb_object();
    if (token)
        jb_put_str(d, "token", token);
    jb_put_str(d, "username", u->username);
    jb_put_str(d, "display_name", u->display_name);
    msg_reply_ok(c, req, d);

    chat_send_offline(u, true);            /* luôn đẩy, kể cả batch rỗng (protocol 5.6) */
    if (!old)
        chat_on_login(u);
}

static void handle_login(net_conn_t *c, const msg_request_t *req)
{
    const char *username, *password;
    char name[STORE_USERNAME_MAX + 1];
    if (!msg_get_str(req, "username", &username) ||
        !msg_get_str(req, "password", &password) ||
        !auth_normalize_username(username, name)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }

    store_user_t *u = store_user_find(name);
    if (!u) {
        msg_reply_error(c, req, ERR_USER_NOT_FOUND, NULL);
        return;
    }
    if (!store_user_check_password(u, password)) {
        msg_reply_error(c, req, ERR_WRONG_PASSWORD, NULL);
        return;
    }

    char token[STORE_TOKEN_HEX_LEN + 1];
    if (!store_token_create(u, token)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    start_session(c, req, u, "đăng nhập", token);
}

static bool is_token_hex(const char *s)
{
    if (strlen(s) != STORE_TOKEN_HEX_LEN)
        return false;
    for (const char *p = s; *p; p++)
        if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'f')))
            return false;
    return true;
}

/* RESUME (protocol 4.2): vào lại bằng token trong 60 giây, không cần mật khẩu. */
static void handle_resume(net_conn_t *c, const msg_request_t *req)
{
    const char *token;
    if (!msg_get_str(req, "token", &token)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    store_user_t *u = is_token_hex(token) ? store_token_resume(token) : NULL;
    if (!u) {
        msg_reply_error(c, req, ERR_TOKEN_INVALID, NULL);
        return;
    }

    start_session(c, req, u, "RESUME", NULL);
}

/* LOGOUT (chuc-nang 3.3): hủy token, trả LOGOUT_RES rồi đóng. on_close báo bạn bè offline. */
static void handle_logout(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *u = auth_conn_user(c);        /* đã qua kiểm tra xác thực nên khác NULL */
    store_token_revoke(u);
    u->logged_out = true;
    net_log(c, "đăng xuất user=%s", u->username);
    msg_reply_ok(c, req, NULL);
    net_close_after_flush(c);
}

/* CHANGE_PASSWORD (protocol 5.1): cần mật khẩu cũ; mật khẩu mới 6..64 ký tự. */
static void handle_change_password(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *u = auth_conn_user(c);
    const char *old_pw, *new_pw;
    if (!msg_get_str(req, "old_password", &old_pw) ||
        !msg_get_str(req, "new_password", &new_pw) ||
        !msg_str_len_between(new_pw, 6, 64)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!store_user_check_password(u, old_pw)) {
        msg_reply_error(c, req, ERR_WRONG_PASSWORD, NULL);
        return;
    }
    if (!store_user_set_password(u, new_pw)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "đổi mật khẩu user=%s", u->username);
    msg_reply_ok(c, req, NULL);
}

/* UPDATE_PROFILE (protocol 5.1): đổi tên hiển thị 1..30 ký tự. */
static void handle_update_profile(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *u = auth_conn_user(c);
    const char *name;
    if (!msg_get_str(req, "display_name", &name) || !msg_str_len_between(name, 1, 30)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!store_user_set_display_name(u, name)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "đổi tên hiển thị user=%s", u->username);
    json_builder_t *d = jb_object();
    jb_put_str(d, "display_name", u->display_name);
    msg_reply_ok(c, req, d);
}

int auth_net_is_authed(net_conn_t *c, void *ud)
{
    (void)ud;
    return is_authed(c);
}

void auth_net_on_close(net_conn_t *c, void *ud)
{
    (void)ud;
    store_user_t *u = auth_conn_user(c);
    if (u && u->conn == c) {
        u->conn = NULL;
        if (u->logged_out) {                    /* token đã hủy, không còn phiên để giữ */
            net_log(c, "ngắt kết nối user=%s (đã đăng xuất)", u->username);
        } else {
            net_log(c, "ngắt kết nối user=%s, giữ phiên %ds", u->username,
                    STORE_RESUME_HOLD_S);
            store_token_hold(u);
        }
        chat_on_disconnect(u);
    }
}

static const char *who(net_conn_t *c)
{
    store_user_t *u = auth_conn_user(c);
    return u ? u->username : NULL;
}

void auth_init(void)
{
    msg_register_handler(MSG_REGISTER, handle_register);
    msg_register_handler(MSG_LOGIN, handle_login);
    msg_register_handler(MSG_RESUME, handle_resume);
    msg_register_handler(MSG_LOGOUT, handle_logout);
    msg_register_handler(MSG_CHANGE_PASSWORD, handle_change_password);
    msg_register_handler(MSG_UPDATE_PROFILE, handle_update_profile);
    msg_set_auth_fn(is_authed);
    msg_set_hooks(who, store_failed, store_clear_failed);
}
