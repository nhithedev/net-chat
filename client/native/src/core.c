/*
 * core.c - lõi mạng netchat-core (protocol-v2.md mục 10).
 *
 * Chương trình độc lập do Electron main khởi chạy (qua wsl.exe trên Windows), nói chuyện
 * với main bằng stdin/stdout (pipe.h) và với server bằng TCP (conn.h). Mọi message nghiệp vụ
 * được chuyển nguyên văn; lõi chỉ lo kết nối, HELLO, khung + seq/ack, mã hóa, PING,
 * kết nối lại + RESUME và log khung.
 *
 * Hai thread blocking:
 *   - RX ("quản lý kết nối"): chờ lệnh connect, mở kết nối, HELLO, rồi recv -> ghép khung
 *     -> giải mã -> RECV ra pipe. Khi mất kết nối thì tự kết nối lại (backoff + RESUME).
 *   - TX (thread chính): đọc stdin, xử lý SEND/CTRL, và là bộ đếm giờ PING (poll stdin
 *     với timeout). Khi stdin đóng (Electron thoát) thì lõi tự thoát.
 * Một mutex (g.mu) bảo vệ trạng thái; recv chạy ngoài mutex. TX chỉ gửi khi state == OPEN
 * và giữ g.mu suốt lúc gửi, nên RX không thể đóng fd giữa chừng.
 *
 * Trạng thái báo lên main (PK_STATUS): connecting | open | reconnecting | restored | closed
 * (kèm reason khi closed: client_closed, connect_failed, connection_lost,
 * token_invalid, resume_timeout, kicked, logout).
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "cJSON.h"
#include "conn.h"
#include "framelog.h"
#include "pipe.h"

#define CORE_VERSION        "core/0.1"
#define DEFAULT_PORT        9000
#define DEFAULT_PING_MS     5000
#define CONNECT_TIMEOUT_MS  3000
#define HELLO_TIMEOUT_MS    5000
#define RESUME_WINDOW_MS    60000      /* server giữ phiên 60 giây (protocol-v2 mục 4.3) */
#define BACKOFF_MIN_MS      500
#define BACKOFF_MAX_MS      5000
#define ERR_TOKEN_INVALID   1003
#define ERR_TOO_LARGE       8

typedef enum { ST_CLOSED, ST_CONNECTING, ST_OPEN, ST_RECONNECTING } state_t;

static struct {
    pthread_mutex_t mu;
    pthread_cond_t  cv;
    state_t         state;
    conn_t          conn;
    char            token[128];
    char            host[256];
    int             port;
    int             want_connect;      /* main vừa yêu cầu connect */
    int             want_close;        /* main yêu cầu đóng */
    int             quit;              /* stdin đã đóng */
    int             logging_out;       /* vừa nhận LOGOUT_RES ok: server sắp đóng, đừng nối lại */
    int             req_ping_ms;       /* chu kỳ PING đề nghị trong HELLO */
    int             ping_ms;           /* chu kỳ server chọn */
    int64_t         ping_sent;         /* lúc gửi PING gần nhất, để log độ trễ PONG */
    int64_t         last_tx;           /* lần gửi khung gần nhất (đồng hồ monotonic, ms) */
    unsigned        kseq;              /* id k-N của message do lõi tự gửi, tính theo từng kết nối */
} g = {
    .mu = PTHREAD_MUTEX_INITIALIZER,
    .state = ST_CLOSED,
    .req_ping_ms = DEFAULT_PING_MS,
    .ping_ms = DEFAULT_PING_MS,
};

/* ================================================================
 * Tiện ích
 * ================================================================ */

static int64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void status(const char *state, const char *reason)
{
    char buf[128];
    int n;
    if (reason)
        n = snprintf(buf, sizeof buf, "{\"state\":\"%s\",\"reason\":\"%s\"}", state, reason);
    else
        n = snprintf(buf, sizeof buf, "{\"state\":\"%s\"}", state);
    pipe_send(PK_STATUS, buf, (size_t)n);
}

static void audit_sink(const char *line)
{
    pipe_send(PK_AUDIT, line, strlen(line));
}

static int starts_with(const char *p, uint32_t len, const char *lit)
{
    size_t n = strlen(lit);
    return len >= n && memcmp(p, lit, n) == 0;
}

/* Token là chuỗi hex từ server; lõi dựng RESUME bằng snprintf nên chỉ nhận ký tự an toàn. */
static int valid_token(const char *s)
{
    size_t n = strlen(s);
    if (n == 0 || n >= sizeof g.token)
        return 0;
    for (; *s; s++)
        if (!((*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'z') ||
              (*s >= 'A' && *s <= 'Z') || *s == '-' || *s == '_'))
            return 0;
    return 1;
}

/* Gỡ kết nối khỏi trạng thái dùng chung: TX không còn thấy fd này nữa. */
static void drop_conn(int next)         /* next < 0: giữ nguyên trạng thái */
{
    pthread_mutex_lock(&g.mu);
    if (next >= 0)
        g.state = (state_t)next;
    conn_close(&g.conn);
    pthread_mutex_unlock(&g.mu);
}

static int should_abort(void)
{
    pthread_mutex_lock(&g.mu);
    int r = g.want_close || g.quit;
    pthread_mutex_unlock(&g.mu);
    return r;
}

/* Ngủ ms mili giây, đánh thức sớm khi có yêu cầu đóng/thoát. Trả 1 nếu bị đánh thức vì thế. */
static int sleep_interruptible(int ms)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    ts.tv_sec += ms / 1000;
    ts.tv_nsec += (long)(ms % 1000) * 1000000L;
    if (ts.tv_nsec >= 1000000000L) {
        ts.tv_sec++;
        ts.tv_nsec -= 1000000000L;
    }
    pthread_mutex_lock(&g.mu);
    while (!g.want_close && !g.quit) {
        if (pthread_cond_timedwait(&g.cv, &g.mu, &ts) == ETIMEDOUT)
            break;
    }
    int r = g.want_close || g.quit;
    pthread_mutex_unlock(&g.mu);
    return r;
}

/* ================================================================
 * Bắt tay: HELLO, RESUME
 * ================================================================ */

/* 1 = có khung; 0 = server đóng hoặc lỗi; -1 = hết giờ. */
static int wait_frame(conn_t *c, int timeout_ms, char **p, uint32_t *len)
{
    int64_t end = now_ms() + timeout_ms;
    for (;;) {
        int r = conn_next(c, p, len);
        if (r == 1)
            return 1;
        if (r < 0)
            return 0;
        int64_t left = end - now_ms();
        if (left <= 0)
            return -1;
        int n = conn_recv(c, (int)left);
        if (n == -2)
            return -1;
        if (n <= 0)
            return 0;
    }
}

static int do_hello(conn_t *c)
{
    char msg[256];
    int n = snprintf(msg, sizeof msg,
                     "{\"type\":\"HELLO\",\"id\":\"k-%u\",\"data\":{\"proto\":1,"
                     "\"client\":\"" CORE_VERSION "\",\"enc\":[\"caesar\"],\"ping_ms\":%d}}",
                     __atomic_add_fetch(&g.kseq, 1, __ATOMIC_RELAXED), g.req_ping_ms);
    if (conn_send(c, msg, (uint32_t)n) != 0)
        return -1;

    char *p;
    uint32_t len;
    if (wait_frame(c, HELLO_TIMEOUT_MS, &p, &len) != 1)
        return -1;

    cJSON *j = cJSON_ParseWithLength(p, len);
    int rc = -1;
    if (j) {
        cJSON *type = cJSON_GetObjectItemCaseSensitive(j, "type");
        cJSON *ok   = cJSON_GetObjectItemCaseSensitive(j, "ok");
        cJSON *data = cJSON_GetObjectItemCaseSensitive(j, "data");
        cJSON *enc  = data ? cJSON_GetObjectItemCaseSensitive(data, "enc") : NULL;
        cJSON *cid  = data ? cJSON_GetObjectItemCaseSensitive(data, "conn_id") : NULL;
        cJSON *ping = data ? cJSON_GetObjectItemCaseSensitive(data, "ping_ms") : NULL;
        if (cJSON_IsString(type) && strcmp(type->valuestring, "HELLO_RES") == 0 &&
            cJSON_IsTrue(ok) && cJSON_IsNumber(cid) && cid->valuedouble >= 1) {
            conn_set_cipher(c, cJSON_IsString(enc) && strcmp(enc->valuestring, "caesar") == 0);
            conn_set_id(c, (uint64_t)cid->valuedouble);
            if (cJSON_IsNumber(ping) && ping->valueint >= 500)
                g.ping_ms = ping->valueint;
            rc = 0;
        }
        cJSON_Delete(j);
    }
    return rc;
}

/* 0 = RESUME ok; 1 = ERR_TOKEN_INVALID; -1 = thất bại khác (thử lại được). */
static int do_resume(conn_t *c, const char *token)
{
    unsigned id = __atomic_add_fetch(&g.kseq, 1, __ATOMIC_RELAXED);
    char msg[256];
    int n = snprintf(msg, sizeof msg,
                     "{\"type\":\"RESUME\",\"id\":\"k-%u\",\"data\":{\"token\":\"%s\"}}", id, token);
    if (conn_send(c, msg, (uint32_t)n) != 0)
        return -1;

    char want[24];
    snprintf(want, sizeof want, "k-%u", id);
    int64_t end = now_ms() + HELLO_TIMEOUT_MS;
    for (;;) {
        char *p;
        uint32_t len;
        int64_t left = end - now_ms();
        if (left <= 0 || wait_frame(c, (int)left, &p, &len) != 1)
            return -1;
        cJSON *j = cJSON_ParseWithLength(p, len);
        if (!j)
            continue;
        cJSON *type = cJSON_GetObjectItemCaseSensitive(j, "type");
        cJSON *rid  = cJSON_GetObjectItemCaseSensitive(j, "id");
        if (!(cJSON_IsString(type) && strcmp(type->valuestring, "RESUME_RES") == 0 &&
              cJSON_IsString(rid) && strcmp(rid->valuestring, want) == 0)) {
            cJSON_Delete(j);
            continue;                            /* chưa đăng nhập nên không có gì đáng giữ */
        }
        int rc = -1;
        if (cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(j, "ok"))) {
            rc = 0;
        } else {
            cJSON *err  = cJSON_GetObjectItemCaseSensitive(j, "error");
            cJSON *code = err ? cJSON_GetObjectItemCaseSensitive(err, "code") : NULL;
            if (cJSON_IsNumber(code) && code->valueint == ERR_TOKEN_INVALID)
                rc = 1;
        }
        cJSON_Delete(j);
        return rc;
    }
}

/*
 * Mở kết nối + HELLO (+ RESUME nếu token != NULL).
 * 0 = xong, conn đã gắn vào g.conn; 1 = token_invalid; -1 = thất bại thử lại được; -2 = bị yêu cầu đóng.
 * Khi khác 0, kết nối đã được dọn.
 */
static int open_session(const char *host, int port, const char *token)
{
    char err[160];
    int fd = conn_connect(host, port, CONNECT_TIMEOUT_MS, err, sizeof err);
    if (fd < 0) {
        conn_log(NULL, "không kết nối được %s:%d (%s)", host, port, err);
        return should_abort() ? -2 : -1;
    }

    pthread_mutex_lock(&g.mu);
    g.kseq = 0;
    conn_attach(&g.conn, fd);
    int abort_now = g.want_close || g.quit;
    pthread_mutex_unlock(&g.mu);
    if (abort_now) {
        drop_conn(-1);
        return -2;
    }

    int rc = do_hello(&g.conn);
    if (rc != 0) {
        conn_log(NULL, "HELLO với %s:%d thất bại", host, port);
        drop_conn(-1);
        return should_abort() ? -2 : -1;
    }
    conn_log(&g.conn, "kết nối tới %s:%d, HELLO enc=%s ping_ms=%d", host, port,
             g.conn.cipher ? "caesar" : "none", g.ping_ms);

    if (token) {
        rc = do_resume(&g.conn, token);
        if (rc != 0) {
            conn_log(&g.conn, rc == 1 ? "RESUME bị từ chối: token không còn hiệu lực !!"
                                      : "RESUME thất bại !!");
            drop_conn(-1);
            if (rc == 1)
                return 1;
            return should_abort() ? -2 : -1;
        }
        conn_log(&g.conn, "RESUME thành công");
    }
    return 0;
}

/* ================================================================
 * Vòng nhận
 * ================================================================ */

typedef enum { END_LOST, END_CLOSE_REQ, END_QUIT, END_KICKED, END_LOGOUT } end_t;

/* Sau khi chuyển khung lên main, nhận ra vài message mà lõi phải phản ứng. */
static end_t inspect(const char *p, uint32_t len)
{
    if (starts_with(p, len, "{\"type\":\"EVT_KICKED\"") && strstr(p, "login_elsewhere"))
        return END_KICKED;                       /* nơi khác đã đăng nhập: đừng giành lại */

    if (starts_with(p, len, "{\"type\":\"LOGOUT_RES\"")) {
        cJSON *j = cJSON_ParseWithLength(p, len);
        if (j && cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(j, "ok"))) {
            pthread_mutex_lock(&g.mu);
            g.token[0] = '\0';                   /* đăng xuất chủ động: server sắp đóng, không nối lại */
            g.logging_out = 1;
            pthread_mutex_unlock(&g.mu);
        }
        cJSON_Delete(j);
    }
    return END_LOST;                             /* nghĩa là "chưa kết thúc" */
}

static end_t rx_loop(void)
{
    conn_t *c = &g.conn;
    for (;;) {
        char *p;
        uint32_t len;
        int r;
        while ((r = conn_next(c, &p, &len)) == 1) {
            pipe_send(PK_RECV, p, len);
            if (starts_with(p, len, "{\"type\":\"PONG\""))
                conn_log(c, "nhận PONG sau %lld ms", (long long)(now_ms() - g.ping_sent));
            else if (starts_with(p, len, "{\"type\":\"EVT_KICKED\"") && strstr(p, "timeout"))
                conn_log(c, "server đóng kết nối do im lặng quá hạn");
            if (inspect(p, len) == END_KICKED) {
                conn_log(c, "bị đá: đăng nhập ở nơi khác, không nối lại");
                return END_KICKED;
            }
        }
        if (r < 0) {
            conn_log(c, "lỗi khung nhận (length ngoài 1..65536), đóng !!");
            break;
        }
        int n = conn_recv(c, -1);
        if (n <= 0) {
            if (n < 0)
                conn_log(c, "recv lỗi: %s !!", strerror(errno));
            else
                conn_log(c, "kết nối TCP đã đóng");
            break;
        }
    }

    pthread_mutex_lock(&g.mu);
    end_t e = g.quit ? END_QUIT : g.want_close ? END_CLOSE_REQ : g.logging_out ? END_LOGOUT : END_LOST;
    pthread_mutex_unlock(&g.mu);
    return e;
}

/* ================================================================
 * Phiên kết nối: connect, nhận, nối lại
 * ================================================================ */

static void finish(const char *reason)
{
    pthread_mutex_lock(&g.mu);
    g.state = ST_CLOSED;
    g.token[0] = '\0';
    g.want_close = 0;
    g.logging_out = 0;
    pthread_mutex_unlock(&g.mu);
    status("closed", reason);
}

static void set_open(void)
{
    pthread_mutex_lock(&g.mu);
    g.state = ST_OPEN;
    g.last_tx = now_ms();
    pthread_mutex_unlock(&g.mu);
}

/* Trả NULL nếu đã vào lại được; nếu không thì lý do để báo closed. NULL kèm *aborted = 1 nếu bị đóng. */
static const char *reconnect(const char *host, int port, int *aborted)
{
    int64_t t0 = now_ms();
    int attempt = 0;
    for (;;) {
        int delay = BACKOFF_MIN_MS << (attempt < 4 ? attempt : 4);
        if (delay > BACKOFF_MAX_MS)
            delay = BACKOFF_MAX_MS;
        attempt++;
        delay = (int)(delay * (0.8 + 0.4 * ((double)rand() / RAND_MAX)));     /* jitter ±20% */
        if (sleep_interruptible(delay)) {
            *aborted = 1;
            return NULL;
        }
        if (now_ms() - t0 > RESUME_WINDOW_MS)
        {
            conn_log(NULL, "bỏ cuộc: quá %d giây không khôi phục được phiên", RESUME_WINDOW_MS / 1000);
            return "resume_timeout";
        }

        char token[sizeof g.token];
        pthread_mutex_lock(&g.mu);
        snprintf(token, sizeof token, "%s", g.token);
        pthread_mutex_unlock(&g.mu);
        if (!token[0])
            return "connection_lost";            /* token bị xóa trong lúc chờ */

        conn_log(NULL, "nối lại lần %d (đã mất %lld ms)", attempt, (long long)(now_ms() - t0));
        int rc = open_session(host, port, token);
        if (rc == 0)
            return NULL;
        if (rc == -2) {
            *aborted = 1;
            return NULL;
        }
        if (rc == 1)
            return "token_invalid";
    }
}

static void run_session(const char *host, int port)
{
    status("connecting", NULL);
    if (should_abort()) {
        finish("client_closed");
        return;
    }
    int rc = open_session(host, port, NULL);
    if (rc != 0) {
        finish(rc == -2 ? "client_closed" : "connect_failed");
        return;
    }
    set_open();
    status("open", NULL);

    for (;;) {
        end_t e = rx_loop();
        drop_conn(ST_RECONNECTING);               /* TX thôi gửi vào fd đã chết */

        const char *reason = NULL;
        switch (e) {
        case END_QUIT:
            return;
        case END_CLOSE_REQ:
            finish("client_closed");
            return;
        case END_KICKED:
            finish("kicked");
            return;
        case END_LOGOUT:
            finish("logout");
            return;
        case END_LOST:
            break;
        }

        pthread_mutex_lock(&g.mu);
        int has_token = g.token[0] != '\0';
        pthread_mutex_unlock(&g.mu);
        if (!has_token) {
            finish("connection_lost");
            return;
        }

        status("reconnecting", NULL);
        int aborted = 0;
        reason = reconnect(host, port, &aborted);
        if (aborted) {
            pthread_mutex_lock(&g.mu);
            int quit = g.quit;
            pthread_mutex_unlock(&g.mu);
            if (quit)
                return;
            finish("client_closed");
            return;
        }
        if (reason) {
            finish(reason);
            return;
        }
        set_open();
        status("restored", NULL);
        status("open", NULL);
    }
}

static void *rx_thread(void *arg)
{
    (void)arg;
    for (;;) {
        pthread_mutex_lock(&g.mu);
        while (!g.want_connect && !g.quit)
            pthread_cond_wait(&g.cv, &g.mu);
        if (g.quit) {
            pthread_mutex_unlock(&g.mu);
            return NULL;
        }
        char host[sizeof g.host];
        snprintf(host, sizeof host, "%s", g.host);
        int port = g.port;
        g.want_connect = 0;
        pthread_mutex_unlock(&g.mu);

        run_session(host, port);
    }
}

/* ================================================================
 * Thread TX: stdin -> server, PING
 * ================================================================ */

/* Request quá lớn không thể đóng khung: trả lỗi cho đúng id để main không phải chờ hết giờ. */
static void reply_too_large(const char *body)
{
    cJSON *j = cJSON_Parse(body);
    cJSON *type = j ? cJSON_GetObjectItemCaseSensitive(j, "type") : NULL;
    cJSON *id   = j ? cJSON_GetObjectItemCaseSensitive(j, "id") : NULL;
    if (cJSON_IsString(type) && cJSON_IsString(id)) {
        char t[80];
        snprintf(t, sizeof t, "%s_RES", type->valuestring);
        cJSON *r = cJSON_CreateObject();
        cJSON_AddStringToObject(r, "type", t);
        cJSON_AddStringToObject(r, "id", id->valuestring);
        cJSON_AddFalseToObject(r, "ok");
        cJSON *e = cJSON_AddObjectToObject(r, "error");
        cJSON_AddNumberToObject(e, "code", ERR_TOO_LARGE);
        cJSON_AddStringToObject(e, "message", "Yêu cầu quá lớn (tối đa 65536 byte)");
        char *s = cJSON_PrintUnformatted(r);
        if (s)
            pipe_send(PK_RECV, s, strlen(s));
        free(s);
        cJSON_Delete(r);
    }
    cJSON_Delete(j);
}

static void send_user(const char *body, size_t len)
{
    int too_large = 0;
    pthread_mutex_lock(&g.mu);
    if (g.state != ST_OPEN) {
        conn_log_drop(&g.conn, body, (uint32_t)len);   /* khung bị bỏ vì không có kết nối */
    } else {
        int rc = conn_send(&g.conn, body, (uint32_t)len);
        g.last_tx = now_ms();
        if (rc == -2)
            too_large = 1;
        else if (rc < 0)
            conn_shutdown(&g.conn);                    /* RX thấy EOF và lo phần nối lại */
    }
    pthread_mutex_unlock(&g.mu);
    if (too_large)
        reply_too_large(body);
}

static void send_ping(void)
{
    pthread_mutex_lock(&g.mu);
    if (g.state == ST_OPEN && now_ms() - g.last_tx >= g.ping_ms) {
        char msg[64];
        int n = snprintf(msg, sizeof msg, "{\"type\":\"PING\",\"id\":\"k-%u\"}",
                         __atomic_add_fetch(&g.kseq, 1, __ATOMIC_RELAXED));
        conn_log(&g.conn, "gửi PING (rảnh %lld ms)", (long long)(now_ms() - g.last_tx));
        g.ping_sent = now_ms();
        if (conn_send(&g.conn, msg, (uint32_t)n) != 0)
            conn_shutdown(&g.conn);
        g.last_tx = now_ms();
    }
    pthread_mutex_unlock(&g.mu);
}

/* Client tự đóng (tắt app, lệnh close) khi còn phiên: gửi LOGOUT để server không giữ phiên.
 * Rớt mạng không đi qua đây nên vẫn RESUME được. Chờ tối đa 1 giây cho LOGOUT_RES. */
static void logout_before_close(void)
{
    pthread_mutex_lock(&g.mu);
    int wait = g.state == ST_OPEN && g.token[0] != '\0';
    if (wait) {
        char msg[64];
        int n = snprintf(msg, sizeof msg, "{\"type\":\"LOGOUT\",\"id\":\"k-%u\"}",
                         __atomic_add_fetch(&g.kseq, 1, __ATOMIC_RELAXED));
        conn_log(&g.conn, "client tự đóng kết nối: gửi LOGOUT");
        g.want_close = 1;                    /* server đóng ngay sau LOGOUT_RES: vẫn là client_closed */
        wait = conn_send(&g.conn, msg, (uint32_t)n) == 0;
    }
    pthread_mutex_unlock(&g.mu);
    for (int i = 0; wait && i < 100; i++) {
        usleep(10 * 1000);
        pthread_mutex_lock(&g.mu);
        wait = g.token[0] != '\0' && g.state == ST_OPEN;     /* LOGOUT_RES ok thì token bị xóa */
        pthread_mutex_unlock(&g.mu);
    }
}

static void handle_ctrl(const char *body)
{
    cJSON *j = cJSON_Parse(body);
    cJSON *cmd = j ? cJSON_GetObjectItemCaseSensitive(j, "cmd") : NULL;
    if (!cJSON_IsString(cmd)) {
        fprintf(stderr, "CTRL hỏng: %.80s\n", body);
        cJSON_Delete(j);
        return;
    }

    if (strcmp(cmd->valuestring, "connect") == 0) {
        cJSON *host = cJSON_GetObjectItemCaseSensitive(j, "host");
        cJSON *port = cJSON_GetObjectItemCaseSensitive(j, "port");
        cJSON *logf = cJSON_GetObjectItemCaseSensitive(j, "log_file");
        cJSON *ping = cJSON_GetObjectItemCaseSensitive(j, "ping_ms");
        if (cJSON_IsString(logf) && logf->valuestring[0])
            framelog_open(logf->valuestring);          /* mở một lần; các lần sau bỏ qua */

        pthread_mutex_lock(&g.mu);
        /* Đang kết nối/mở thì bỏ qua (main dùng lại kết nối). Đang đóng dở thì xếp hàng. */
        if (g.state == ST_CLOSED || g.want_close) {
            snprintf(g.host, sizeof g.host, "%s",
                     cJSON_IsString(host) && host->valuestring[0] ? host->valuestring : "127.0.0.1");
            g.port = cJSON_IsNumber(port) ? port->valueint : DEFAULT_PORT;
            if (cJSON_IsNumber(ping) && ping->valueint >= 500 && ping->valueint <= 60000)
                g.req_ping_ms = ping->valueint;
            g.want_connect = 1;
            if (g.state == ST_CLOSED)
                g.state = ST_CONNECTING;
            pthread_cond_broadcast(&g.cv);
        }
        pthread_mutex_unlock(&g.mu);
    } else if (strcmp(cmd->valuestring, "set_session") == 0) {
        cJSON *tok = cJSON_GetObjectItemCaseSensitive(j, "token");
        if (cJSON_IsString(tok) && valid_token(tok->valuestring)) {
            pthread_mutex_lock(&g.mu);
            snprintf(g.token, sizeof g.token, "%s", tok->valuestring);
            pthread_mutex_unlock(&g.mu);
        } else {
            fprintf(stderr, "set_session: token không hợp lệ\n");
        }
    } else if (strcmp(cmd->valuestring, "log") == 0) {
        cJSON *text = cJSON_GetObjectItemCaseSensitive(j, "text");
        if (cJSON_IsString(text))
            conn_log(&g.conn, "%s", text->valuestring);   /* dòng hoạt động do main soạn */
    } else if (strcmp(cmd->valuestring, "close") == 0) {
        logout_before_close();
        pthread_mutex_lock(&g.mu);
        g.token[0] = '\0';                              /* đóng chủ động thì không nối lại */
        if (g.state != ST_CLOSED) {
            g.want_close = 1;
            conn_shutdown(&g.conn);
            pthread_cond_broadcast(&g.cv);
        }
        pthread_mutex_unlock(&g.mu);
    } else {
        fprintf(stderr, "CTRL lạ: %s\n", cmd->valuestring);
    }
    cJSON_Delete(j);
}

static int next_timeout(void)
{
    int t = 250;                                        /* rảnh: thỉnh thoảng nhìn lại trạng thái */
    pthread_mutex_lock(&g.mu);
    if (g.state == ST_OPEN) {
        int64_t left = g.last_tx + g.ping_ms - now_ms();
        t = left < 1 ? 1 : left > 250 ? 250 : (int)left;
    }
    pthread_mutex_unlock(&g.mu);
    return t;
}

int main(void)
{
    signal(SIGPIPE, SIG_IGN);                           /* stdout/socket đóng thì xử lý bằng mã lỗi */
    signal(SIGINT, SIG_IGN);                            /* Ctrl+C / đóng terminal: thoát khi stdin đóng, */
    signal(SIGHUP, SIG_IGN);                            /* để còn kịp gửi LOGOUT */
    srand((unsigned)(time(NULL) ^ (unsigned)getpid()));

    pthread_condattr_t ca;
    pthread_condattr_init(&ca);
    pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    pthread_cond_init(&g.cv, &ca);
    g.conn.fd = -1;

    const char *env = getenv("NETCHAT_PING_MS");
    if (env && atoi(env) >= 500 && atoi(env) <= 60000)
        g.req_ping_ms = g.ping_ms = atoi(env);

    framelog_set_sink(audit_sink);                      /* mọi dòng log cũng gửi về main */

    pthread_t rx;
    if (pthread_create(&rx, NULL, rx_thread, NULL) != 0) {
        fprintf(stderr, "không tạo được thread RX\n");
        return 1;
    }

    for (;;) {
        uint8_t kind;
        char *body;
        size_t len;
        int r = pipe_next(next_timeout(), &kind, &body, &len);
        if (r < 0)
            break;                                      /* Electron đóng stdin hoặc khung hỏng */
        if (r == 1) {
            if (kind == PK_SEND)
                send_user(body, len);
            else if (kind == PK_CTRL)
                handle_ctrl(body);
            else
                fprintf(stderr, "kind lạ: 0x%02x\n", kind);
        }
        send_ping();
    }

    logout_before_close();
    pthread_mutex_lock(&g.mu);
    g.quit = 1;
    conn_shutdown(&g.conn);
    pthread_cond_broadcast(&g.cv);
    pthread_mutex_unlock(&g.mu);
    pthread_join(rx, NULL);
    framelog_close();
    return 0;
}
