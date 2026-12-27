/*
 * store.c - lưu user/token vào PostgreSQL bằng libpq (xem store.h).
 *
 * Mọi câu lệnh dùng PQexecParams với tham số $1.. (không nối chuỗi SQL).
 * PQexecParams chặn thread; chấp nhận được vì server một thread và DB cùng máy.
 */
#include "store.h"

#include <openssl/crypto.h>
#include <libpq-fe.h>
#include <openssl/sha.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>

/* Mảnh SQL dùng lại: thời điểm tạo dạng mili giây, khóa hội thoại 1-1 của hai user a và b. */
#define SQL_TS(col)     "(extract(epoch FROM " col ") * 1000)::bigint"
#define SQL_DIRECT_KEY  "LEAST(a.id, b.id) || ':' || GREATEST(a.id, b.id)"

/* Số nguyên thành chuỗi làm tham số SQL. Bộ đệm là compound literal nên sống tới hết khối chứa nó. */
static const char *num_str(char *buf, long long v)
{
    snprintf(buf, 24, "%lld", v);
    return buf;
}
#define NUM(v) num_str((char[24]){0}, (v))

static PGconn         *g_db;
/* Cache user đã tải: mảng con trỏ nên địa chỉ user không đổi khi realloc. */
static store_user_t  **g_users;
static size_t          g_users_n, g_users_cap;

static void to_hex(const unsigned char *in, size_t n, char *out)
{
    static const char H[] = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        out[2 * i]     = H[in[i] >> 4];
        out[2 * i + 1] = H[in[i] & 0x0F];
    }
    out[2 * n] = '\0';
}

static bool random_hex(size_t nbytes, char *out)
{
    unsigned char buf[32];
    if (nbytes > sizeof buf)
        return false;
    size_t got = 0;
    while (got < nbytes) {
        ssize_t r = getrandom(buf + got, nbytes - got, 0);
        if (r <= 0)
            return false;
        got += (size_t)r;
    }
    to_hex(buf, nbytes, out);
    return true;
}

/* hash = hex(SHA-256(salt_hex || password)) */
static bool hash_password(const char *salt, const char *password, char *out)
{
    size_t sl = strlen(salt), pl = strlen(password);
    unsigned char *in = malloc(sl + pl);
    if (!in)
        return false;
    memcpy(in, salt, sl);
    memcpy(in + sl, password, pl);
    unsigned char digest[SHA256_DIGEST_LENGTH];
    SHA256(in, sl + pl, digest);
    OPENSSL_cleanse(in, sl + pl);
    free(in);
    to_hex(digest, sizeof digest, out);
    return true;
}

/* Salt mới (STORE_SALT_HEX_LEN + 1 byte) và hash của password với salt đó. */
static bool make_credentials(const char *password, char *salt, char *hash)
{
    return random_hex(STORE_SALT_HEX_LEN / 2, salt) && hash_password(salt, password, hash);
}

static store_user_t *cache_find(const char *username)
{
    for (size_t i = 0; i < g_users_n; i++)
        if (strcmp(g_users[i]->username, username) == 0)
            return g_users[i];
    return NULL;
}

/* Thêm *u (đã malloc) vào cache; nhận sở hữu nếu thành công. */
static bool cache_add(store_user_t *u)
{
    if (g_users_n == g_users_cap) {
        size_t cap = g_users_cap ? g_users_cap * 2 : 16;
        store_user_t **p = realloc(g_users, cap * sizeof *p);
        if (!p)
            return false;
        g_users = p;
        g_users_cap = cap;
    }
    g_users[g_users_n++] = u;
    return true;
}

static const char *db_error(void);

bool store_init(const char *conninfo)
{
    g_db = PQconnectdb(conninfo);
    if (PQstatus(g_db) != CONNECTION_OK) {
        net_log(NULL, "không kết nối được PostgreSQL: %s", db_error());
        PQfinish(g_db);
        g_db = NULL;
        return false;
    }
    return true;
}

void store_shutdown(void)
{
    for (size_t i = 0; i < g_users_n; i++)
        free(g_users[i]);
    free(g_users);
    g_users = NULL;
    g_users_n = g_users_cap = 0;
    if (g_db) {
        PQfinish(g_db);
        g_db = NULL;
    }
}

/* Thông báo lỗi của libpq, bỏ ký tự xuống dòng cuối để ghi vào một dòng log. */
static const char *db_error(void)
{
    static char buf[256];
    snprintf(buf, sizeof buf, "%.*s", (int)strcspn(PQerrorMessage(g_db), "\n"),
             PQerrorMessage(g_db));
    return buf;
}

/* Kết nối DB còn dùng được; mất (DB khởi động lại, đứt mạng) thì nối lại bằng PQreset. */
static bool db_alive(void)
{
    if (PQstatus(g_db) == CONNECTION_OK)
        return true;
    net_log(NULL, "mất kết nối PostgreSQL, nối lại");
    PQreset(g_db);
    if (PQstatus(g_db) != CONNECTION_OK) {
        net_log(NULL, "nối lại PostgreSQL thất bại: %s", db_error());
        return false;
    }
    net_log(NULL, "đã nối lại PostgreSQL");
    return true;
}

/*
 * Đang trong transaction (tx_begin ... tx_end): nối lại sẽ mở phiên mới và mất transaction
 * (DB đã tự hủy nó), nên giữa transaction không nối lại, không thử lại; lệnh lỗi thì caller
 * dừng và tx_end(false).
 */
static bool g_in_tx;

static bool g_failed;

bool store_failed(void)
{
    return g_failed;
}

void store_clear_failed(void)
{
    g_failed = false;
}

/* Chạy 1 lệnh có tham số; trả result (caller PQclear) hoặc NULL nếu lỗi nặng. */
static PGresult *run(const char *sql, int n, const char *const *params,
                     ExecStatusType expect)
{
    if (!g_db || (g_in_tx ? PQstatus(g_db) != CONNECTION_OK : !db_alive())) {
        g_failed = true;
        return NULL;
    }
    PGresult *res = PQexecParams(g_db, sql, n, NULL, params, NULL, NULL, 0);
    if (!g_in_tx && PQresultStatus(res) != expect && PQstatus(g_db) == CONNECTION_BAD) {
        /* Kết nối chết giữa chừng: nối lại rồi thử đúng một lần. Lệnh chỉ có thể đã chạy
         * rồi nếu kết nối đứt sau khi DB thực thi, trường hợp hiếm chấp nhận được. */
        PQclear(res);
        if (!db_alive()) {
            g_failed = true;
            return NULL;
        }
        res = PQexecParams(g_db, sql, n, NULL, params, NULL, NULL, 0);
    }
    if (PQresultStatus(res) != expect) {
        /* 23505 (trùng khóa) do caller tự xử lý nên không coi là lỗi ở đây. */
        const char *state = PQresultErrorField(res, PG_DIAG_SQLSTATE);
        if (!state || strcmp(state, "23505") != 0) {
            g_failed = true;
            net_log(NULL, "lỗi SQL: %s", db_error());
        }
    }
    return res;                         /* trả cả khi lỗi để caller đọc SQLSTATE */
}

/*
 * Ba cách chạy gọn cho phần còn lại của file. PQntuples/PQclear nhận NULL nên caller có
 * thể lặp và PQclear thẳng trên kết quả của query() mà không kiểm tra lỗi trước.
 */

/* SELECT (hoặc ... RETURNING): trả result (caller PQclear) hoặc NULL nếu lỗi. */
static PGresult *query(const char *sql, int n, const char *const *params)
{
    PGresult *res = run(sql, n, params, PGRES_TUPLES_OK);
    if (res && PQresultStatus(res) != PGRES_TUPLES_OK) {
        PQclear(res);
        res = NULL;
    }
    return res;
}

/* Như query() nhưng chỉ nhận đúng một dòng; 0 hoặc nhiều dòng thì NULL. */
static PGresult *query_one(const char *sql, int n, const char *const *params)
{
    PGresult *res = query(sql, n, params);
    if (res && PQntuples(res) != 1) {
        PQclear(res);
        res = NULL;
    }
    return res;
}

/* Lệnh ghi không cần biết số dòng: true nếu chạy được. */
static bool run_ok(const char *sql, int n, const char *const *params)
{
    PGresult *res = run(sql, n, params, PGRES_COMMAND_OK);
    bool ok = res && PQresultStatus(res) == PGRES_COMMAND_OK;
    PQclear(res);
    return ok;
}

/*
 * Lệnh ghi cần đúng một dòng bị ảnh hưởng: OK nếu có, NOT_FOUND nếu 0 dòng, EXISTS nếu
 * vi phạm khóa duy nhất (23505), ERROR nếu lỗi khác.
 */
static store_status_t run_one_row(const char *sql, int n, const char *const *params)
{
    PGresult *res = run(sql, n, params, PGRES_COMMAND_OK);
    if (!res)
        return STORE_ERROR;
    store_status_t st;
    if (PQresultStatus(res) == PGRES_COMMAND_OK) {
        st = strcmp(PQcmdTuples(res), "0") == 0 ? STORE_NOT_FOUND : STORE_OK;
    } else {
        const char *state = PQresultErrorField(res, PG_DIAG_SQLSTATE);
        st = (state && strcmp(state, "23505") == 0) ? STORE_EXISTS : STORE_ERROR;
    }
    PQclear(res);
    return st;
}

/* Transaction ngắn cho thao tác cần nhiều câu lệnh. tx_end(true) = COMMIT, false = ROLLBACK. */
static bool tx_begin(void)
{
    g_in_tx = run_ok("BEGIN", 0, NULL);
    return g_in_tx;
}

static bool tx_end(bool commit)
{
    bool ok = run_ok(commit ? "COMMIT" : "ROLLBACK", 0, NULL);
    g_in_tx = false;
    return ok;
}

/* ================================================================
 * User
 * ================================================================ */

bool store_user_online(const store_user_t *u)
{
    return u && net_conn_is_open(u->conn);
}

store_user_t *store_user_find(const char *username)
{
    store_user_t *u = cache_find(username);
    if (u)
        return u;

    const char *params[1] = { username };
    PGresult *res = query_one("SELECT username, display_name, password_hash, salt, id "
                              "FROM users WHERE username = $1",
                              1, params);
    if (!res)
        return NULL;

    u = calloc(1, sizeof *u);
    if (u) {
        snprintf(u->username, sizeof u->username, "%s", PQgetvalue(res, 0, 0));
        snprintf(u->display_name, sizeof u->display_name, "%s", PQgetvalue(res, 0, 1));
        snprintf(u->hash, sizeof u->hash, "%s", PQgetvalue(res, 0, 2));
        snprintf(u->salt, sizeof u->salt, "%s", PQgetvalue(res, 0, 3));
        u->id = strtoll(PQgetvalue(res, 0, 4), NULL, 10);
        if (!cache_add(u)) {
            free(u);
            u = NULL;
        }
    }
    PQclear(res);
    return u;
}

store_status_t store_user_create(const char *username, const char *display_name,
                                 const char *password)
{
    if (strlen(username) > STORE_USERNAME_MAX || strlen(display_name) > 120)
        return STORE_ERROR;

    char salt[STORE_SALT_HEX_LEN + 1], hash[STORE_HASH_HEX_LEN + 1];
    if (!make_credentials(password, salt, hash))
        return STORE_ERROR;

    const char *params[4] = { username, display_name, hash, salt };
    /* cache được nạp ở lần store_user_find đầu tiên */
    return run_one_row("INSERT INTO users (username, display_name, password_hash, salt) "
                       "VALUES ($1, $2, $3, $4)",
                       4, params);
}

bool store_user_check_password(const store_user_t *u, const char *password)
{
    char h[STORE_HASH_HEX_LEN + 1];
    if (!hash_password(u->salt, password, h))
        return false;
    return CRYPTO_memcmp(h, u->hash, STORE_HASH_HEX_LEN) == 0;
}

bool store_user_set_password(store_user_t *u, const char *password)
{
    char salt[STORE_SALT_HEX_LEN + 1], hash[STORE_HASH_HEX_LEN + 1];
    if (!make_credentials(password, salt, hash))
        return false;

    const char *p[3] = { hash, salt, u->username };
    if (!run_ok("UPDATE users SET password_hash = $1, salt = $2 WHERE username = $3", 3, p))
        return false;
    memcpy(u->salt, salt, sizeof salt);
    memcpy(u->hash, hash, sizeof hash);
    return true;
}

bool store_user_set_display_name(store_user_t *u, const char *display_name)
{
    const char *p[2] = { display_name, u->username };
    if (!run_ok("UPDATE users SET display_name = $1 WHERE username = $2", 2, p))
        return false;
    snprintf(u->display_name, sizeof u->display_name, "%s", display_name);
    return true;
}

/* ================================================================
 * Token phiên
 * ================================================================ */

bool store_token_create(const store_user_t *u, char *token_out)
{
    char token[STORE_TOKEN_HEX_LEN + 1];
    if (!random_hex(STORE_TOKEN_HEX_LEN / 2, token))
        return false;

    /* Dọn token đã hết hạn cho bảng khỏi phình; lỗi ở đây không ảnh hưởng đăng nhập. */
    run_ok("DELETE FROM sessions WHERE expires_at < now()", 0, NULL);

    /* Hạn 1 ngày khi đang kết nối; store_token_hold rút còn 60s lúc mất kết nối. */
    const char *params[2] = { token, u->username };
    if (run_one_row("INSERT INTO sessions (token, user_id, expires_at) "
                    "SELECT $1, id, now() + interval '1 day' "
                    "FROM users WHERE username = $2",
                    2, params) != STORE_OK)
        return false;
    memcpy(token_out, token, sizeof token);
    return true;
}

store_user_t *store_token_resume(const char *token)
{
    const char *p[1] = { token };
    PGresult *res = query_one("UPDATE sessions s SET expires_at = now() + interval '1 day' "
                              "FROM users u WHERE s.token = $1 AND s.expires_at > now() "
                              "AND u.id = s.user_id RETURNING u.username",
                              1, p);
    store_user_t *u = res ? store_user_find(PQgetvalue(res, 0, 0)) : NULL;
    PQclear(res);
    return u;
}

void store_token_hold(const store_user_t *u)
{
    const char *p[2] = { u->username, NUM(STORE_RESUME_HOLD_S) };
    run_ok("UPDATE sessions SET expires_at = "
           "LEAST(expires_at, now() + $2::int * interval '1 second') "
           "WHERE user_id = (SELECT id FROM users WHERE username = $1)",
           2, p);
}

void store_token_revoke(const store_user_t *u)
{
    const char *p[1] = { u->username };
    run_ok("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = $1)",
           1, p);
}

/* ================================================================
 * Bạn bè
 * ================================================================ */

bool store_are_friends(const char *a, const char *b)
{
    const char *p[2] = { a, b };
    PGresult *res = query_one(
        "SELECT 1 FROM users a, users b, friendships f "
        "WHERE a.username = $1 AND b.username = $2 "
        "AND f.user_low = LEAST(a.id, b.id) AND f.user_high = GREATEST(a.id, b.id)",
        2, p);
    bool friends = res != NULL;
    PQclear(res);
    return friends;
}

store_status_t store_friend_request(const char *from, const char *to)
{
    if (store_are_friends(from, to))
        return STORE_EXISTS;

    /* 0 dòng = không có user `to`. Chỉ mục duy nhất theo cặp: đã có lời mời chờ (kể cả
     * chiều ngược lại) thì trả EXISTS. */
    const char *p[2] = { from, to };
    return run_one_row(
        "INSERT INTO friend_requests (requester_id, addressee_id) "
        "SELECT a.id, b.id FROM users a, users b "
        "WHERE a.username = $1 AND b.username = $2",
        2, p);
}

store_status_t store_friend_accept(const char *me, const char *from)
{
    const char *p[2] = { me, from };
    /* Một câu lệnh: đổi trạng thái lời mời rồi tạo quan hệ bạn bè (nguyên tử). */
    return run_one_row(
        "WITH r AS ("
        "  UPDATE friend_requests SET status = 'accepted', responded_at = now() "
        "  WHERE status = 'pending' "
        "    AND addressee_id = (SELECT id FROM users WHERE username = $1) "
        "    AND requester_id = (SELECT id FROM users WHERE username = $2) "
        "  RETURNING requester_id, addressee_id) "
        "INSERT INTO friendships (user_low, user_high) "
        "SELECT LEAST(requester_id, addressee_id), GREATEST(requester_id, addressee_id) "
        "FROM r",
        2, p);
}

store_status_t store_friend_reject(const char *me, const char *from)
{
    const char *p[2] = { me, from };
    return run_one_row(
        "UPDATE friend_requests SET status = 'rejected', responded_at = now() "
        "WHERE status = 'pending' "
        "  AND addressee_id = (SELECT id FROM users WHERE username = $1) "
        "  AND requester_id = (SELECT id FROM users WHERE username = $2)",
        2, p);
}

store_status_t store_friend_remove(const char *me, const char *other)
{
    const char *p[2] = { me, other };
    return run_one_row(
        "DELETE FROM friendships f USING users a, users b "
        "WHERE a.username = $1 AND b.username = $2 "
        "AND f.user_low = LEAST(a.id, b.id) AND f.user_high = GREATEST(a.id, b.id)",
        2, p);
}

/* Chạy `sql` với một tham số rồi gọi cb cho từng dòng (username, display_name). */
static void each_user(const char *sql, const char *arg, store_user_cb cb, void *ud)
{
    const char *p[1] = { arg };
    PGresult *res = query(sql, 1, p);
    for (int i = 0; i < PQntuples(res); i++)
        cb(PQgetvalue(res, i, 0), PQgetvalue(res, i, 1), ud);
    PQclear(res);
}

void store_friends_each(const char *me, store_user_cb cb, void *ud)
{
    each_user("SELECT o.username, o.display_name "
              "FROM users m JOIN friendships f ON m.id IN (f.user_low, f.user_high) "
              "JOIN users o ON o.id = f.user_low + f.user_high - m.id "
              "WHERE m.username = $1 ORDER BY o.username",
              me, cb, ud);
}

void store_pending_in_each(const char *me, store_user_cb cb, void *ud)
{
    each_user("SELECT u.username, u.display_name "
              "FROM friend_requests r JOIN users u ON u.id = r.requester_id "
              "JOIN users m ON m.id = r.addressee_id "
              "WHERE m.username = $1 AND r.status = 'pending' ORDER BY u.username",
              me, cb, ud);
}

void store_pending_out_each(const char *me, store_user_cb cb, void *ud)
{
    each_user("SELECT u.username, u.display_name "
              "FROM friend_requests r JOIN users u ON u.id = r.addressee_id "
              "JOIN users m ON m.id = r.requester_id "
              "WHERE m.username = $1 AND r.status = 'pending' ORDER BY u.username",
              me, cb, ud);
}

void store_online_each(store_user_cb cb, void *ud)
{
    for (size_t i = 0; i < g_users_n; i++)
        if (store_user_online(g_users[i]))
            cb(g_users[i]->username, g_users[i]->display_name, ud);
}

/* Chép `s` vào out, thoát % _ \ để dùng trong LIKE (ký tự thoát mặc định của PostgreSQL là \). */
static char *like_escape(const char *s, char *out)
{
    for (; *s; s++) {
        if (*s == '%' || *s == '_' || *s == '\\')
            *out++ = '\\';
        *out++ = *s;
    }
    *out = '\0';
    return out;
}

/* Điều kiện chung của câu đếm và câu lấy trang: $1 = me, $2 = mẫu LIKE. */
#define SEARCH_FROM \
    "FROM users u, users m WHERE m.username = $1 AND u.id <> m.id " \
    "AND (u.username ILIKE $2 OR u.display_name ILIKE $2) "

bool store_user_search(const char *me, const char *keyword, int limit, int offset,
                       store_search_cb cb, void *ud, long long *total)
{
    if (strlen(keyword) > STORE_SEARCH_QUERY_BYTES)
        return false;

    /* Thoát ký tự có nghĩa trong LIKE nên gõ "%" hay "_" chỉ tìm đúng ký tự đó. */
    char like[2 * STORE_SEARCH_QUERY_BYTES + 3], prefix[2 * STORE_SEARCH_QUERY_BYTES + 2];
    char *end = like_escape(keyword, like + 1);
    like[0] = '%';
    memcpy(prefix, like + 1, (size_t)(end - like));      /* phần đã thoát + NUL */
    *end++ = '%';
    *end = '\0';
    strcat(prefix, "%");

    const char *pc[2] = { me, like };
    PGresult *res = query_one("SELECT count(*) " SEARCH_FROM, 2, pc);
    if (!res)
        return false;
    *total = strtoll(PQgetvalue(res, 0, 0), NULL, 10);
    PQclear(res);
    if (offset >= *total)
        return true;

    const char *pp[6] = { me, like, keyword, prefix, NUM(limit), NUM(offset) };
    res = query(
        "SELECT u.username, u.display_name, "
        "  CASE "
        "    WHEN EXISTS (SELECT 1 FROM friendships f WHERE f.user_low = LEAST(u.id, m.id) "
        "                 AND f.user_high = GREATEST(u.id, m.id)) THEN 1 "
        "    WHEN EXISTS (SELECT 1 FROM friend_requests r WHERE r.status = 'pending' "
        "                 AND r.requester_id = m.id AND r.addressee_id = u.id) THEN 2 "
        "    WHEN EXISTS (SELECT 1 FROM friend_requests r WHERE r.status = 'pending' "
        "                 AND r.requester_id = u.id AND r.addressee_id = m.id) THEN 3 "
        "    ELSE 0 END "
        SEARCH_FROM
        "ORDER BY (u.username = lower($3::text)) DESC, (u.username ILIKE $4) DESC, "
        "u.username COLLATE \"C\" "     /* theo mã ký tự, không theo locale của DB */
        "LIMIT $5::int OFFSET $6::int",
        6, pp);
    if (!res)
        return false;
    for (int i = 0; i < PQntuples(res); i++) {
        const char *username = PQgetvalue(res, i, 0);
        /* Đang online thì chắc chắn đã nằm trong cache (đã đăng nhập qua store_user_find). */
        cb(username, PQgetvalue(res, i, 1), store_user_online(cache_find(username)),
           (store_rel_t)atoi(PQgetvalue(res, i, 2)), ud);
    }
    PQclear(res);
    return true;
}

/* ================================================================
 * Tin nhắn
 * ================================================================ */

/* Chạy câu INSERT ... RETURNING id, ts của tin vừa lưu. */
static bool save_msg(const char *sql, int n, const char *const *params,
                     long long *msg_id, long long *ts_ms)
{
    PGresult *res = query_one(sql, n, params);
    bool ok = res != NULL;
    if (ok) {
        *msg_id = strtoll(PQgetvalue(res, 0, 0), NULL, 10);
        *ts_ms = strtoll(PQgetvalue(res, 0, 1), NULL, 10);
    }
    PQclear(res);
    return ok;
}

bool store_msg_save(const char *from, const char *to, const char *text,
                    bool delivered, long long *msg_id, long long *ts_ms)
{
    const char *p2[2] = { from, to };
    if (!run_ok("INSERT INTO conversations (type, direct_key) "
                "SELECT 'direct', " SQL_DIRECT_KEY " "
                "FROM users a, users b WHERE a.username = $1 AND b.username = $2 "
                "ON CONFLICT (direct_key) DO NOTHING",
                2, p2))
        return false;

    /* Tin và biên nhận trong một câu lệnh nên hoặc có cả hai hoặc không có gì.
     * Biên nhận: delivered_at NULL = tin offline chưa giao. */
    const char *p4[4] = { from, to, text, delivered ? "t" : "f" };
    return save_msg(
        "WITH m AS ("
        "  INSERT INTO messages (conversation_id, sender_id, text) "
        "  SELECT c.id, a.id, $3 FROM users a, users b, conversations c "
        "  WHERE a.username = $1 AND b.username = $2 "
        "  AND c.direct_key = " SQL_DIRECT_KEY " "
        "  RETURNING id, created_at), "
        "r AS ("
        "  INSERT INTO message_receipts (message_id, user_id, delivered_at) "
        "  SELECT m.id, b.id, CASE WHEN $4::boolean THEN now() END "
        "  FROM m, users b WHERE b.username = $2) "
        "SELECT id, " SQL_TS("created_at") " FROM m",
        4, p4, msg_id, ts_ms);
}

void store_msg_history(const char *a, const char *b, int limit,
                       store_msg_cb cb, void *ud)
{
    const char *p[2] = { a, b };
    PGresult *res = query_one("SELECT c.id FROM conversations c, users a, users b "
                              "WHERE a.username = $1 AND b.username = $2 "
                              "AND c.direct_key = " SQL_DIRECT_KEY,
                              2, p);
    if (res)                            /* hội thoại nào cũng là một conversations.id */
        store_group_history(strtoll(PQgetvalue(res, 0, 0), NULL, 10), limit, cb, ud);
    PQclear(res);
}

/* ================================================================
 * Tin chưa giao (offline)
 * ================================================================ */

void store_offline_each(const char *username, int limit, store_offline_cb cb, void *ud)
{
    const char *p[2] = { username, NUM(limit) };
    /* Tin nhóm chỉ giao nếu người nhận vẫn còn trong nhóm. */
    PGresult *res = query(
        "SELECT m.id, s.username, m.text, " SQL_TS("m.created_at") ", "
        "       CASE WHEN c.type = 'group' THEN c.id ELSE 0 END "
        "FROM message_receipts r "
        "JOIN messages m ON m.id = r.message_id "
        "JOIN conversations c ON c.id = m.conversation_id "
        "JOIN users s ON s.id = m.sender_id "
        "WHERE r.user_id = (SELECT id FROM users WHERE username = $1) "
        "  AND r.delivered_at IS NULL AND m.deleted_at IS NULL "
        "  AND (c.type = 'direct' OR EXISTS ("
        "       SELECT 1 FROM conversation_members cm WHERE cm.conversation_id = c.id "
        "       AND cm.user_id = r.user_id AND cm.status = 'active')) "
        "ORDER BY m.id LIMIT $2::int",
        2, p);
    for (int i = 0; i < PQntuples(res); i++)
        cb(strtoll(PQgetvalue(res, i, 0), NULL, 10), strtoll(PQgetvalue(res, i, 4), NULL, 10),
           PQgetvalue(res, i, 1), PQgetvalue(res, i, 2),
           strtoll(PQgetvalue(res, i, 3), NULL, 10), ud);
    PQclear(res);
}

bool store_offline_ack(const char *username, long long up_to)
{
    const char *p[2] = { username, NUM(up_to) };
    return run_ok("UPDATE message_receipts SET delivered_at = now() "
                  "WHERE delivered_at IS NULL AND message_id <= $2::bigint "
                  "AND user_id = (SELECT id FROM users WHERE username = $1)",
                  2, p);
}

bool store_msg_mark_delivered(long long msg_id, const char *username)
{
    const char *p[2] = { NUM(msg_id), username };
    return run_one_row("UPDATE message_receipts SET delivered_at = now() "
                       "WHERE message_id = $1::bigint "
                       "AND user_id = (SELECT id FROM users WHERE username = $2)",
                       2, p) == STORE_OK;
}

/* ================================================================
 * Nhóm chat. group_id chính là conversations.id (type = 'group').
 * ================================================================ */

long long store_group_create(const char *owner, const char *name)
{
    const char *p[2] = { owner, name };
    PGresult *res = query_one(
        "WITH c AS (INSERT INTO conversations (type, name) VALUES ('group', $2) RETURNING id) "
        "INSERT INTO conversation_members (conversation_id, user_id, role, status, joined_at) "
        "SELECT c.id, u.id, 'owner', 'active', now() FROM c, users u WHERE u.username = $1 "
        "RETURNING conversation_id",
        2, p);
    long long gid = res ? strtoll(PQgetvalue(res, 0, 0), NULL, 10) : 0;
    PQclear(res);
    return gid;
}

store_gm_t store_group_role(long long gid, const char *username)
{
    const char *p[2] = { NUM(gid), username };
    PGresult *res = query_one("SELECT m.status, m.role FROM conversation_members m "
                              "JOIN users u ON u.id = m.user_id "
                              "WHERE m.conversation_id = $1::bigint AND u.username = $2",
                              2, p);
    store_gm_t role = GM_NONE;
    if (res) {
        if (strcmp(PQgetvalue(res, 0, 0), "invited") == 0)
            role = GM_INVITED;
        else
            role = strcmp(PQgetvalue(res, 0, 1), "owner") == 0 ? GM_OWNER : GM_MEMBER;
    }
    PQclear(res);
    return role;
}

bool store_group_name(long long gid, char *out, size_t cap)
{
    const char *p[1] = { NUM(gid) };
    PGresult *res = query_one("SELECT name FROM conversations WHERE id = $1::bigint AND type = 'group'",
                              1, p);
    bool ok = res != NULL;
    if (ok)
        snprintf(out, cap, "%s", PQgetvalue(res, 0, 0));
    PQclear(res);
    return ok;
}

store_status_t store_group_invite(long long gid, const char *from, const char *to)
{
    const char *pc[1] = { NUM(gid) };
    PGresult *res = query_one("SELECT count(*) FROM conversation_members WHERE conversation_id = $1::bigint",
                              1, pc);
    if (!res)
        return STORE_ERROR;
    long n = strtol(PQgetvalue(res, 0, 0), NULL, 10);
    PQclear(res);
    if (n >= STORE_GROUP_MAX)
        return STORE_FULL;

    /* khóa chính (nhóm, user) trùng thì EXISTS */
    const char *p[3] = { NUM(gid), to, from };
    return run_one_row("INSERT INTO conversation_members (conversation_id, user_id, status, invited_by) "
                       "SELECT $1::bigint, t.id, 'invited', f.id FROM users t, users f "
                       "WHERE t.username = $2 AND f.username = $3",
                       3, p);
}

store_status_t store_group_accept(long long gid, const char *username)
{
    const char *p[2] = { NUM(gid), username };
    return run_one_row("UPDATE conversation_members SET status = 'active', joined_at = now() "
                       "WHERE conversation_id = $1::bigint AND status = 'invited' "
                       "AND user_id = (SELECT id FROM users WHERE username = $2)",
                       2, p);
}

store_status_t store_group_decline(long long gid, const char *username)
{
    const char *p[2] = { NUM(gid), username };
    return run_one_row("DELETE FROM conversation_members "
                       "WHERE conversation_id = $1::bigint AND status = 'invited' "
                       "AND user_id = (SELECT id FROM users WHERE username = $2)",
                       2, p);
}

/* Các bước rời nhóm; chạy trong transaction của store_group_leave. */
static store_status_t group_leave_steps(long long gid, const char *username)
{
    const char *p[2] = { NUM(gid), username };
    PGresult *res = query("DELETE FROM conversation_members "
                          "WHERE conversation_id = $1::bigint AND status = 'active' "
                          "AND user_id = (SELECT id FROM users WHERE username = $2) "
                          "RETURNING role",
                          2, p);
    if (!res)
        return STORE_ERROR;
    bool removed = PQntuples(res) == 1;
    bool was_owner = removed && strcmp(PQgetvalue(res, 0, 0), "owner") == 0;
    PQclear(res);
    if (!removed)
        return STORE_NOT_FOUND;
    if (!was_owner)
        return STORE_OK;

    /* Owner rời: người vào nhóm sớm nhất làm owner; không còn ai thì xóa nhóm. */
    store_status_t st = run_one_row(
        "UPDATE conversation_members SET role = 'owner' "
        "WHERE conversation_id = $1::bigint AND user_id = ("
        "  SELECT user_id FROM conversation_members "
        "  WHERE conversation_id = $1::bigint AND status = 'active' "
        "  ORDER BY joined_at, user_id LIMIT 1)",
        1, p);
    if (st == STORE_NOT_FOUND)
        st = run_one_row("DELETE FROM conversations WHERE id = $1::bigint", 1, p);
    return st == STORE_OK ? STORE_OK : STORE_ERROR;
}

store_status_t store_group_leave(long long gid, const char *username)
{
    if (!tx_begin())
        return STORE_ERROR;
    store_status_t st = group_leave_steps(gid, username);
    bool ended = tx_end(st == STORE_OK);          /* NOT_FOUND / lỗi thì hủy hết */
    return (st == STORE_OK && !ended) ? STORE_ERROR : st;
}

void store_group_members_each(long long gid, store_user_cb cb, void *ud)
{
    each_user("SELECT u.username, u.display_name FROM conversation_members m "
              "JOIN users u ON u.id = m.user_id "
              "WHERE m.conversation_id = $1::bigint AND m.status = 'active' "
              "ORDER BY m.joined_at, u.username",
              NUM(gid), cb, ud);
}

static void each_group(const char *sql, const char *username, store_group_cb cb, void *ud)
{
    const char *p[1] = { username };
    PGresult *res = query(sql, 1, p);
    for (int i = 0; i < PQntuples(res); i++)
        cb(strtoll(PQgetvalue(res, i, 0), NULL, 10), PQgetvalue(res, i, 1),
           PQgetvalue(res, i, 2), ud);
    PQclear(res);
}

void store_group_list_each(const char *username, store_group_cb cb, void *ud)
{
    each_group("SELECT c.id, c.name, o.username "
               "FROM conversation_members m "
               "JOIN users me ON me.id = m.user_id "
               "JOIN conversations c ON c.id = m.conversation_id "
               "JOIN conversation_members om ON om.conversation_id = c.id AND om.role = 'owner' "
               "JOIN users o ON o.id = om.user_id "
               "WHERE me.username = $1 AND m.status = 'active' ORDER BY c.id",
               username, cb, ud);
}

void store_group_invites_each(const char *username, store_group_cb cb, void *ud)
{
    each_group("SELECT c.id, c.name, COALESCE(f.username, '') "
               "FROM conversation_members m "
               "JOIN users me ON me.id = m.user_id "
               "JOIN conversations c ON c.id = m.conversation_id "
               "LEFT JOIN users f ON f.id = m.invited_by "
               "WHERE me.username = $1 AND m.status = 'invited' ORDER BY c.id",
               username, cb, ud);
}

bool store_group_msg_save(long long gid, const char *from, const char *text,
                          long long *msg_id, long long *ts_ms)
{
    const char *p[3] = { NUM(gid), from, text };
    /* Tin + biên nhận chưa giao cho mọi thành viên khác, trong một câu lệnh. */
    return save_msg(
        "WITH m AS ("
        "  INSERT INTO messages (conversation_id, sender_id, text) "
        "  SELECT $1::bigint, id, $3 FROM users WHERE username = $2 "
        "  RETURNING id, sender_id, created_at), "
        "r AS ("
        "  INSERT INTO message_receipts (message_id, user_id) "
        "  SELECT m.id, cm.user_id FROM m, conversation_members cm "
        "  WHERE cm.conversation_id = $1::bigint AND cm.status = 'active' "
        "  AND cm.user_id <> m.sender_id) "
        "SELECT id, " SQL_TS("created_at") " FROM m",
        3, p, msg_id, ts_ms);
}

/* Lịch sử của một hội thoại (nhóm hoặc 1-1, đều là conversations.id), cũ trước mới sau. */
void store_group_history(long long gid, int limit, store_msg_cb cb, void *ud)
{
    const char *p[2] = { NUM(gid), NUM(limit) };
    PGresult *res = query(
        "SELECT * FROM ("
        "  SELECT m.id, s.username, m.text, " SQL_TS("m.created_at") " AS ts "
        "  FROM messages m JOIN users s ON s.id = m.sender_id "
        "  WHERE m.conversation_id = $1::bigint AND m.deleted_at IS NULL "
        "  ORDER BY m.id DESC LIMIT $2::int) t ORDER BY id",
        2, p);
    for (int i = 0; i < PQntuples(res); i++)
        cb(strtoll(PQgetvalue(res, i, 0), NULL, 10), PQgetvalue(res, i, 1),
           PQgetvalue(res, i, 2), strtoll(PQgetvalue(res, i, 3), NULL, 10), ud);
    PQclear(res);
}
