/*
 * server.c - điểm vào của server. Nối net với msg, rồi đăng ký handler của
 * auth (tài khoản, phiên), chat (bạn bè, chat 1-1, tin offline) và group.
 *
 * Dùng: netchat-server [port]     (mặc định 9000)
 * DB:   biến môi trường NETCHAT_DB = conninfo libpq (mặc định chat@127.0.0.1:5432); mất kết nối thì tự nối lại
 * Log:  biến môi trường NETCHAT_LOG = file log (mặc định server/server.log), xem protocol-v2.md mục 9
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "auth.h"
#include "chat.h"
#include "framelog.h"
#include "group.h"
#include "msg.h"
#include "net.h"
#include "store.h"

static net_server_t *g_server;

static void on_signal(int sig)
{
    (void)sig;
    if (g_server)
        net_server_stop(g_server);
}

/* server/server.log, tính từ vị trí file chạy (server/build/...) nên không phụ thuộc thư mục đang đứng. */
static const char *default_log_path(void)
{
    static char path[4096];
    ssize_t n = readlink("/proc/self/exe", path, sizeof path - sizeof "/server.log");
    if (n <= 0)
        return "server.log";
    path[n] = '\0';
    for (int up = 0; up < 2; up++) {        /* bỏ tên file, rồi bỏ build/ */
        char *slash = strrchr(path, '/');
        if (!slash)
            return "server.log";
        *slash = '\0';
    }
    strcat(path, "/server.log");
    return path;
}

int main(int argc, char **argv)
{
    uint16_t port = 0;                   /* 0 = mặc định 9000 */
    if (argc > 1) {
        long p = strtol(argv[1], NULL, 10);
        if (p <= 0 || p > 65535) {
            fprintf(stderr, "Dùng: %s [port]\n", argv[0]);
            return 2;
        }
        port = (uint16_t)p;
    }

    const char *dsn = getenv("NETCHAT_DB");
    if (!dsn || !*dsn)
        dsn = "host=127.0.0.1 port=5432 dbname=chat user=chat password=chat connect_timeout=2";
    /* Log khung (và log hoạt động) ra file để đối chiếu với log của client. */
    const char *logfile = getenv("NETCHAT_LOG");
    framelog_open(logfile && *logfile ? logfile : default_log_path());

    if (!store_init(dsn))
        return 1;

    net_callbacks_t cb = {
        .on_payload = msg_dispatch,      /* mọi payload đi qua msg */
        .on_close   = auth_net_on_close,
        .is_authed  = auth_net_is_authed,
    };
    auth_init();
    chat_init();
    group_init();

    g_server = net_server_create(port, &cb);
    if (!g_server) {
        store_shutdown();
        return 1;
    }

    struct sigaction sa = { .sa_handler = on_signal };   /* không SA_RESTART */
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    int rc = net_server_run(g_server);
    net_log(NULL, "đang tắt server");
    net_server_destroy(g_server);
    framelog_close();
    store_shutdown();
    return rc == 0 ? 0 : 1;
}
