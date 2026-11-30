#ifndef FSP_RESOURCE_H
#define FSP_RESOURCE_H
#include "fsp_types.h"

/* resource.h: raw internal lookup, never exposed on wire */
FspCode node_by_id(Db *db, uint64_t id, Node *out);
FspCode node_child(Db *db, uint64_t parent_id, const char *name,
                   Node *out);
FspCode node_root(Db *db, uint64_t uid, Node *out);
FspCode node_is_ancestor(Db *db, uint64_t ancestor, uint64_t id,
                         bool *out);
FspCode resource_create_root(Db *db, uint64_t uid);
/* resource.h: authorized metadata / storage */
FspCode staging_create(Db *db, uint64_t expected_size,
                       char name[64], int *fd);
void staging_discard(Db *db, const char *name);
FspCode resource_stat(Db *db, const Session *s,
                      const ResourceRef *r, Entry *out);
FspCode resource_open_read(Db *db, const Session *s,
                           const ResourceRef *r, int *fd, Entry *out);
FspCode resource_publish(Db *db, const Session *s,
                          const UploadReservation *res,
                          const VerifiedUpload *verified, Entry *out);
cJSON *entry_to_json(const Entry *entry);
#endif /* FSP_RESOURCE_H */
