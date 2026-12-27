/*
 * group.c - nhóm chat (protocol-v2.md mục 5.5). Chạy trong thread epoll duy nhất.
 * Thêm người vào nhóm theo kiểu mời rồi chấp nhận; chỉ owner được đuổi người.
 */
#include "group.h"

#include <stdio.h>
#include <string.h>

#include "auth.h"
#include "chat.h"
#include "msg.h"

#define NAME_MAX_BYTES  161          /* 40 ký tự UTF-8 tối đa 4 byte + '\0' */

static bool get_gid(const msg_request_t *req, long long *gid)
{
    int64_t v;
    if (!msg_get_int(req, "group_id", &v) || v <= 0)
        return false;
    *gid = v;
    return true;
}

/* Trả true nếu me đang là thành viên (hoặc owner); không thì đã trả ERR_NOT_MEMBER. */
static bool require_member(net_conn_t *c, const msg_request_t *req, long long gid)
{
    if (store_group_role(gid, auth_conn_user(c)->username) >= GM_MEMBER)
        return true;
    msg_reply_error(c, req, ERR_NOT_MEMBER, NULL);
    return false;
}

/* ---------------------------------------------------------------- phát event */

/* Gửi `evt` {group_id, username = who} cho mọi thành viên đang hoạt động trừ `who`. */
struct fan_ctx {
    const char *evt;
    const char *who;
    long long   gid;
};

static void fan_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    struct fan_ctx *x = ud;
    if (strcmp(username, x->who) == 0)
        return;
    json_builder_t *d = jb_object();
    jb_put_int(d, "group_id", x->gid);
    jb_put_str(d, "username", x->who);
    chat_push_to(store_user_find(username), x->evt, d);
}

static void notify_members(long long gid, const char *evt, const char *who)
{
    struct fan_ctx x = { .evt = evt, .who = who, .gid = gid };
    store_group_members_each(gid, fan_cb, &x);
}

/* ---------------------------------------------------------------- tạo, mời, vào */

static void handle_create(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    const char *name;
    if (!msg_get_str(req, "name", &name) || !msg_str_len_between(name, 1, 40)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    long long gid = store_group_create(me->username, name);
    if (!gid) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "tạo nhóm group_id=%lld owner=%s", gid, me->username);
    json_builder_t *d = jb_object();
    jb_put_int(d, "group_id", gid);
    msg_reply_ok(c, req, d);
}

static void handle_invite(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    char to[STORE_USERNAME_MAX + 1];
    if (!get_gid(req, &gid) || !chat_get_user(req, "username", to)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!require_member(c, req, gid))
        return;
    store_user_t *peer = chat_friend(c, req, to);
    if (!peer || !chat_store_ok(c, req, store_group_invite(gid, me->username, to),
                                "Đã là thành viên hoặc đã được mời"))
        return;

    net_log(c, "mời vào nhóm group_id=%lld: %s mời %s", gid, me->username, to);
    msg_reply_ok(c, req, NULL);
    char name[NAME_MAX_BYTES];
    if (store_group_name(gid, name, sizeof name)) {
        json_builder_t *d = jb_object();
        jb_put_int(d, "group_id", gid);
        jb_put_str(d, "name", name);
        jb_put_str(d, "from", me->username);
        chat_push_to(peer, "EVT_GROUP_INVITE", d);
    }
}

/* Trả lời {members: [...]}. */
static void reply_members(net_conn_t *c, const msg_request_t *req, long long gid)
{
    json_builder_t *d = jb_object(), *arr = jb_array();
    store_group_members_each(gid, chat_user_cb, arr);
    jb_put_arr(d, "members", arr);
    if (!store_failed())
        net_log(c, "xem thành viên nhóm group_id=%lld user=%s số người=%d", gid,
                auth_conn_user(c)->username, jb_count(arr, NULL));
    msg_reply_ok(c, req, d);
}

static void handle_accept(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    if (!get_gid(req, &gid)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!chat_store_ok(c, req, store_group_accept(gid, me->username),
                       "Không có lời mời vào nhóm này"))
        return;
    net_log(c, "vào nhóm group_id=%lld user=%s", gid, me->username);
    reply_members(c, req, gid);
    notify_members(gid, "EVT_GROUP_JOINED", me->username);
}

static void handle_decline(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    if (!get_gid(req, &gid)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!chat_store_ok(c, req, store_group_decline(gid, me->username),
                       "Không có lời mời vào nhóm này"))
        return;
    net_log(c, "từ chối lời mời nhóm group_id=%lld user=%s", gid, me->username);
    msg_reply_ok(c, req, NULL);
}

/* ---------------------------------------------------------------- đuổi, rời */

static void handle_kick(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    char target[STORE_USERNAME_MAX + 1];
    if (!get_gid(req, &gid) || !chat_get_user(req, "username", target) ||
        strcmp(target, me->username) == 0) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    store_gm_t role = store_group_role(gid, me->username);
    if (role < GM_MEMBER) {
        msg_reply_error(c, req, ERR_NOT_MEMBER, NULL);
        return;
    }
    if (role != GM_OWNER) {
        msg_reply_error(c, req, ERR_PERMISSION, NULL);
        return;
    }
    if (!chat_store_ok(c, req, store_group_leave(gid, target), "Người này không ở trong nhóm"))
        return;

    net_log(c, "đuổi khỏi nhóm group_id=%lld: %s đuổi %s", gid, me->username, target);
    msg_reply_ok(c, req, NULL);
    json_builder_t *d = jb_object();
    jb_put_int(d, "group_id", gid);
    chat_push_to(store_user_find(target), "EVT_GROUP_KICKED", d);
    notify_members(gid, "EVT_GROUP_LEFT", target);
}

struct owner_ctx {
    long long gid;
    char      name[STORE_USERNAME_MAX + 1];
};

static void owner_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    struct owner_ctx *o = ud;
    if (store_group_role(o->gid, username) == GM_OWNER)
        snprintf(o->name, sizeof o->name, "%s", username);
}

static void handle_leave(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    if (!get_gid(req, &gid)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    bool was_owner = store_group_role(gid, me->username) == GM_OWNER;
    store_status_t st = store_group_leave(gid, me->username);
    if (st == STORE_NOT_FOUND) {                  /* ở đây "không có" nghĩa là chưa vào nhóm */
        msg_reply_error(c, req, ERR_NOT_MEMBER, NULL);
        return;
    }
    if (!chat_store_ok(c, req, st, NULL))
        return;
    net_log(c, "rời nhóm group_id=%lld user=%s", gid, me->username);
    if (was_owner) {                  /* chuyển owner không có event: ghi log để kiểm chứng được */
        struct owner_ctx o = { gid, "" };
        store_group_members_each(gid, owner_cb, &o);
        if (o.name[0])
            net_log(c, "chuyển chủ nhóm group_id=%lld owner=%s", gid, o.name);
        else
            net_log(c, "xóa nhóm group_id=%lld (không còn thành viên)", gid);
    }
    msg_reply_ok(c, req, NULL);
    notify_members(gid, "EVT_GROUP_LEFT", me->username);
}

/* ---------------------------------------------------------------- danh sách */

/* Một nhóm {group_id, name, <who_key>}: who_key là "owner" (danh sách nhóm) hoặc "from" (lời mời). */
struct group_ctx {
    json_builder_t *arr;
    const char     *who_key;
};

static void group_cb(long long gid, const char *name, const char *who, void *ud)
{
    struct group_ctx *x = ud;
    json_builder_t *o = jb_object();
    jb_put_int(o, "group_id", gid);
    jb_put_str(o, "name", name);
    jb_put_str(o, x->who_key, who);
    jb_add_obj(x->arr, o);
}

static void handle_list(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    json_builder_t *d = jb_object(), *groups = jb_array(), *invites = jb_array();
    struct group_ctx gx = { groups, "owner" }, ix = { invites, "from" };
    store_group_list_each(me->username, group_cb, &gx);
    store_group_invites_each(me->username, group_cb, &ix);
    jb_put_arr(d, "groups", groups);
    jb_put_arr(d, "invites", invites);
    if (!store_failed())
        net_log(c, "xem danh sách nhóm user=%s nhóm=%d lời mời=%d", me->username,
                jb_count(groups, NULL), jb_count(invites, NULL));
    msg_reply_ok(c, req, d);
}

static void handle_members(net_conn_t *c, const msg_request_t *req)
{
    long long gid;
    if (!get_gid(req, &gid)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (require_member(c, req, gid))
        reply_members(c, req, gid);
}

/* ---------------------------------------------------------------- tin nhắn */

struct msg_ctx {
    long long   gid, msg_id, ts;
    const char *from, *text;
};

/* Đẩy EVT_GROUP_MSG cho từng thành viên khác; đẩy được thì ghi "đã giao". */
static void deliver_cb(const char *username, const char *display_name, void *ud)
{
    (void)display_name;
    struct msg_ctx *x = ud;
    if (strcmp(username, x->from) == 0)
        return;
    json_builder_t *e = chat_msg_json(x->msg_id, x->from, x->text, x->ts);
    jb_put_int(e, "group_id", x->gid);
    if (chat_push_to(store_user_find(username), "EVT_GROUP_MSG", e))
        store_msg_mark_delivered(x->msg_id, username);
}

static void handle_msg_send(net_conn_t *c, const msg_request_t *req)
{
    store_user_t *me = auth_conn_user(c);
    long long gid;
    const char *text;
    if (!get_gid(req, &gid) || !msg_get_str(req, "text", &text)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!require_member(c, req, gid) ||       /* không phải thành viên thì báo trước mọi lỗi về text */
        !chat_check_text(c, req, text))
        return;

    long long msg_id, ts;
    if (!store_group_msg_save(gid, me->username, text, &msg_id, &ts)) {
        msg_reply_error(c, req, ERR_INTERNAL, NULL);
        return;
    }
    net_log(c, "tin nhóm group_id=%lld %s msg_id=%lld", gid, me->username, msg_id);

    json_builder_t *d = jb_object();
    jb_put_int(d, "msg_id", msg_id);
    jb_put_int(d, "ts", ts);
    msg_reply_ok(c, req, d);

    struct msg_ctx x = { gid, msg_id, ts, me->username, text };
    store_group_members_each(gid, deliver_cb, &x);
}

static void handle_history(net_conn_t *c, const msg_request_t *req)
{
    long long gid;
    if (!get_gid(req, &gid)) {
        msg_reply_error(c, req, ERR_BAD_REQUEST, NULL);
        return;
    }
    if (!require_member(c, req, gid))
        return;
    json_builder_t *d = jb_object(), *arr = jb_array();
    store_group_history(gid, CHAT_HISTORY_LIMIT, chat_history_cb, arr);
    jb_put_arr(d, "history", arr);
    if (!store_failed())
        net_log(c, "xem lịch sử nhóm group_id=%lld user=%s số tin=%d", gid,
                auth_conn_user(c)->username, jb_count(arr, NULL));
    msg_reply_ok(c, req, d);
}

void group_init(void)
{
    msg_register_handler(MSG_GROUP_CREATE,   handle_create);
    msg_register_handler(MSG_GROUP_INVITE,   handle_invite);
    msg_register_handler(MSG_GROUP_ACCEPT,   handle_accept);
    msg_register_handler(MSG_GROUP_DECLINE,  handle_decline);
    msg_register_handler(MSG_GROUP_KICK,     handle_kick);
    msg_register_handler(MSG_GROUP_LEAVE,    handle_leave);
    msg_register_handler(MSG_GROUP_LIST,     handle_list);
    msg_register_handler(MSG_GROUP_MEMBERS,  handle_members);
    msg_register_handler(MSG_GROUP_MSG_SEND, handle_msg_send);
    msg_register_handler(MSG_GROUP_HISTORY,  handle_history);
}
