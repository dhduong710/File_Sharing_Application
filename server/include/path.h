#ifndef FSP_PATH_H
#define FSP_PATH_H
#include "fsp_types.h"

/* path.h */
FspCode resolve(Db *db, const Session *s, const char *path,
                 ResourceRef *out);
FspCode resolve_parent(Db *db, const Session *s, const char *path,
                       ResourceRef *parent, char name[256]);
FspCode ref_validate(Db *db, uint64_t uid, const ResourceRef *r);
FspCode cwd_validate(Db *db, Session *s);
FspCode guard_check(const ResourceRef *r, const Guard *guard);
#endif /* FSP_PATH_H */
