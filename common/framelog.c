/* framelog.c - xem framelog.h. */
#include "framelog.h"

#include <stdio.h>
#include <string.h>
#include <time.h>

static FILE *g_file;
static void (*g_sink)(const char *line);

void framelog_open(const char *path)
{
    if (g_file || !path || !*path)
        return;
    g_file = fopen(path, "a");
    if (!g_file)
        perror(path);
    else
        setvbuf(g_file, NULL, _IOLBF, 0);      /* mỗi dòng ra file ngay, kể cả khi sập */
}

void framelog_close(void)
{
    if (g_file)
        fclose(g_file);
    g_file = NULL;
}

void framelog_stamp(char *buf, size_t cap)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    struct tm tm;
    localtime_r(&ts.tv_sec, &tm);
    size_t n = strftime(buf, cap, "%Y-%m-%d %H:%M:%S", &tm);
    snprintf(buf + n, cap - n, ".%03ld", ts.tv_nsec / 1000000);
}

void framelog_set_sink(void (*fn)(const char *line))
{
    g_sink = fn;
}

void framelog_text(const char *text)
{
    if (!g_file && !g_sink)
        return;
    char t[32];
    framelog_stamp(t, sizeof t);
    if (g_file)
        fprintf(g_file, "%s %s\n", t, text);
    if (g_sink) {                          /* cùng một dòng như trong file, không có '\n' */
        char line[512];
        snprintf(line, sizeof line, "%s %s", t, text);
        g_sink(line);
    }
}

void framelog_frame(uint64_t conn, const char *what, uint32_t seq, uint32_t ack,
                    const char *payload, uint32_t len)
{
    if (!g_file && !g_sink)
        return;

    /* Lấy "type" nếu payload mở đầu bằng {"type":"...": cả hai bên đều dựng JSON như vậy. */
    static const char PREFIX[] = "{\"type\":\"";
    char type[40] = "-";
    if (len > sizeof PREFIX - 1 && memcmp(payload, PREFIX, sizeof PREFIX - 1) == 0) {
        size_t n = 0;
        for (const char *p = payload + sizeof PREFIX - 1;
             p < payload + len && *p != '"' && n < sizeof type - 1; p++)
            type[n++] = *p;
        type[n] = '\0';
    }

    char text[128];
    snprintf(text, sizeof text, "conn=%llu %s seq=%u ack=%u len=%u type=%s%s",
             (unsigned long long)conn, what, seq, ack, len, type,
             strcmp(what, "DROP") == 0 ? " !!" : "");
    framelog_text(text);
}
