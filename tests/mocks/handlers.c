/* TEST ONLY. Unsupported business operations must never report success. */
#include "auth.h"
#include "acl.h"
#include "audit.h"
#include "ops.h"
#include "search.h"
#include "transfer.h"

#define REJECT_HANDLER(name) \
FspCode name(Session *s, Db *db, const Request *req, Reply *out) { \
    (void)s; (void)db; (void)req; \
    out->code = FSP_UNKNOWN_OP; out->data = NULL; \
    return FSP_UNKNOWN_OP; \
}
REJECT_HANDLER(auth_handle)
REJECT_HANDLER(acl_handle)
REJECT_HANDLER(audit_handle)
REJECT_HANDLER(ops_handle)
REJECT_HANDLER(search_handle)
REJECT_HANDLER(transfer_handle)
