#ifndef FSP_IO_INTERNAL_H
#define FSP_IO_INTERNAL_H
#include "net.h"
/* Private transport helper; progress_ms=0 means absolute deadline only. */
IoResult io_exact(int fd, void *buf, size_t n, int64_t deadline_ms,
                  int64_t progress_ms, bool writing);
#endif
