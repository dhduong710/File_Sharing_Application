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
#endif
