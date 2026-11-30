#ifndef TEST_SERVICES_H
#define TEST_SERVICES_H
#include "fsp_types.h"
Db *test_db_open(void);
void test_db_close(Db *db);
void test_sql(Db *db,const char *sql);
ResourceRef test_ref(Db *db,uint64_t id,uint64_t anchor,const char *path);
#endif
