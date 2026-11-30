#include "resource.h"
#include "acl.h"
#include "internal.h"
#include <stdio.h>
#include <string.h>

static FspCode lookup(Db *db, const char *where, uint64_t id, const char *name, Node *out) {
    memset(out,0,sizeof *out);
    char query[700];
    snprintf(query,sizeof query,"SELECT r.id,r.owner_id,coalesce(r.parent_id,0),r.version,r.size,r.type,r.name,u.username,coalesce(r.blob_id,''),coalesce(r.sha256,'') FROM resources r JOIN users u ON u.id=r.owner_id WHERE %s",where);
    sqlite3_stmt *q=NULL; FspCode code=sql_prepare(db,query,&q);
    if (code!=FSP_OK) return code;
    sqlite3_bind_int64(q,1,(sqlite3_int64)id);
    if (name) sqlite3_bind_text(q,2,name,-1,SQLITE_TRANSIENT);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        out->id=(uint64_t)sqlite3_column_int64(q,0); out->owner_id=(uint64_t)sqlite3_column_int64(q,1);
        out->parent_id=(uint64_t)sqlite3_column_int64(q,2); out->version=(uint64_t)sqlite3_column_int64(q,3);
        out->size=(uint64_t)sqlite3_column_int64(q,4);
        out->type=!strcmp((const char *)sqlite3_column_text(q,5),"dir")?RESOURCE_DIR:RESOURCE_FILE;
        char *dest[]={out->name,out->owner,out->blob_id,out->sha256}; size_t cap[]={256,33,33,65};
        for (size_t i=0;i<4;++i) {
            const char *text=(const char *)sqlite3_column_text(q,(int)i+6);
            if (!text || strlen(text)>=cap[i]) { code=FSP_IO_ERROR; break; }
            strcpy(dest[i],text);
        }
    } else code=rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
    sqlite3_finalize(q);
    if (code!=FSP_OK) memset(out,0,sizeof *out);
    return code;
}
FspCode node_by_id(Db *db,uint64_t id,Node *out) { return lookup(db,"r.id=?",id,NULL,out); }
FspCode node_child(Db *db,uint64_t parent_id,const char *name,Node *out) { return lookup(db,"r.parent_id=? AND r.name=?",parent_id,name,out); }
FspCode node_root(Db *db,uint64_t uid,Node *out) { return lookup(db,"r.owner_id=? AND r.parent_id IS NULL",uid,NULL,out); }
FspCode node_is_ancestor(Db *db,uint64_t ancestor,uint64_t id,bool *out) {
    *out=false;
    for (unsigned depth=0;depth<=FSP_DEPTH_MAX;++depth) {
        Node node; FspCode code=node_by_id(db,id,&node); if (code!=FSP_OK) return code;
        if (node.id==ancestor) { *out=true; return FSP_OK; }
        if (!node.parent_id) return FSP_OK;
        id=node.parent_id;
    }
    return FSP_IO_ERROR;
}
FspCode resource_create_root(Db *db,uint64_t uid) {
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,NULL,'','dir',0,?,?)",&q);
    if (code!=FSP_OK) return code;
    char now[21]; utc_now(now);
    sqlite3_bind_int64(q,1,(sqlite3_int64)uid); sqlite3_bind_text(q,2,now,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,3,now,-1,SQLITE_TRANSIENT);
    code=sql_code(sqlite3_step(q)); sqlite3_finalize(q); return code;
}
FspCode ref_from_node(const Node *node,const char *path,uint64_t anchor,ResourceRef *out) {
    memset(out,0,sizeof *out);
    if (strlen(path)>FSP_PATH_MAX) return FSP_INVALID_PATH;
    out->kind=REF_REAL; out->id=node->id; out->owner_id=node->owner_id; out->anchor_id=anchor;
    out->version=node->version; out->type=node->type; strcpy(out->owner,node->owner); strcpy(out->path,path);
    return FSP_OK;
}
FspCode resource_stat(Db *db,const Session *s,const ResourceRef *r,Entry *out) {
    memset(out,0,sizeof *out); Access access;
    FspCode code=acl_effective(db,s->uid,r,&access); if (code!=FSP_OK) return code;
    if (access<ACCESS_READ) return FSP_ACCESS_DENIED;
    out->id=r->id; out->version=r->version; out->type=r->type; out->access=access;
    strcpy(out->path,r->path); strcpy(out->owner,r->owner);
    if (r->kind!=REF_REAL) strcpy(out->name,r->kind==REF_SHARED?"shared":r->owner);
    else {
        Node node; code=node_by_id(db,r->id,&node);
        if (code!=FSP_OK) { memset(out,0,sizeof *out); return code; }
        out->size=node.size; out->version=node.version; strcpy(out->name,node.name); strcpy(out->sha256,node.sha256);
    }
    return FSP_OK;
}
cJSON *entry_to_json(const Entry *entry) {
    cJSON *out=cJSON_CreateObject(); if (!out) return NULL;
    const char *access=entry->access==ACCESS_OWNER?"owner":entry->access==ACCESS_READ_WRITE?"read_write":"read";
    if (!cJSON_AddNumberToObject(out,"id",(double)entry->id) || !cJSON_AddStringToObject(out,"name",entry->name) ||
        !cJSON_AddStringToObject(out,"path",entry->path) || !cJSON_AddStringToObject(out,"type",entry->type==RESOURCE_DIR?"dir":"file") ||
        !cJSON_AddNumberToObject(out,"size",(double)entry->size) || !cJSON_AddStringToObject(out,"owner",entry->owner) ||
        !cJSON_AddNumberToObject(out,"version",(double)entry->version) || !cJSON_AddStringToObject(out,"access",access)) {
        cJSON_Delete(out); return NULL;
    }
    return out;
}
