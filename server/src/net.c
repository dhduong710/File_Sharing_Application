#include "io_internal.h"
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>

int64_t monotonic_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return -1;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

IoResult io_exact(int fd, void *buf, size_t n, int64_t deadline_ms,
                  int64_t progress_ms, bool writing) {
    size_t done = 0;
    int64_t now = monotonic_ms();
    if (now < 0) return IO_FAIL;
    int64_t progress_deadline = now + progress_ms;
    while (done < n) {
        now = monotonic_ms();
        if (now < 0) return IO_FAIL;
        int64_t until = deadline_ms;
        if (progress_ms && progress_deadline < until) until = progress_deadline;
        if (now >= until) return IO_TIMEOUT;
        int64_t remaining = until - now;
        struct pollfd pfd = {.fd = fd, .events = writing ? POLLOUT : POLLIN};
        int rc = poll(&pfd, 1, remaining > INT_MAX ? INT_MAX : (int)remaining);
        if (rc < 0) {
            if (errno == EINTR) continue;
            return IO_FAIL;
        }
        if (rc == 0) continue;
        if (pfd.revents & POLLNVAL) return IO_FAIL;
        ssize_t count = writing
            ? send(fd, (const unsigned char *)buf + done, n - done,
                   MSG_NOSIGNAL | MSG_DONTWAIT)
            : recv(fd, (unsigned char *)buf + done, n - done, MSG_DONTWAIT);
        if (count < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue;
            return IO_FAIL;
        }
        if (count == 0) return writing ? IO_FAIL : IO_EOF;
        done += (size_t)count;
        now = monotonic_ms();
        if (now < 0) return IO_FAIL;
        progress_deadline = now + progress_ms;
    }
    return IO_OK;
}

IoResult read_exact(int fd, void *buf, size_t n, int64_t deadline_ms) {
    return io_exact(fd, buf, n, deadline_ms, 0, false);
}

IoResult send_all(int fd, const void *buf, size_t n, int64_t deadline_ms) {
    return io_exact(fd, (void *)buf, n, deadline_ms, 0, true);
}
