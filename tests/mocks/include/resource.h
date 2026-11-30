#ifndef TEST_RESOURCE_H
#define TEST_RESOURCE_H
#include "fsp_types.h"
FspCode node_by_id(Db *,uint64_t,Node *);
FspCode node_root(Db *,uint64_t,Node *);
FspCode resource_create_root(Db *,uint64_t);
#endif
