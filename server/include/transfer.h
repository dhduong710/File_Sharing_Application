#ifndef FSP_TRANSFER_H
#define FSP_TRANSFER_H
#include "fsp_types.h"

/* transfer.h */
FspCode transfer_handle(Session *s, Db *db, const Request *req,
                        Reply *out);
FspCode transfer_data(Session *s, Db *db, const Frame *f);
IoResult transfer_stream_download(Session *s, Db *db);
void transfer_cleanup(Session *s, Db *db);
#endif /* FSP_TRANSFER_H */
