#ifndef FSP_INTERNAL_H
#define FSP_INTERNAL_H
#include "fsp_types.h"
#include <time.h>
FspCode sql_code(int rc);
FspCode sql_prepare(Db *db, const char *sql, sqlite3_stmt **stmt);
void utc_now(char out[21]);
bool valid_utf8(const unsigned char *s, size_t n);
bool strict_json(const unsigned char *s, size_t n);
bool schema_matches(const cJSON *value, const cJSON *schema);
FspCode dispatch_init(void);
void dispatch_destroy(void);
FspCode ref_from_node(const Node *node, const char *path, uint64_t anchor, ResourceRef *out);
FspCode resolve_raw(Db *db, const Session *s, const char *path, ResourceRef *out);
FspCode path_append(const char *parent, const char *name, char out[4097]);
bool valid_name(const char *name);
int storage_dir(Db *db, bool staging);
FspCode storage_promote(Db *db, const char *stage, uint64_t size, char blob[33]);
void storage_unlink(Db *db, const char *blob);
FspCode resource_insert(Db *db, uint64_t owner, uint64_t parent, const char *name,
                        ResourceType type, uint64_t size, const char *hash,
                        const char *blob, uint64_t *id);
Guard request_guard(const Request *req);
FspCode list_directory(Db *db, Session *s, const Request *req, const ResourceRef *dir, cJSON *data);
FspCode mutation_handle(Session *s, Db *db, const Request *req, Reply *out);
FspCode resource_destination_limits(Db *db, const ResourceRef *parent, const char *name,
                                    unsigned extra_depth, size_t extra_bytes);
void transfer_record_failure(Session *s, Db *db, FspCode code);
#endif
