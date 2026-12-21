/* conn.c - xem conn.h. */
#include "conn.h"

#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "cipher.h"
#include "framelog.h"

#define SEND_TIMEOUT_S 10      /* server không đọc nữa thì send không treo mãi */

/* ---- socket ---- */

static void set_err(char *err, size_t cap, const char *what, int e)
{
    if (err && cap)
        snprintf(err, cap, "%s: %s", what, strerror(e));
}

int conn_connect(const char *host, int port, int timeout_ms, char *err, size_t errcap)
{
    char service[16];
    snprintf(service, sizeof service, "%d", port);

    struct addrinfo hints = { .ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM };
    struct addrinfo *res = NULL;
    int gai = getaddrinfo(host, service, &hints, &res);
    if (gai != 0) {
        if (err && errcap)
            snprintf(err, errcap, "getaddrinfo: %s", gai_strerror(gai));
        return -1;
    }

    int fd = -1, last_errno = ECONNREFUSED;
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        fd = socket(ai->ai_family, ai->ai_socktype | SOCK_CLOEXEC, ai->ai_protocol);
        if (fd < 0) {
            last_errno = errno;
            continue;
        }
        int fl = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, fl | O_NONBLOCK);       /* connect có hạn chót */

        int rc = connect(fd, ai->ai_addr, ai->ai_addrlen);
        if (rc < 0 && errno == EINPROGRESS) {
            struct pollfd p = { .fd = fd, .events = POLLOUT };
            int pr;
            do {
                pr = poll(&p, 1, timeout_ms);
            } while (pr < 0 && errno == EINTR);
            if (pr == 0) {
                errno = ETIMEDOUT;
                rc = -1;
            } else if (pr < 0) {
                rc = -1;
            } else {
                int soerr = 0;
                socklen_t sl = sizeof soerr;
                getsockopt(fd, SOL_SOCKET, SO_ERROR, &soerr, &sl);
                if (soerr) {
                    errno = soerr;
                    rc = -1;
                } else {
                    rc = 0;
                }
            }
        }
        if (rc == 0)
            break;
        last_errno = errno;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);

    if (fd < 0) {
        set_err(err, errcap, "connect", last_errno);
        return -1;
    }

    int fl = fcntl(fd, F_GETFL, 0);
    fcntl(fd, F_SETFL, fl & ~O_NONBLOCK);          /* các thread dùng recv/send chặn */
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof one);
    struct timeval tv = { .tv_sec = SEND_TIMEOUT_S };
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    return fd;
}

void conn_attach(conn_t *c, int fd)
{
    memset(c, 0, sizeof *c);
    c->fd = fd;
    frame_decoder_init(&c->dec);
}

void conn_shutdown(conn_t *c)
{
    if (c->fd >= 0)
        shutdown(c->fd, SHUT_RDWR);
}

void conn_set_cipher(conn_t *c, int on)
{
    c->cipher = on;
}

/* ---- log ---- */

void conn_log(const conn_t *c, const char *fmt, ...)
{
    char body[400];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(body, sizeof body, fmt, ap);
    va_end(ap);

    char line[480];
    if (c && c->id)
        snprintf(line, sizeof line, "conn=%llu %s", (unsigned long long)c->id, body);
    else
        snprintf(line, sizeof line, "conn=- %s", body);
    framelog_text(line);
}

static void log_frame(conn_t *c, int kind, uint32_t seq, uint32_t ack,
                      const char *payload, uint32_t len)
{
    if (c->id) {
        framelog_frame(c->id, kind ? "RX" : "TX", seq, ack, payload, len);
        return;
    }
    if (c->ndefer >= CONN_DEFER_MAX)
        return;
    conn_deferred_t *d = &c->defer[c->ndefer++];
    d->kind = kind;
    d->seq = seq;
    d->ack = ack;
    d->len = len;
    memset(d->head, 0, sizeof d->head);
    memcpy(d->head, payload, len < sizeof d->head - 1 ? len : sizeof d->head - 1);
}

void conn_set_id(conn_t *c, uint64_t id)
{
    c->id = id;
    for (int i = 0; i < c->ndefer; i++) {
        conn_deferred_t *d = &c->defer[i];
        framelog_frame(id, d->kind ? "RX" : "TX", d->seq, d->ack, d->head, d->len);
    }
    c->ndefer = 0;
}

void conn_log_drop(const conn_t *c, const char *payload, uint32_t len)
{
    framelog_frame(c ? c->id : 0, "DROP", 0, 0, payload, len);
}

/* ---- gửi ---- */

static int send_all(int fd, const uint8_t *p, size_t n)
{
    while (n > 0) {
        ssize_t w = send(fd, p, n, MSG_NOSIGNAL);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        p += w;
        n -= (size_t)w;
    }
    return 0;
}

int conn_send(conn_t *c, const char *payload, uint32_t len)
{
    if (len == 0 || len > FRAME_MAX_PAYLOAD)
        return -2;
    if (c->fd < 0)
        return -1;

    uint8_t *buf = malloc(FRAME_HEADER_LEN + (size_t)len);
    if (!buf)
        return -1;
    uint32_t seq = ++c->tx_seq;
    uint32_t ack = __atomic_load_n(&c->rx_last, __ATOMIC_RELAXED);
    if (frame_encode(buf, FRAME_HEADER_LEN + (size_t)len, payload, len, seq, ack) < 0) {
        free(buf);
        return -2;
    }
    log_frame(c, 0, seq, ack, payload, len);       /* ghi bản RÕ, trước khi mã hóa */
    if (c->cipher)
        cipher_encode(buf + FRAME_HEADER_LEN, len);

    int rc = send_all(c->fd, buf, FRAME_HEADER_LEN + (size_t)len);
    free(buf);
    return rc;
}

/* ---- nhận ---- */

int conn_recv(conn_t *c, int timeout_ms)
{
    if (c->fd < 0)
        return -1;
    if (timeout_ms >= 0) {
        struct pollfd p = { .fd = c->fd, .events = POLLIN };
        int pr;
        do {
            pr = poll(&p, 1, timeout_ms);
        } while (pr < 0 && errno == EINTR);
        if (pr == 0)
            return -2;
        if (pr < 0)
            return -1;
    }
    uint8_t chunk[16384];
    ssize_t n;
    do {
        n = recv(c->fd, chunk, sizeof chunk, 0);
    } while (n < 0 && errno == EINTR);
    if (n == 0)
        return 0;
    if (n < 0)
        return -1;
    if (frame_decoder_feed(&c->dec, chunk, (size_t)n) < 0)
        return -1;
    return (int)n;
}

int conn_next(conn_t *c, char **payload, uint32_t *len)
{
    for (;;) {
        uint32_t seq, ack;
        frame_status_t st = frame_decoder_next(&c->dec, payload, len, &seq, &ack);
        if (st == FRAME_NEED_MORE)
            return 0;
        if (st == FRAME_ERROR)
            return -1;

        if (c->cipher)
            cipher_decode((uint8_t *)*payload, *len);
        log_frame(c, 1, seq, ack, *payload, *len);

        /* Cùng quy tắc với server/src/net.c: DUP bỏ khung, GAP vẫn xử lý. */
        uint32_t last = __atomic_load_n(&c->rx_last, __ATOMIC_RELAXED);
        int32_t gap = (int32_t)(seq - (last + 1));
        if (gap < 0) {
            conn_log(c, "DUP seq=%u (đã nhận tới %u), bỏ khung !!", seq, last);
            continue;
        }
        if (gap > 0)
            conn_log(c, "GAP expected=%u got=%u missing=%d !!", last + 1, seq, gap);
        __atomic_store_n(&c->rx_last, seq, __ATOMIC_RELAXED);
        return 1;
    }
}

void conn_close(conn_t *c)
{
    if (c->fd >= 0) {
        close(c->fd);
        c->fd = -1;
        if (c->id)
            conn_log(c, "CLOSE tx_seq=%u rx_seq=%u unsent_bytes=0",
                     c->tx_seq, __atomic_load_n(&c->rx_last, __ATOMIC_RELAXED));
    }
    frame_decoder_free(&c->dec);
}
