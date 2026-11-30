#ifndef TEST_PATH_H
#define TEST_PATH_H
#include "fsp_types.h"
FspCode resolve(Db *,const Session *,const char *,ResourceRef *);
FspCode ref_validate(Db *,uint64_t,const ResourceRef *);
FspCode guard_check(const ResourceRef *,const Guard *);
#endif
