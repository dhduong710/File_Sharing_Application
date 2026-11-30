/* Bounded metadata snapshots; reservations survive unlocked bulk I/O. */
#include "internal.h"
#include "resource.h"
#include "path.h"
#include "acl.h"
#include "db.h"
#include "reservation.h"
#include "fsp_context.h"
#include <errno.h>
#include <openssl/evp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct { Node node; ResourceRef ref; size_t parent; unsigned depth; uint64_t new_id; char stage[64],blob[33]; } TreeItem;
typedef struct { TreeItem *items; size_t count,cap; uint64_t bytes; } Tree;
static FspCode push(Tree *tree,const Node *n,const ResourceRef *r,size_t parent,unsigned depth) {
    if (tree->count>=FSP_NODE_MAX || tree->bytes+n->size>FSP_TREE_MAX || depth>FSP_DEPTH_MAX) return FSP_LIMIT_EXCEEDED;
    if (tree->count==tree->cap) {
        size_t cap=tree->cap?tree->cap*2:16; if (cap>FSP_NODE_MAX) cap=FSP_NODE_MAX;
        TreeItem *items=realloc(tree->items,cap*sizeof *items); if (!items) return FSP_IO_ERROR;
        tree->items=items; tree->cap=cap;
    }
    TreeItem *item=&tree->items[tree->count++]; memset(item,0,sizeof *item);
    item->node=*n; item->ref=*r; item->parent=parent; item->depth=depth; tree->bytes+=n->size; return FSP_OK;
}
static FspCode collect(Db *db,Session *s,const ResourceRef *root,Need need,Tree *tree) {
    Node node; FspCode code=node_by_id(db,root->id,&node);
    if (code==FSP_OK) code=push(tree,&node,root,0,0);
    for (size_t i=0;code==FSP_OK && i<tree->count;++i) {
        ResourceRef ref=tree->items[i].ref; unsigned depth=tree->items[i].depth;
        code=acl_check(db,s->uid,&ref,need); if (code!=FSP_OK || ref.type!=RESOURCE_DIR) continue;
        sqlite3_stmt *q=NULL; code=sql_prepare(db,"SELECT id FROM resources WHERE parent_id=? ORDER BY name,id",&q);
        if (code!=FSP_OK) break;
        sqlite3_bind_int64(q,1,(sqlite3_int64)ref.id); int rc=SQLITE_DONE;
        while (code==FSP_OK && (rc=sqlite3_step(q))==SQLITE_ROW) {
            ResourceRef child; char path[4097];
            code=node_by_id(db,(uint64_t)sqlite3_column_int64(q,0),&node);
            if (code==FSP_OK) code=path_append(ref.path,node.name,path);
            if (code==FSP_OK) code=ref_from_node(&node,path,ref.anchor_id,&child);
            if (code==FSP_OK) code=push(tree,&node,&child,i,depth+1);
        }
        if (code==FSP_OK) code=sql_code(rc);
        sqlite3_finalize(q);
    }
    return code;
}
static FspCode absent(Db *db,uint64_t parent,const char *name) {
    Node n; FspCode c=node_child(db,parent,name,&n);
    return c==FSP_NOT_FOUND?FSP_OK:c==FSP_OK?FSP_ALREADY_EXISTS:c;
}
static FspCode destination_limits(Db *db,const ResourceRef *parent,const char *name,const Tree *tree,char root_path[4097]) {
    FspCode code=path_append(parent->path,name,root_path); if (code!=FSP_OK) return code;
    size_t prefix=strlen(tree->items[0].ref.path);
    for (size_t i=0;i<tree->count;++i) {
        code=resource_destination_limits(db,parent,name,tree->items[i].depth,strlen(tree->items[i].ref.path)-prefix);
        if (code!=FSP_OK) return code;
    }
    return FSP_OK;
}
static FspCode copy_file(Db *db,Session *s,TreeItem *item) {
    int src=-1,dst=-1; Entry entry;
    namespace_lock(); FspCode code=resource_open_read(db,s,&item->ref,&src,&entry); namespace_unlock();
    if (code==FSP_OK) code=staging_create(db,item->node.size,item->stage,&dst);
    EVP_MD_CTX *hash=EVP_MD_CTX_new();
    if (code==FSP_OK && (!hash || EVP_DigestInit_ex(hash,EVP_sha256(),NULL)!=1)) code=FSP_IO_ERROR;
    unsigned char buffer[FSP_CHUNK_MAX]; uint64_t done=0;
    while (code==FSP_OK && done<item->node.size) {
        namespace_lock(); code=acl_check(db,s->uid,&item->ref,NEED_READ); namespace_unlock();
        if (code!=FSP_OK) break;
        size_t want=item->node.size-done>sizeof buffer?sizeof buffer:(size_t)(item->node.size-done);
        ssize_t n=read(src,buffer,want);
        if (n<0 && errno==EINTR) continue;
        if (n<=0 || EVP_DigestUpdate(hash,buffer,(size_t)n)!=1) { code=FSP_IO_ERROR; break; }
        size_t offset=0;
        while (offset<(size_t)n) {
            ssize_t written=write(dst,buffer+offset,(size_t)n-offset);
            if (written<0 && errno==EINTR) continue;
            if (written<=0) { code=errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR; break; }
            offset+=(size_t)written;
        }
        done+=(uint64_t)n;
    }
    if (code==FSP_OK) {
        unsigned char digest[32]; unsigned len=0; char hex[65];
        if (EVP_DigestFinal_ex(hash,digest,&len)!=1 || len!=32) code=FSP_IO_ERROR;
        else { for(unsigned i=0;i<32;++i) snprintf(hex+2*i,3,"%02x",digest[i]); if (strcmp(hex,item->node.sha256)) code=FSP_CHECKSUM_MISMATCH; }
    }
    EVP_MD_CTX_free(hash);
    if (src>=0) close(src);
    if (dst>=0) { if (code==FSP_OK && fsync(dst)) code=errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR; if (close(dst) && code==FSP_OK) code=FSP_IO_ERROR; }
    if (code==FSP_OK) code=storage_promote(db,item->stage,item->node.size,item->blob);
    return code;
}
FspCode mutation_handle(Session *s,Db *db,const Request *req,Reply *out) {
    bool copy=!strcmp(req->op,"COPY"),del=!strcmp(req->op,"DELETE"),rename=!strcmp(req->op,"RENAME");
    const char *src=cJSON_GetObjectItemCaseSensitive(req->args,del?"path":"src")->valuestring;
    ResourceRef ref,parent={0},old_parent={0}; char name[256]={0},newpath[4097]={0};
    Tree tree={0}; Reservation res={0}; Node node; Guard guard=request_guard(req); bool committed=false;
    cJSON *data=cJSON_CreateObject(); if (!data) return FSP_IO_ERROR;
    namespace_lock(); FspCode code=resolve(db,s,src,&ref);
    if (code==FSP_OK) code=guard_check(&ref,&guard);
    if (code==FSP_OK && (ref.kind!=REF_REAL || !strcmp(ref.path,"/") || (!copy && ref.anchor_id==ref.id))) code=FSP_INVALID_PATH;
    if (code==FSP_OK) code=node_by_id(db,ref.id,&node);
    if (code==FSP_OK && !node.parent_id) code=FSP_INVALID_PATH;
    if (code==FSP_OK) code=collect(db,s,&ref,copy?NEED_READ:NEED_WRITE,&tree);
    if (code==FSP_OK && del && tree.count>1 && !cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(req->args,"recursive"))) code=FSP_NOT_EMPTY;
    if (code==FSP_OK && !copy) {
        char oldpath[4097]; strcpy(oldpath,ref.path); char *slash=strrchr(oldpath,'/'); if (slash==oldpath) slash[1]=0; else *slash=0;
        code=resolve(db,s,oldpath,&old_parent);
        if (code==FSP_OK) code=acl_check(db,s->uid,&old_parent,NEED_WRITE);
    }
    if (code==FSP_OK && !del) {
        const char *dst=cJSON_GetObjectItemCaseSensitive(req->args,"dst")->valuestring;
        /* A trailing slash denotes a directory, including for new targets. */
        if (ref.type==RESOURCE_FILE && dst[strlen(dst)-1]=='/') code=FSP_INVALID_PATH;
        if (code==FSP_OK) code=resolve_parent(db,s,dst,&parent,name);
        if (code==FSP_OK) code=acl_check(db,s->uid,&parent,NEED_WRITE);
        if (code==FSP_OK && !copy && (parent.owner_id!=ref.owner_id || (rename && parent.id!=node.parent_id))) code=FSP_INVALID_PATH;
        bool cycle=false; if (code==FSP_OK) code=node_is_ancestor(db,ref.id,parent.id,&cycle);
        if (code==FSP_OK && cycle) code=FSP_INVALID_PATH;
        if (code==FSP_OK) code=destination_limits(db,&parent,name,&tree,newpath);
        if (code==FSP_OK) code=absent(db,parent.id,name);
        if (code==FSP_OK && !copy && node.version==FSP_JSON_MAX) code=FSP_LIMIT_EXCEEDED;
    }
    if (code==FSP_OK) {
        MutationScope scope={.spans={{ref.id,copy?LOCK_READ:LOCK_WRITE}},.count=1};
        scope.spans[scope.count++]=(LockSpan){del?old_parent.id:parent.id,LOCK_WRITE};
        if (!copy && !del && old_parent.id!=parent.id) scope.spans[scope.count++]=(LockSpan){old_parent.id,LOCK_WRITE};
        code=reserve_mutation(db,&scope,s->sid,&res);
    }
    if (code==FSP_OK && copy) {
        namespace_unlock();
        for(size_t i=0;code==FSP_OK && i<tree.count;++i) if (tree.items[i].node.type==RESOURCE_FILE) code=copy_file(db,s,&tree.items[i]);
        namespace_lock();
        if (code==FSP_OK && !reservation_valid(&res)) code=FSP_TRANSFER_CONFLICT;
        if (code==FSP_OK) code=acl_check(db,s->uid,&parent,NEED_WRITE);
        if (code==FSP_OK) code=absent(db,parent.id,name);
        for(size_t i=0;code==FSP_OK && i<tree.count;++i) {
            code=acl_check(db,s->uid,&tree.items[i].ref,NEED_READ);
            Node current; if (code==FSP_OK) code=node_by_id(db,tree.items[i].node.id,&current);
            if (code==FSP_OK && current.version!=tree.items[i].node.version) code=FSP_STALE_RESOURCE;
        }
    }
    if (code==FSP_OK) {
        code=db_begin(db); sqlite3_stmt *q=NULL;
        if (copy) {
            for(size_t i=0;code==FSP_OK && i<tree.count;++i) {
                TreeItem *it=&tree.items[i];
                code=resource_insert(db,parent.owner_id,i?tree.items[it->parent].new_id:parent.id,i?it->node.name:name,
                    it->node.type,it->node.size,it->node.sha256,it->blob,&it->new_id);
            }
        } else {
            if (code==FSP_OK) code=sql_prepare(db,del?"DELETE FROM resources WHERE id=?":"UPDATE resources SET parent_id=?,name=?,version=version+1,updated_at=? WHERE id=?",&q);
            if (code==FSP_OK) {
                if (del) sqlite3_bind_int64(q,1,(sqlite3_int64)ref.id);
                else {
                    char now[21]; utc_now(now); sqlite3_bind_int64(q,1,(sqlite3_int64)parent.id); sqlite3_bind_text(q,2,name,-1,SQLITE_TRANSIENT);
                    sqlite3_bind_text(q,3,now,-1,SQLITE_TRANSIENT); sqlite3_bind_int64(q,4,(sqlite3_int64)ref.id);
                }
                code=sql_code(sqlite3_step(q));
            }
            sqlite3_finalize(q);
        }
    }
    if (code==FSP_OK && !del) {
        ResourceRef result; Entry entry;
        code=node_by_id(db,copy?tree.items[0].new_id:ref.id,&node);
        if (code==FSP_OK) code=ref_from_node(&node,newpath,parent.anchor_id,&result);
        if (code==FSP_OK) code=resource_stat(db,s,&result,&entry);
        if (code==FSP_OK) {
            cJSON *e=entry_to_json(&entry);
            if (!e || !cJSON_AddItemToObject(data,"entry",e)) { cJSON_Delete(e); code=FSP_IO_ERROR; }
        }
    }
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) db_rollback(db); else committed=true;
    reservation_release(&res); namespace_unlock();
    for(size_t i=0;i<tree.count;++i) {
        staging_discard(db,tree.items[i].stage);
        if (copy && !committed) storage_unlink(db,tree.items[i].blob);
        if (del && committed) storage_unlink(db,tree.items[i].node.blob_id);
    }
    free(tree.items);
    if (code!=FSP_OK) cJSON_Delete(data); else out->data=data;
    return code;
}
