#ifndef FSP_OPS_H
#define FSP_OPS_H
#include "fsp_types.h"

FspCode ops_handle(Session *s, Db *db, const Request *req, Reply *out);
#endif /* FSP_OPS_H */
