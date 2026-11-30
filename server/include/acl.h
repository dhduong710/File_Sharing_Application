#ifndef FSP_ACL_H
#define FSP_ACL_H
#include "fsp_types.h"

/* acl.h */
FspCode acl_effective(Db *db, uint64_t uid, const ResourceRef *r,
                     Access *out);
FspCode acl_check(Db *db, uint64_t uid, const ResourceRef *r,
                 Need need);
FspCode acl_get(Db *db, uint64_t uid, const ResourceRef *r,
               cJSON **out);
FspCode acl_set(Db *db, uint64_t uid, const ResourceRef *r,
                const char *user, Access level);
FspCode acl_handle(Session *s, Db *db, const Request *req, Reply *out);
#endif /* FSP_ACL_H */
