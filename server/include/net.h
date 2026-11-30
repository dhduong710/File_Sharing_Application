#ifndef FSP_NET_H
#define FSP_NET_H
#include "fsp_types.h"

/* net.h: absolute monotonic milliseconds, not relative */
int64_t monotonic_ms(void);
IoResult read_exact(int fd, void *buf, size_t n,
                    int64_t deadline_ms);
IoResult send_all(int fd, const void *buf, size_t n,
                  int64_t deadline_ms);
#endif /* FSP_NET_H */
