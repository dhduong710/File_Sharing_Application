#include "frame.h"
#include "io_internal.h"
#include <stdlib.h>
#include <string.h>

static bool valid_length(uint8_t kind, uint32_t len) {
    return (kind == FSP_CONTROL && len >= 1 && len <= FSP_CONTROL_MAX) ||
           (kind == FSP_DATA && len > FSP_DATA_HEADER && len <= FSP_DATA_MAX);
}

void frame_free(Frame *f) {
    if (!f) return;
    free(f->payload);
    memset(f, 0, sizeof *f);
}

IoResult frame_read(int fd, Frame *out, FspCode *why,
                    int64_t first_byte_deadline_ms) {
    unsigned char h[FSP_HEADER];
    memset(out, 0, sizeof *out);
    *why = FSP_OK;
    IoResult result = read_exact(fd, h, 1, first_byte_deadline_ms);
    if (result != IO_OK) return result;
    int64_t now = monotonic_ms();
    if (now < 0) return IO_FAIL;
    int64_t deadline = now + FSP_FRAME_MS;
    result = io_exact(fd, h + 1, sizeof h - 1, deadline, FSP_PROGRESS_MS, false);
    if (result != IO_OK) return result;
    uint32_t len = (uint32_t)h[8] << 24 | (uint32_t)h[9] << 16 |
                   (uint32_t)h[10] << 8 | h[11];
    if (memcmp(h, FSP_MAGIC, 4) || h[4] != FSP_VERSION || h[6] || h[7] ||
        !valid_length(h[5], len)) {
        *why = FSP_BAD_FRAME;
        return IO_FAIL;
    }
    unsigned char *payload = malloc(len);
    if (!payload) { *why = FSP_IO_ERROR; return IO_FAIL; }
    result = io_exact(fd, payload, len, deadline, FSP_PROGRESS_MS, false);
    if (result != IO_OK) { free(payload); return result; }
    out->kind = h[5]; out->len = len; out->payload = payload;
    return IO_OK;
}

IoResult frame_write(int fd, const Frame *f) {
    if (!f || !f->payload || !valid_length(f->kind, f->len)) return IO_FAIL;
    unsigned char h[FSP_HEADER] = {'F','S','H','1', FSP_VERSION, f->kind, 0, 0,
        (unsigned char)(f->len >> 24), (unsigned char)(f->len >> 16),
        (unsigned char)(f->len >> 8), (unsigned char)f->len};
    int64_t now = monotonic_ms();
    if (now < 0) return IO_FAIL;
    int64_t deadline = now + FSP_FRAME_MS;
    IoResult result = io_exact(fd, h, sizeof h, deadline, FSP_PROGRESS_MS, true);
    if (result != IO_OK) return result;
    return io_exact(fd, f->payload, f->len, deadline, FSP_PROGRESS_MS, true);
}
