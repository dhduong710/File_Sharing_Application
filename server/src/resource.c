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

#include "db.h"
#include "reservation.h"
#include <errno.h>
#include <fcntl.h>
#include <openssl/rand.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

static bool internal_name(const char *s,bool stage) {
    return s && strlen(s)==(stage?37u:32u) && strspn(s,"0123456789abcdef")==32 && (!stage || !strcmp(s+32,".part"));
}
static FspCode random_name(char out[33]) {
    unsigned char bytes[16];
    if (RAND_bytes(bytes,sizeof bytes)!=1) return FSP_IO_ERROR;
    for (unsigned i=0;i<16;++i) snprintf(out+2*i,3,"%02x",bytes[i]);
    return FSP_OK;
}
FspCode staging_create(Db *db,uint64_t expected_size,char name[64],int *fd) {
    *fd=-1; name[0]=0;
    if (expected_size>FSP_FILE_MAX) return FSP_LIMIT_EXCEEDED;
    struct statvfs v;
    if (fstatvfs(storage_dir(db,true),&v)) return FSP_IO_ERROR;
    if (v.f_frsize && expected_size/v.f_frsize>v.f_bavail) return FSP_NO_SPACE;
    for (unsigned i=0;i<8;++i) {
        char id[33]; FspCode code=random_name(id); if (code!=FSP_OK) return code;
        snprintf(name,64,"%s.part",id);
        *fd=openat(storage_dir(db,true),name,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
        if (*fd>=0) return FSP_OK;
        if (errno!=EEXIST) { name[0]=0; return errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR; }
    }
    name[0]=0; return FSP_IO_ERROR;
}
void staging_discard(Db *db,const char *name) {
    if (internal_name(name,true) && unlinkat(storage_dir(db,true),name,0) && errno!=ENOENT) fprintf(stderr,"staging cleanup: IO_ERROR\n");
}
void storage_unlink(Db *db,const char *blob) {
    if (internal_name(blob,false) && unlinkat(storage_dir(db,false),blob,0) && errno!=ENOENT) fprintf(stderr,"blob cleanup: IO_ERROR\n");
}
FspCode storage_promote(Db *db,const char *stage,uint64_t size,char blob[33]) {
    blob[0]=0;
    if (!internal_name(stage,true)) return FSP_IO_ERROR;
    /* Validate the opened object without waiting for a writer on a FIFO. */
    int fd=openat(storage_dir(db,true),stage,O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC);
    if (fd<0) return FSP_IO_ERROR;
    struct stat st;
    bool valid=!fstat(fd,&st) && S_ISREG(st.st_mode) && (uint64_t)st.st_size==size;
    int synced=valid?fsync(fd):-1; int saved=errno;
    close(fd);
    if (!valid) return FSP_IO_ERROR;
    if (synced) return saved==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR;
    for (unsigned i=0;i<8;++i) {
        FspCode code=random_name(blob); if (code!=FSP_OK) return code;
        if (!linkat(storage_dir(db,true),stage,storage_dir(db,false),blob,0)) {
            if (fsync(storage_dir(db,false))) { int saved=errno; storage_unlink(db,blob); blob[0]=0; return saved==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR; }
            staging_discard(db,stage); return FSP_OK;
        }
        if (errno!=EEXIST) break;
    }
    blob[0]=0; return errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR;
}
FspCode resource_open_read(Db *db,const Session *s,const ResourceRef *r,int *fd,Entry *out) {
    *fd=-1; memset(out,0,sizeof *out);
    FspCode code=acl_check(db,s->uid,r,NEED_READ);
    if (code!=FSP_OK) return code;
    if (r->kind!=REF_REAL || r->type!=RESOURCE_FILE) return FSP_INVALID_PATH;
    Node node; code=node_by_id(db,r->id,&node); if (code!=FSP_OK) return code;
    /* O_NONBLOCK has no effect on regular files; reject other types below. */
    int opened=openat(storage_dir(db,false),node.blob_id,O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC);
    if (opened<0) return FSP_IO_ERROR;
    struct stat st;
    if (fstat(opened,&st) || !S_ISREG(st.st_mode) || (uint64_t)st.st_size!=node.size) { close(opened); return FSP_IO_ERROR; }
    code=resource_stat(db,s,r,out);
    if (code!=FSP_OK) close(opened); else *fd=opened;
    return code;
}
FspCode resource_insert(Db *db,uint64_t owner,uint64_t parent,const char *name,ResourceType type,uint64_t size,const char *hash,const char *blob,uint64_t *id) {
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"INSERT INTO resources(owner_id,parent_id,name,type,size,sha256,blob_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",&q);
    if (code!=FSP_OK) return code;
    char now[21]; utc_now(now);
    sqlite3_bind_int64(q,1,(sqlite3_int64)owner); sqlite3_bind_int64(q,2,(sqlite3_int64)parent);
    sqlite3_bind_text(q,3,name,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,4,type==RESOURCE_DIR?"dir":"file",-1,SQLITE_STATIC);
    sqlite3_bind_int64(q,5,(sqlite3_int64)size);
    if (type==RESOURCE_FILE) { sqlite3_bind_text(q,6,hash,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,7,blob,-1,SQLITE_TRANSIENT); }
    sqlite3_bind_text(q,8,now,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,9,now,-1,SQLITE_TRANSIENT);
    code=sql_code(sqlite3_step(q)); sqlite3_finalize(q);
    *id=code==FSP_OK?(uint64_t)sqlite3_last_insert_rowid(db_sql(db)):0; return code;
}
FspCode resource_publish(Db *db,const Session *s,const UploadReservation *res,const VerifiedUpload *v,Entry *out) {
    memset(out,0,sizeof *out);
    if (!reservation_valid(&res->handle)) return FSP_TRANSFER_CONFLICT;
    FspCode code=acl_check(db,s->uid,&res->parent,NEED_WRITE);
    if (code!=FSP_OK) return code;
    if (v->size!=res->size) return FSP_SIZE_MISMATCH;
    if (strcmp(v->sha256,res->sha256)) return FSP_CHECKSUM_MISMATCH;
    Node node; code=node_child(db,res->parent.id,res->name,&node);
    if (code!=FSP_NOT_FOUND) return code==FSP_OK?FSP_ALREADY_EXISTS:code;
    char path[4097],blob[33]={0}; uint64_t id=0;
    code=resource_destination_limits(db,&res->parent,res->name,0,0);
    if (code==FSP_OK) code=path_append(res->parent.path,res->name,path);
    if (code==FSP_OK) code=storage_promote(db,v->staged_name,v->size,blob);
    if (code==FSP_OK) code=db_begin(db);
    if (code==FSP_OK) code=resource_insert(db,res->parent.owner_id,res->parent.id,res->name,RESOURCE_FILE,v->size,v->sha256,blob,&id);
    ResourceRef ref;
    if (code==FSP_OK) code=node_by_id(db,id,&node);
    if (code==FSP_OK) code=ref_from_node(&node,path,res->parent.anchor_id,&ref);
    if (code==FSP_OK) code=resource_stat(db,s,&ref,out);
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) { db_rollback(db); storage_unlink(db,blob); memset(out,0,sizeof *out); }
    return code;
}
FspCode resource_destination_limits(Db *db,const ResourceRef *parent,const char *name,unsigned extra_depth,size_t extra_bytes) {
    char path[4097]; FspCode code=path_append(parent->path,name,path);
    if (code!=FSP_OK) return code;
    unsigned virtual_depth=0;
    for (const char *p=path;*p;++p) if (*p=='/') ++virtual_depth;
    if (virtual_depth+extra_depth>FSP_DEPTH_MAX || strlen(path)+extra_bytes>FSP_PATH_MAX) return FSP_LIMIT_EXCEEDED;
    unsigned depth=1; size_t bytes=strlen(name)+1;
    for (uint64_t id=parent->id;id;) {
        Node node; code=node_by_id(db,id,&node); if (code!=FSP_OK) return code;
        if (node.parent_id) { ++depth; bytes+=strlen(node.name)+1; }
        if (depth+extra_depth>FSP_DEPTH_MAX || bytes+extra_bytes>FSP_PATH_MAX) return FSP_LIMIT_EXCEEDED;
        id=node.parent_id;
    }
    return FSP_OK;
}
Guard request_guard(const Request *req) {
    const cJSON *id=cJSON_GetObjectItemCaseSensitive(req->args,"expected_id");
    Guard g={0};
    if (id) { g.present=true; g.id=(uint64_t)id->valuedouble; g.version=(uint64_t)cJSON_GetObjectItemCaseSensitive(req->args,"expected_version")->valuedouble; }
    return g;
}
