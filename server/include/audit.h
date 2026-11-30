#ifndef FSP_AUDIT_H
#define FSP_AUDIT_H
#include "fsp_types.h"

/* audit.h */
FspCode audit_write(Db *db, const AuditEvent *event);
FspCode audit_list(Db *db, uint64_t uid, uint64_t cursor,
                   uint32_t limit, cJSON **out);
FspCode audit_handle(Session *s, Db *db, const Request *req, Reply *out);
#endif /* FSP_AUDIT_H */
