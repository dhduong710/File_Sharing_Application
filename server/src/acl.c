#include "acl.h"
#include "path.h"
#include "resource.h"
#include "internal.h"
#include <string.h>

static FspCode explicit_access(Db *db,uint64_t uid,uint64_t id,Access *access,bool *found) {
    *found=false; *access=ACCESS_NONE;
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"SELECT access FROM acl WHERE resource_id=? AND grantee_id=?",&q);
    if (code!=FSP_OK) return code;
    sqlite3_bind_int64(q,1,(sqlite3_int64)id); sqlite3_bind_int64(q,2,(sqlite3_int64)uid);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        *found=true; const char *a=(const char *)sqlite3_column_text(q,0);
        *access=!strcmp(a,"read_write")?ACCESS_READ_WRITE:!strcmp(a,"read")?ACCESS_READ:ACCESS_NONE;
    }
    code=sql_code(rc); sqlite3_finalize(q); return code;
}
static FspCode nearest(Db *db,uint64_t uid,uint64_t id,Access *access) {
    *access=ACCESS_NONE;
    for (unsigned depth=0;depth<=FSP_DEPTH_MAX;++depth) {
        bool found; FspCode code=explicit_access(db,uid,id,access,&found);
        if (code!=FSP_OK || found) return code;
        Node node; code=node_by_id(db,id,&node); if (code!=FSP_OK) return code;
        if (!node.parent_id) return FSP_OK;
        id=node.parent_id;
    }
    return FSP_IO_ERROR;
}
FspCode acl_effective(Db *db,uint64_t uid,const ResourceRef *r,Access *out) {
    *out=ACCESS_NONE; FspCode code=ref_validate(db,uid,r); if (code!=FSP_OK) return code;
    if (r->kind==REF_SHARED) { *out=ACCESS_READ; return FSP_OK; }
    if (r->kind==REF_OWNER_GROUP) {
        sqlite3_stmt *q=NULL;
        code=sql_prepare(db,"SELECT 1 FROM acl a JOIN resources r ON r.id=a.resource_id WHERE a.grantee_id=? AND r.owner_id=? AND a.access IN ('read','read_write') AND r.parent_id IS NOT NULL LIMIT 1",&q);
        if (code!=FSP_OK) return code;
        sqlite3_bind_int64(q,1,(sqlite3_int64)uid); sqlite3_bind_int64(q,2,(sqlite3_int64)r->owner_id);
        int rc=sqlite3_step(q); sqlite3_finalize(q);
        if (rc==SQLITE_ROW) { *out=ACCESS_READ; return FSP_OK; }
        return rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
    }
    if (r->owner_id==uid) { *out=ACCESS_OWNER; return FSP_OK; }
    if (!r->anchor_id) return FSP_ACCESS_DENIED;
    Access anchor; bool found;
    code=explicit_access(db,uid,r->anchor_id,&anchor,&found); if (code!=FSP_OK) return code;
    if (!found || anchor<ACCESS_READ) return FSP_NOT_FOUND;
    Access target; code=nearest(db,uid,r->id,&target); if (code!=FSP_OK) return code;
    uint64_t current=r->id;
    for (unsigned depth=0;depth<=FSP_DEPTH_MAX;++depth) {
        Node node; code=node_by_id(db,current,&node); if (code!=FSP_OK) return code;
        if (node.type==RESOURCE_DIR) {
            Access access; code=nearest(db,uid,current,&access); if (code!=FSP_OK) return code;
            if (access<ACCESS_READ) return FSP_OK;
        }
        if (current==r->anchor_id) { *out=target; return FSP_OK; }
        if (!node.parent_id) return FSP_NOT_FOUND;
        current=node.parent_id;
    }
    return FSP_IO_ERROR;
}
FspCode acl_check(Db *db,uint64_t uid,const ResourceRef *r,Need need) {
    Access access; FspCode code=acl_effective(db,uid,r,&access); if (code!=FSP_OK) return code;
    Access required=need==NEED_OWNER?ACCESS_OWNER:need==NEED_WRITE?ACCESS_READ_WRITE:ACCESS_READ;
    return access>=required?FSP_OK:FSP_ACCESS_DENIED;
}
