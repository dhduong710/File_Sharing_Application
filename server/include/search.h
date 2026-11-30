#ifndef FSP_SEARCH_H
#define FSP_SEARCH_H
#include "fsp_types.h"

FspCode search_handle(Session *s, Db *db, const Request *req, Reply *out);
#endif /* FSP_SEARCH_H */
