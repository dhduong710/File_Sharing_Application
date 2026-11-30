#include "acl.h"
#include "db.h"
#include "resource.h"
#include "path.h"
#include "fsp_context.h"
#include <string.h>

static FspCode sql_code(int rc) {
    switch(rc & 255) { case SQLITE_BUSY: case SQLITE_LOCKED: return FSP_SERVER_BUSY; case SQLITE_FULL: return FSP_NO_SPACE; default: return FSP_IO_ERROR; }
}
static const char *access_name(Access a) {
    switch(a) { case ACCESS_OWNER: return "owner"; case ACCESS_READ_WRITE: return "read_write"; case ACCESS_READ: return "read"; case ACCESS_INHERIT: return "inherit"; default: return "none"; }
}
static Access parse_access(const char *s) {
    if (!s) return (Access)-1;
    for (int a=ACCESS_NONE; a<=ACCESS_INHERIT; ++a) if (!strcmp(s,access_name((Access)a))) return (Access)a;
    return (Access)-1;
}
static FspCode explicit_access(Db *db,uint64_t uid,uint64_t id,Access *out,bool *found) {
    *out=ACCESS_NONE; *found=false;
    sqlite3_stmt *st=NULL;
    int rc=sqlite3_prepare_v2(db_sql(db),"SELECT access FROM acl WHERE resource_id=? AND grantee_id=?",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)id);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,2,(sqlite3_int64)uid);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    FspCode code=FSP_OK;
    if(rc==SQLITE_ROW) {
        *out=parse_access((const char *)sqlite3_column_text(st,0)); *found=true;
        if (*out!=ACCESS_NONE && *out!=ACCESS_READ && *out!=ACCESS_READ_WRITE) code=FSP_IO_ERROR;
    } else if(rc!=SQLITE_DONE) code=sql_code(rc);
    sqlite3_finalize(st); return code;
}
static FspCode group_access(Db *db,uint64_t uid,uint64_t owner,Access *out) {
    sqlite3_stmt *st=NULL;
    int rc=sqlite3_prepare_v2(db_sql(db),"SELECT 1 FROM acl JOIN resources ON resources.id=acl.resource_id WHERE grantee_id=? AND owner_id=? AND access IN ('read','read_write') LIMIT 1",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)uid);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,2,(sqlite3_int64)owner);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    FspCode code=rc==SQLITE_ROW?FSP_OK:rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
    if(code==FSP_OK) *out=ACCESS_READ;
    sqlite3_finalize(st); return code;
}
FspCode acl_effective(Db *db,uint64_t uid,const ResourceRef *r,Access *out) {
    *out=ACCESS_NONE;
    if(!uid) return FSP_AUTH_REQUIRED;
    FspCode code=ref_validate(db,uid,r);
    if(code!=FSP_OK) return code;
    if(r->kind==REF_SHARED) { *out=ACCESS_READ; return FSP_OK; }
    if(r->kind==REF_OWNER_GROUP) return group_access(db,uid,r->owner_id,out);
    if(r->kind!=REF_REAL) return FSP_INVALID_REQUEST;
    Node node={0};
    code=node_by_id(db,r->id,&node);
    if(code!=FSP_OK) return code;
    if(node.owner_id==uid) { *out=ACCESS_OWNER; return FSP_OK; }
    if(!r->anchor_id) return FSP_ACCESS_DENIED;
    /* Walk target to anchor, then evaluate inheritance from anchor downward. */
    uint64_t chain[FSP_DEPTH_MAX+1]; size_t n=0;
    while(1) {
        if(n>=FSP_DEPTH_MAX+1 || node.owner_id!=r->owner_id) return FSP_IO_ERROR;
        chain[n++]=node.id;
        if(node.id==r->anchor_id) break;
        if(!node.parent_id) return FSP_NOT_FOUND;
        code=node_by_id(db,node.parent_id,&node);
        if(code!=FSP_OK) return code;
        if(node.type!=RESOURCE_DIR) return FSP_IO_ERROR;
    }
    Access current=ACCESS_NONE;
    for(size_t i=n;i>0;--i) {
        Access value; bool found;
        code=explicit_access(db,uid,chain[i-1],&value,&found);
        if(code!=FSP_OK) return code;
        if(found) current=value;
        if(i==n && (!found || current==ACCESS_NONE)) return FSP_NOT_FOUND;
        if(i>1 && current==ACCESS_NONE) return FSP_ACCESS_DENIED;
    }
    *out=current; return FSP_OK;
}
FspCode acl_check(Db *db,uint64_t uid,const ResourceRef *r,Need need) {
    Access a; FspCode code=acl_effective(db,uid,r,&a);
    if(code!=FSP_OK) return code;
    bool allowed=need==NEED_READ?(a==ACCESS_READ||a==ACCESS_READ_WRITE||a==ACCESS_OWNER):need==NEED_WRITE?(a==ACCESS_READ_WRITE||a==ACCESS_OWNER):need==NEED_OWNER&&a==ACCESS_OWNER;
    return allowed?FSP_OK:FSP_ACCESS_DENIED;
}
FspCode acl_get(Db *db,uint64_t uid,const ResourceRef *r,cJSON **out) {
    *out=NULL;
    if(r->kind!=REF_REAL) return FSP_INVALID_REQUEST;
    Access a; FspCode code=acl_effective(db,uid,r,&a);
    if(code!=FSP_OK) return code;
    if(a==ACCESS_NONE) return FSP_ACCESS_DENIED;
    cJSON *data=cJSON_CreateObject();
    if(!data) return FSP_IO_ERROR;
    cJSON *grants=cJSON_AddArrayToObject(data,"grants");
    if(!grants || !cJSON_AddStringToObject(data,"access",access_name(a))) { code=FSP_IO_ERROR; goto fail; }
    if(a==ACCESS_OWNER) {
        sqlite3_stmt *st=NULL;
        int rc=sqlite3_prepare_v2(db_sql(db),"SELECT username,access FROM acl JOIN users ON users.id=acl.grantee_id WHERE resource_id=? ORDER BY username COLLATE BINARY",-1,&st,NULL);
        if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)r->id);
        size_t grant_bytes=0;
        if(rc==SQLITE_OK) while((rc=sqlite3_step(st))==SQLITE_ROW) {
            grant_bytes+=(size_t)sqlite3_column_bytes(st,0)+(size_t)sqlite3_column_bytes(st,1)+32;
            if(grant_bytes>FSP_CONTROL_MAX-256) { code=FSP_LIMIT_EXCEEDED; break; }
            cJSON *g=cJSON_CreateObject();
            if(!g || !cJSON_AddStringToObject(g,"user",(const char *)sqlite3_column_text(st,0)) || !cJSON_AddStringToObject(g,"access",(const char *)sqlite3_column_text(st,1)) || !cJSON_AddItemToArray(grants,g)) { cJSON_Delete(g); rc=SQLITE_NOMEM; break; }
        }
        sqlite3_finalize(st);
        if(code!=FSP_OK) goto fail;
        if(rc!=SQLITE_DONE) { code=sql_code(rc); goto fail; }
    }
    char *encoded=cJSON_PrintUnformatted(data);
    if(!encoded) { code=FSP_IO_ERROR; goto fail; }
    size_t length=strlen(encoded); cJSON_free(encoded);
    if(length>FSP_CONTROL_MAX-256) { code=FSP_LIMIT_EXCEEDED; goto fail; }
    *out=data; return FSP_OK;
fail: cJSON_Delete(data); return code;
}
FspCode acl_set(Db *db,uint64_t uid,const ResourceRef *r,const char *user,Access level) {
    if(r->kind!=REF_REAL || !user || (level!=ACCESS_NONE && level!=ACCESS_READ && level!=ACCESS_READ_WRITE && level!=ACCESS_INHERIT)) return FSP_INVALID_REQUEST;
    FspCode code=acl_check(db,uid,r,NEED_OWNER);
    if(code!=FSP_OK) return code;
    Node node={0}; code=node_by_id(db,r->id,&node);
    if(code!=FSP_OK) return code;
    if(!node.parent_id || node.owner_id!=uid) return FSP_INVALID_REQUEST;
    if(node.version>=FSP_JSON_MAX) return FSP_LIMIT_EXCEEDED;
    sqlite3 *sql=db_sql(db); sqlite3_stmt *st=NULL;
    int rc=sqlite3_prepare_v2(sql,"SELECT id FROM users WHERE username=?",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_text(st,1,user,-1,SQLITE_TRANSIENT);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    uint64_t grantee=rc==SQLITE_ROW?(uint64_t)sqlite3_column_int64(st,0):0;
    sqlite3_finalize(st); st=NULL;
    if(rc!=SQLITE_ROW) return rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
    if(grantee==uid) return FSP_INVALID_REQUEST;
    code=db_begin(db); if(code!=FSP_OK) return code;
    const char *query=level==ACCESS_INHERIT?"DELETE FROM acl WHERE resource_id=? AND grantee_id=?":"INSERT INTO acl(resource_id,grantee_id,access) VALUES(?,?,?) ON CONFLICT(resource_id,grantee_id) DO UPDATE SET access=excluded.access";
    rc=sqlite3_prepare_v2(sql,query,-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)r->id);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,2,(sqlite3_int64)grantee);
    if(rc==SQLITE_OK && level!=ACCESS_INHERIT) rc=sqlite3_bind_text(st,3,access_name(level),-1,SQLITE_STATIC);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    sqlite3_finalize(st); st=NULL;
    if(rc!=SQLITE_DONE) { code=sql_code(rc); goto rollback; }
    rc=sqlite3_prepare_v2(sql,"UPDATE resources SET version=version+1,updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)r->id);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    sqlite3_finalize(st);
    if(rc!=SQLITE_DONE || sqlite3_changes(sql)!=1) { code=sql_code(rc); goto rollback; }
    code=db_commit(db); if(code==FSP_OK) return code;
rollback: db_rollback(db); return code;
}
FspCode acl_handle(Session *s,Db *db,const Request *req,Reply *out) {
    out->data=NULL;
    if(!s->uid) return out->code=FSP_AUTH_REQUIRED;
    const char *path=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(req->args,"path"));
    if(!path) return out->code=FSP_INVALID_REQUEST;
    ResourceRef ref={0}; Guard guard={0};
    const cJSON *id=cJSON_GetObjectItemCaseSensitive(req->args,"expected_id"), *version=cJSON_GetObjectItemCaseSensitive(req->args,"expected_version");
    if(id && version) { guard.present=true; guard.id=(uint64_t)cJSON_GetNumberValue(id); guard.version=(uint64_t)cJSON_GetNumberValue(version); }
    namespace_lock();
    FspCode code=resolve(db,s,path,&ref);
    if(code==FSP_OK) code=guard_check(&ref,&guard);
    if(code==FSP_OK) {
        if(!strcmp(req->op,"ACL_GET")) code=acl_get(db,s->uid,&ref,&out->data);
        else if(!strcmp(req->op,"ACL_SET")) {
            cJSON *data=cJSON_CreateObject();
            if(!data) code=FSP_IO_ERROR;
            else {
                code=acl_set(db,s->uid,&ref,cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(req->args,"user")),parse_access(cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(req->args,"access"))));
                if(code==FSP_OK) out->data=data; else cJSON_Delete(data);
            }
        } else code=FSP_UNKNOWN_OP;
    }
    namespace_unlock(); return out->code=code;
}
