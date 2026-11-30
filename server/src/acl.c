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

#include "db.h"
#include "fsp_context.h"
static const char *access_name(Access a) {
    return a==ACCESS_OWNER?"owner":a==ACCESS_READ_WRITE?"read_write":a==ACCESS_READ?"read":"none";
}
FspCode acl_get(Db *db,uint64_t uid,const ResourceRef *r,cJSON **out) {
    *out=NULL;
    if (r->kind!=REF_REAL) return FSP_INVALID_REQUEST;
    Access access; FspCode code=acl_effective(db,uid,r,&access);
    if (code!=FSP_OK) return code;
    if (access<ACCESS_READ) return FSP_ACCESS_DENIED;
    cJSON *data=cJSON_CreateObject(),*grants=data?cJSON_AddArrayToObject(data,"grants"):NULL;
    if (!grants || !cJSON_AddStringToObject(data,"access",access_name(access))) { cJSON_Delete(data); return FSP_IO_ERROR; }
    sqlite3_stmt *q=NULL;
    if (access==ACCESS_OWNER) {
        code=sql_prepare(db,"SELECT u.username,a.access FROM acl a JOIN users u ON u.id=a.grantee_id WHERE a.resource_id=? ORDER BY u.username",&q);
        if (code==FSP_OK) sqlite3_bind_int64(q,1,(sqlite3_int64)r->id);
        int rc=SQLITE_DONE; size_t bytes=128;
        while (code==FSP_OK && (rc=sqlite3_step(q))==SQLITE_ROW) {
            const char *user=(const char *)sqlite3_column_text(q,0),*level=(const char *)sqlite3_column_text(q,1);
            bytes+=strlen(user)+strlen(level)+32;
            if (bytes>FSP_CONTROL_MAX-256) { code=FSP_LIMIT_EXCEEDED; break; }
            cJSON *g=cJSON_CreateObject();
            if (!g || !cJSON_AddStringToObject(g,"user",user) || !cJSON_AddStringToObject(g,"access",level) || !cJSON_AddItemToArray(grants,g)) { cJSON_Delete(g); code=FSP_IO_ERROR; break; }
        }
        if (code==FSP_OK) code=sql_code(rc);
    }
    sqlite3_finalize(q);
    if (code!=FSP_OK) cJSON_Delete(data); else *out=data;
    return code;
}
FspCode acl_set(Db *db,uint64_t uid,const ResourceRef *r,const char *user,Access level) {
    if (r->kind!=REF_REAL) return FSP_INVALID_REQUEST;
    FspCode code=acl_check(db,uid,r,NEED_OWNER); if (code!=FSP_OK) return code;
    Node node; code=node_by_id(db,r->id,&node); if (code!=FSP_OK) return code;
    if (!node.parent_id) return FSP_INVALID_PATH;
    if (level==ACCESS_OWNER || level>ACCESS_INHERIT) return FSP_INVALID_REQUEST;
    sqlite3_stmt *q=NULL; code=sql_prepare(db,"SELECT id FROM users WHERE username=?",&q);
    if (code!=FSP_OK) return code;
    sqlite3_bind_text(q,1,user,-1,SQLITE_TRANSIENT); int rc=sqlite3_step(q);
    uint64_t target=rc==SQLITE_ROW?(uint64_t)sqlite3_column_int64(q,0):0;
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
    if (target==uid) return FSP_INVALID_REQUEST;
    if (node.version==FSP_JSON_MAX) return FSP_LIMIT_EXCEEDED;
    code=db_begin(db);
    if (code==FSP_OK) code=sql_prepare(db,level==ACCESS_INHERIT?"DELETE FROM acl WHERE resource_id=? AND grantee_id=?":"INSERT INTO acl(resource_id,grantee_id,access) VALUES(?,?,?) ON CONFLICT(resource_id,grantee_id) DO UPDATE SET access=excluded.access",&q);
    if (code==FSP_OK) {
        sqlite3_bind_int64(q,1,(sqlite3_int64)r->id); sqlite3_bind_int64(q,2,(sqlite3_int64)target);
        if (level!=ACCESS_INHERIT) sqlite3_bind_text(q,3,access_name(level),-1,SQLITE_STATIC);
        code=sql_code(sqlite3_step(q));
    }
    sqlite3_finalize(q); q=NULL;
    if (code==FSP_OK) code=sql_prepare(db,"UPDATE resources SET version=version+1,updated_at=? WHERE id=?",&q);
    if (code==FSP_OK) { char now[21]; utc_now(now); sqlite3_bind_text(q,1,now,-1,SQLITE_TRANSIENT); sqlite3_bind_int64(q,2,(sqlite3_int64)r->id); code=sql_code(sqlite3_step(q)); }
    sqlite3_finalize(q);
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) db_rollback(db);
    return code;
}
FspCode acl_handle(Session *s,Db *db,const Request *req,Reply *out) {
    namespace_lock(); ResourceRef ref; Guard g=request_guard(req);
    FspCode code=resolve(db,s,cJSON_GetObjectItemCaseSensitive(req->args,"path")->valuestring,&ref);
    if (code==FSP_OK) code=guard_check(&ref,&g);
    if (code==FSP_OK && !strcmp(req->op,"ACL_GET")) code=acl_get(db,s->uid,&ref,&out->data);
    else if (code==FSP_OK) {
        const char *a=cJSON_GetObjectItemCaseSensitive(req->args,"access")->valuestring;
        Access level=!strcmp(a,"inherit")?ACCESS_INHERIT:!strcmp(a,"read_write")?ACCESS_READ_WRITE:!strcmp(a,"read")?ACCESS_READ:ACCESS_NONE;
        code=acl_set(db,s->uid,&ref,cJSON_GetObjectItemCaseSensitive(req->args,"user")->valuestring,level);
        if (code==FSP_OK && !(out->data=cJSON_CreateObject())) code=FSP_IO_ERROR;
    }
    namespace_unlock(); return code;
}
