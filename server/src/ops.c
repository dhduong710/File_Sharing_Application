#include "ops.h"
#include "db.h"
#include "path.h"
#include "resource.h"
#include "acl.h"
#include "reservation.h"
#include "fsp_context.h"
#include "internal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static FspCode add_entry(cJSON *data,const Entry *entry) {
    cJSON *json=entry_to_json(entry); if (!json) return FSP_IO_ERROR;
    if (!cJSON_AddItemToObject(data,"entry",json)) { cJSON_Delete(json); return FSP_IO_ERROR; }
    return FSP_OK;
}
static FspCode mkdir_op(Db *db,Session *s,const char *path,cJSON *data) {
    ResourceRef parent; char name[256];
    FspCode code=resolve_parent(db,s,path,&parent,name); if (code!=FSP_OK) return code;
    code=acl_check(db,s->uid,&parent,NEED_WRITE); if (code!=FSP_OK) return code;
    code=resource_destination_limits(db,&parent,name,0,0); if (code!=FSP_OK) return code;
    Node node; code=node_child(db,parent.id,name,&node);
    if (code==FSP_OK) return FSP_ALREADY_EXISTS;
    if (code!=FSP_NOT_FOUND) return code;
    MutationScope scope={.spans={{parent.id,LOCK_WRITE}},.count=1}; Reservation reservation={0};
    code=reserve_mutation(db,&scope,s->sid,&reservation); if (code!=FSP_OK) return code;
    code=db_begin(db); sqlite3_stmt *q=NULL;
    if (code==FSP_OK) code=sql_prepare(db,"INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,?,?,'dir',0,?,?)",&q);
    if (code==FSP_OK) {
        char now[21]; utc_now(now);
        sqlite3_bind_int64(q,1,(sqlite3_int64)parent.owner_id); sqlite3_bind_int64(q,2,(sqlite3_int64)parent.id);
        sqlite3_bind_text(q,3,name,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,4,now,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,5,now,-1,SQLITE_TRANSIENT);
        code=sql_code(sqlite3_step(q));
    }
    sqlite3_finalize(q);
    uint64_t id=(uint64_t)sqlite3_last_insert_rowid(db_sql(db));
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) db_rollback(db);
    reservation_release(&reservation);
    if (code!=FSP_OK) return code;
    char canonical[4097]; ResourceRef ref; Entry entry;
    code=path_append(parent.path,name,canonical);
    if (code==FSP_OK) code=node_by_id(db,id,&node);
    if (code==FSP_OK) code=ref_from_node(&node,canonical,parent.anchor_id,&ref);
    if (code==FSP_OK) code=resource_stat(db,s,&ref,&entry);
    return code==FSP_OK?add_entry(data,&entry):code;
}
typedef struct { cJSON *array; uint64_t cursor,seen,returned; unsigned limit; size_t bytes; bool more; } Page;
static FspCode page_entry(Db *db,Session *s,const ResourceRef *ref,Page *page) {
    Entry entry; FspCode code=resource_stat(db,s,ref,&entry);
    if (code==FSP_NOT_FOUND || code==FSP_ACCESS_DENIED) return FSP_OK;
    if (code!=FSP_OK) return code;
    if (page->seen++<page->cursor) return FSP_OK;
    if (page->returned>=page->limit) { page->more=true; return FSP_OK; }
    cJSON *json=entry_to_json(&entry); if (!json) return FSP_IO_ERROR;
    char *serialized=cJSON_PrintUnformatted(json);
    if (!serialized) { cJSON_Delete(json); return FSP_IO_ERROR; }
    size_t bytes=strlen(serialized)+1; cJSON_free(serialized);
    if (page->bytes+bytes>FSP_CONTROL_MAX-256) { cJSON_Delete(json); page->more=true; return FSP_OK; }
    if (!cJSON_AddItemToArray(page->array,json)) { cJSON_Delete(json); return FSP_IO_ERROR; }
    page->bytes+=bytes; ++page->returned; return FSP_OK;
}
FspCode list_directory(Db *db,Session *s,const Request *req,const ResourceRef *dir,cJSON *data) {
    if (dir->type!=RESOURCE_DIR) return FSP_INVALID_PATH;
    const cJSON *cursor=cJSON_GetObjectItemCaseSensitive(req->args,"cursor"),*limit=cJSON_GetObjectItemCaseSensitive(req->args,"limit");
    Page page={.cursor=cursor?(uint64_t)cursor->valuedouble:0,.limit=limit?(unsigned)limit->valuedouble:FSP_PAGE_DEFAULT};
    page.array=cJSON_AddArrayToObject(data,"entries"); if (!page.array) return FSP_IO_ERROR;
    sqlite3_stmt *q=NULL; FspCode code;
    if (dir->kind==REF_SHARED) {
        code=sql_prepare(db,"SELECT DISTINCT u.id,u.username FROM users u JOIN resources r ON r.owner_id=u.id JOIN acl a ON a.resource_id=r.id WHERE a.grantee_id=? AND a.access IN ('read','read_write') AND r.parent_id IS NOT NULL ORDER BY u.username,u.id",&q);
        if (code==FSP_OK) sqlite3_bind_int64(q,1,(sqlite3_int64)s->uid);
    } else if (dir->kind==REF_OWNER_GROUP) {
        code=sql_prepare(db,"SELECT r.id,r.name FROM resources r JOIN acl a ON a.resource_id=r.id WHERE r.owner_id=? AND a.grantee_id=? AND a.access IN ('read','read_write') AND r.parent_id IS NOT NULL ORDER BY r.name,r.id",&q);
        if (code==FSP_OK) { sqlite3_bind_int64(q,1,(sqlite3_int64)dir->owner_id); sqlite3_bind_int64(q,2,(sqlite3_int64)s->uid); }
    } else {
        code=sql_prepare(db,"SELECT id,name FROM resources WHERE parent_id=? ORDER BY name,id",&q);
        if (code==FSP_OK) sqlite3_bind_int64(q,1,(sqlite3_int64)dir->id);
    }
    if (code!=FSP_OK) return code;
    bool shared_pending=!strcmp(dir->path,"/"); int rc=SQLITE_DONE;
    ResourceRef shared={.kind=REF_SHARED,.type=RESOURCE_DIR}; strcpy(shared.path,"/shared");
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        uint64_t id=(uint64_t)sqlite3_column_int64(q,0); const char *name=(const char *)sqlite3_column_text(q,1);
        if (shared_pending && strcmp("shared",name)<0) {
            code=page_entry(db,s,&shared,&page); shared_pending=false;
            if (code!=FSP_OK || page.more) break;
        }
        ResourceRef ref; char path[4097],component[256];
        if (dir->kind==REF_OWNER_GROUP) snprintf(component,sizeof component,"%llu",(unsigned long long)id);
        else {
            if (strlen(name)>255) { code=FSP_IO_ERROR; break; }
            strcpy(component,name);
        }
        code=path_append(dir->path,component,path); if (code!=FSP_OK) break;
        if (dir->kind==REF_SHARED) {
            memset(&ref,0,sizeof ref); ref.kind=REF_OWNER_GROUP; ref.type=RESOURCE_DIR; ref.owner_id=id;
            strcpy(ref.path,path); if (strlen(name)>32) { code=FSP_IO_ERROR; break; } strcpy(ref.owner,name);
        } else {
            Node node; code=node_by_id(db,id,&node);
            if (code==FSP_OK) code=ref_from_node(&node,path,dir->kind==REF_OWNER_GROUP?id:dir->anchor_id,&ref);
            if (code!=FSP_OK) break;
        }
        code=page_entry(db,s,&ref,&page); if (code!=FSP_OK || page.more) break;
    }
    if (code==FSP_OK && !page.more && rc!=SQLITE_DONE) code=sql_code(rc);
    sqlite3_finalize(q);
    if (code==FSP_OK && !page.more && shared_pending) code=page_entry(db,s,&shared,&page);
    if (code!=FSP_OK) return code;
    if (page.more) return cJSON_AddNumberToObject(data,"next_cursor",(double)(page.cursor+page.returned))?FSP_OK:FSP_IO_ERROR;
    return cJSON_AddNullToObject(data,"next_cursor")?FSP_OK:FSP_IO_ERROR;
}
FspCode ops_handle(Session *s,Db *db,const Request *req,Reply *out) {
    cJSON *data=cJSON_CreateObject(); if (!data) return FSP_IO_ERROR;
    FspCode code=FSP_OK; namespace_lock();
    if (!strcmp(req->op,"PWD")) {
        if (!cJSON_AddStringToObject(data,"cwd",s->cwd.path)) code=FSP_IO_ERROR;
    } else {
        const char *path=cJSON_GetObjectItemCaseSensitive(req->args,"path")->valuestring;
        if (!strcmp(req->op,"MKDIR")) code=mkdir_op(db,s,path,data);
        else {
            ResourceRef ref; code=resolve(db,s,path,&ref);
            if (code==FSP_OK && !strcmp(req->op,"CD")) {
                if (ref.type!=RESOURCE_DIR) code=FSP_INVALID_PATH;
                else if (!cJSON_AddStringToObject(data,"cwd",ref.path)) code=FSP_IO_ERROR;
                else s->cwd=ref;
            } else if (code==FSP_OK && !strcmp(req->op,"LIST")) code=list_directory(db,s,req,&ref,data);
            else if (code==FSP_OK && !strcmp(req->op,"STAT")) {
                Guard guard={0}; const cJSON *id=cJSON_GetObjectItemCaseSensitive(req->args,"expected_id");
                if (id) { guard.present=true; guard.id=(uint64_t)id->valuedouble; guard.version=(uint64_t)cJSON_GetObjectItemCaseSensitive(req->args,"expected_version")->valuedouble; }
                Entry entry; code=guard_check(&ref,&guard);
                if (code==FSP_OK) code=resource_stat(db,s,&ref,&entry);
                if (code==FSP_OK) code=add_entry(data,&entry);
                if (code==FSP_OK && !(entry.type==RESOURCE_DIR?cJSON_AddNullToObject(data,"sha256"):cJSON_AddStringToObject(data,"sha256",entry.sha256))) code=FSP_IO_ERROR;
            }
        }
    }
    namespace_unlock();
    if (code!=FSP_OK) cJSON_Delete(data); else out->data=data;
    return out->code=code;
}
