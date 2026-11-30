#ifndef FSP_DB_H
#define FSP_DB_H
#include "fsp_types.h"

/* db.h */
FspCode db_init(const char *data_dir);
FspCode db_open(const char *data_dir, Db **out);
void db_close(Db *db);
sqlite3 *db_sql(Db *db); /* borrowed; worker only */
FspCode db_begin(Db *db); /* BEGIN IMMEDIATE */
FspCode db_commit(Db *db);
void db_rollback(Db *db);
#endif /* FSP_DB_H */
