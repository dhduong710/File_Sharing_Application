#ifndef TEST_DB_H
#define TEST_DB_H
#include "fsp_types.h"
sqlite3 *db_sql(Db *db);
FspCode db_begin(Db *db);
FspCode db_commit(Db *db);
void db_rollback(Db *db);
#endif
