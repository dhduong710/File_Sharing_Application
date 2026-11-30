#ifndef FSP_DISPATCH_H
#define FSP_DISPATCH_H
#include "fsp_types.h"

typedef FspCode (*CommandHandler)(Session *, Db *, const Request *, Reply *);
/* dispatch.h */
FspCode request_parse(const Frame *f, cJSON **root, Request *out);
FspCode dispatch(Session *s, Db *db, const Request *req,
                 Reply *out);
IoResult reply_send(int fd, uint32_t rid, const Reply *reply);
void reply_free(Reply *reply);
#endif /* FSP_DISPATCH_H */
