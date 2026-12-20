/* pipe.c - xem pipe.h. */
#include "pipe.h"

#include <arpa/inet.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define PIPE_MAX_FRAME (4u * 1024 * 1024)   /* chỉ để tự vệ; request lớn nhất ~64 KB */

static pthread_mutex_t g_out_mu = PTHREAD_MUTEX_INITIALIZER;

static uint8_t *g_buf;
static size_t   g_len, g_cap;      /* byte đang có trong g_buf */
static size_t   g_off;             /* đầu vùng chưa xử lý */
static int      g_restore;         /* byte sau khung trước đã bị ghi đè '\0' */
static uint8_t  g_restore_byte;
static size_t   g_restore_pos;

static int write_all(int fd, const void *p, size_t n)
{
    const char *c = p;
    while (n > 0) {
        ssize_t w = write(fd, c, n);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        c += w;
        n -= (size_t)w;
    }
    return 0;
}

int pipe_send(uint8_t kind, const char *body, size_t len)
{
    uint8_t head[5];
    uint32_t be = htonl((uint32_t)(1 + len));
    memcpy(head, &be, 4);
    head[4] = kind;

    pthread_mutex_lock(&g_out_mu);
    int rc = write_all(STDOUT_FILENO, head, sizeof head);
    if (rc == 0 && len > 0)
        rc = write_all(STDOUT_FILENO, body, len);
    pthread_mutex_unlock(&g_out_mu);
    return rc;
}

/* Trả byte đã bị ghi đè và bỏ phần đã xử lý khỏi đầu bộ đệm. */
static void compact(void)
{
    if (g_restore) {
        g_buf[g_restore_pos] = g_restore_byte;
        g_off = g_restore_pos;
        g_restore = 0;
    }
    if (g_off > 0) {
        if (g_off < g_len)
            memmove(g_buf, g_buf + g_off, g_len - g_off);
        g_len -= g_off;
        g_off = 0;
    }
}

/* 1 = lấy được khung, 0 = chưa đủ, -1 = khung hỏng. */
static int take(uint8_t *kind, char **body, size_t *len)
{
    size_t avail = g_len - g_off;
    if (avail < 4)
        return 0;
    uint32_t be;
    memcpy(&be, g_buf + g_off, 4);
    uint32_t n = ntohl(be);                   /* = 1 + độ dài body */
    if (n < 1 || n > PIPE_MAX_FRAME)
        return -1;
    if (avail < 4 + (size_t)n)
        return 0;

    *kind = g_buf[g_off + 4];
    *body = (char *)g_buf + g_off + 5;
    *len  = n - 1;
    size_t end = g_off + 4 + n;               /* < g_cap nhờ chỗ '+1' lúc nạp */
    g_restore_pos  = end;
    g_restore_byte = g_buf[end];
    g_restore      = 1;
    g_buf[end]     = '\0';
    g_off = end;
    return 1;
}

int pipe_next(int timeout_ms, uint8_t *kind, char **body, size_t *len)
{
    compact();
    for (;;) {
        int r = take(kind, body, len);
        if (r != 0)
            return r;

        struct pollfd pfd = { .fd = STDIN_FILENO, .events = POLLIN };
        int pr = poll(&pfd, 1, timeout_ms);
        if (pr < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (pr == 0)
            return 0;

        if (g_cap - g_len < 4097) {           /* cần chỗ cho 4096 byte + '\0' */
            size_t cap = g_cap ? g_cap * 2 : 8192;
            uint8_t *nb = realloc(g_buf, cap);
            if (!nb)
                return -1;
            g_buf = nb;
            g_cap = cap;
        }
        ssize_t n = read(STDIN_FILENO, g_buf + g_len, g_cap - g_len - 1);
        if (n == 0)
            return -1;                        /* Electron đã đóng stdin */
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN)
                continue;
            return -1;
        }
        g_len += (size_t)n;
    }
}
