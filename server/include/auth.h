#ifndef FSP_AUTH_H
#define FSP_AUTH_H
#include "fsp_types.h"

/* auth.h */
FspCode auth_register(Db *db, const char *user, const char *pw,
                     uint64_t *uid);
FspCode auth_login(Db *db, Session *s, const char *user,
                  const char *pw);
FspCode auth_handle(Session *s, Db *db, const Request *req, Reply *out);
#endif /* FSP_AUTH_H */
