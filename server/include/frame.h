#ifndef FSP_FRAME_H
#define FSP_FRAME_H
#include "fsp_types.h"

/* frame.h */
IoResult frame_read(int fd, Frame *out, FspCode *why,
                    int64_t first_byte_deadline_ms);
IoResult frame_write(int fd, const Frame *f);
void frame_free(Frame *f);
#endif /* FSP_FRAME_H */
