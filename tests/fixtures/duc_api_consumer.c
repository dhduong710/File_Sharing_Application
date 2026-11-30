/* Compile-only consumer of Duc's public M0 contract, Volume II sections 5.2/5.4.
 * Keep expected signatures independent of implementation/generated headers.
 * No mock definitions and no production linking: M0 checks interfaces only.
 */
#include "db.h"
#include "resource.h"
#include "path.h"
#include "ops.h"
#include "search.h"
#include "fsp_context.h"

#define EXPECT_API(name, ...) \
    _Static_assert(_Generic(&(name), __VA_ARGS__: 1, default: 0), \
                   #name " differs from the Volume II API contract")

EXPECT_API(db_init, FspCode (*)(const char *));
EXPECT_API(db_open, FspCode (*)(const char *, Db **));
EXPECT_API(db_close, void (*)(Db *));
EXPECT_API(db_sql, sqlite3 *(*)(Db *));
EXPECT_API(db_begin, FspCode (*)(Db *));
EXPECT_API(db_commit, FspCode (*)(Db *));
EXPECT_API(db_rollback, void (*)(Db *));

EXPECT_API(node_by_id, FspCode (*)(Db *, uint64_t, Node *));
EXPECT_API(node_child, FspCode (*)(Db *, uint64_t, const char *, Node *));
EXPECT_API(node_root, FspCode (*)(Db *, uint64_t, Node *));
EXPECT_API(node_is_ancestor, FspCode (*)(Db *, uint64_t, uint64_t, bool *));
EXPECT_API(resource_create_root, FspCode (*)(Db *, uint64_t));
EXPECT_API(staging_create, FspCode (*)(Db *, uint64_t, char *, int *));
EXPECT_API(staging_discard, void (*)(Db *, const char *));
EXPECT_API(resource_stat, FspCode (*)(Db *, const Session *, const ResourceRef *, Entry *));
EXPECT_API(resource_open_read, FspCode (*)(Db *, const Session *, const ResourceRef *, int *, Entry *));
EXPECT_API(resource_publish, FspCode (*)(Db *, const Session *, const UploadReservation *, const VerifiedUpload *, Entry *));
EXPECT_API(entry_to_json, cJSON *(*)(const Entry *));

EXPECT_API(resolve, FspCode (*)(Db *, const Session *, const char *, ResourceRef *));
EXPECT_API(resolve_parent, FspCode (*)(Db *, const Session *, const char *, ResourceRef *, char *));
EXPECT_API(ref_validate, FspCode (*)(Db *, uint64_t, const ResourceRef *));
EXPECT_API(cwd_validate, FspCode (*)(Db *, Session *));
EXPECT_API(guard_check, FspCode (*)(const ResourceRef *, const Guard *));
EXPECT_API(ops_handle, FspCode (*)(Session *, Db *, const Request *, Reply *));
EXPECT_API(search_handle, FspCode (*)(Session *, Db *, const Request *, Reply *));

/* Consumer example for a selected real resource. The worker owns db/session;
 * metadata and the guard are checked under one namespace lock. JSON ownership
 * passes to the caller; no socket I/O is performed while holding the lock.
 * This function is compiled, not executed by M0 (runtime is tested at M1/M2).
 */
FspCode duc_selected_entry_example(Db *db, const Session *session,
                                 const char *path, const Guard *guard,
                                 cJSON **out) {
    ResourceRef ref = {0};
    Entry entry = {0};
    *out = NULL;
    namespace_lock();
    FspCode code = resolve(db, session, path, &ref);
    if (code == FSP_OK) code = guard_check(&ref, guard);
    if (code == FSP_OK) code = resource_stat(db, session, &ref, &entry);
    namespace_unlock();
    if (code == FSP_OK) {
        *out = entry_to_json(&entry);
        if (!*out) code = FSP_IO_ERROR;
    }
    return code;
}
