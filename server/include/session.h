#ifndef FSP_SESSION_H
#define FSP_SESSION_H
#include "fsp_types.h"

/* session.h */
FspCode session_init(Session *s, int fd);
FspCode session_claim(Session *s, uint64_t uid, const char *user);
void session_release(Session *s);
#endif /* FSP_SESSION_H */
