#include "path.h"
#include "resource.h"
#include "acl.h"
#include "internal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

bool valid_name(const char *name) {
    size_t n=strlen(name);
    if (!n || n>FSP_NAME_MAX || !valid_utf8((const unsigned char *)name,n)) return false;
    for (const unsigned char *p=(const unsigned char *)name;*p;++p)
        if (*p<32 || *p==127 || *p=='\\' || *p=='/' ||
            (*p==0xc2 && p[1]>=0x80 && p[1]<=0x9f)) return false;
    return strcmp(name,".") && strcmp(name,"..");
}
FspCode path_append(const char *parent,const char *name,char out[4097]) {
    int n=snprintf(out,4097,"%s%s%s",parent,strcmp(parent,"/")?"/":"",name);
    if (n<0 || n>4096) return FSP_LIMIT_EXCEEDED;
    unsigned depth=0; for (const char *p=out;*p;++p) if (*p=='/') ++depth;
    return depth>FSP_DEPTH_MAX?FSP_LIMIT_EXCEEDED:FSP_OK;
}
static FspCode child_ref(Db *db,const Session *s,const ResourceRef *parent,const char *name,ResourceRef *out) {
    char path[4097]; FspCode code=path_append(parent->path,name,path); if (code!=FSP_OK) return code;
    if (parent->kind==REF_REAL && !strcmp(parent->path,"/") && !strcmp(name,"shared")) {
        memset(out,0,sizeof *out); out->kind=REF_SHARED; out->type=RESOURCE_DIR; strcpy(out->path,"/shared"); return FSP_OK;
    }
    if (parent->kind==REF_SHARED) {
        sqlite3_stmt *q=NULL;
        code=sql_prepare(db,"SELECT id FROM users WHERE username=?",&q); if (code!=FSP_OK) return code;
        sqlite3_bind_text(q,1,name,-1,SQLITE_TRANSIENT); int rc=sqlite3_step(q);
        uint64_t owner=rc==SQLITE_ROW?(uint64_t)sqlite3_column_int64(q,0):0;
        sqlite3_finalize(q);
        if (!owner) return rc==SQLITE_DONE?FSP_NOT_FOUND:sql_code(rc);
        memset(out,0,sizeof *out); out->kind=REF_OWNER_GROUP; out->owner_id=owner; out->type=RESOURCE_DIR;
        if (strlen(name)>32) return FSP_NOT_FOUND;
        strcpy(out->owner,name); strcpy(out->path,path); return FSP_OK;
    }
    Node node;
    if (parent->kind==REF_OWNER_GROUP) {
        if (name[0]<'1' || name[0]>'9' || strspn(name,"0123456789")!=strlen(name) || strlen(name)>16) return FSP_NOT_FOUND;
        uint64_t id=strtoull(name,NULL,10); if (!id || id>FSP_JSON_MAX) return FSP_NOT_FOUND;
        code=node_by_id(db,id,&node);
        if (code!=FSP_OK) return code;
        if (node.owner_id!=parent->owner_id || !node.parent_id || node.owner_id==s->uid) return FSP_NOT_FOUND;
        return ref_from_node(&node,path,id,out);
    }
    code=node_child(db,parent->id,name,&node); if (code!=FSP_OK) return code;
    return ref_from_node(&node,path,parent->anchor_id,out);
}
static FspCode walk(Db *db,const Session *s,const char *path,bool authorize,ResourceRef *out) {
    memset(out,0,sizeof *out); size_t len=strlen(path);
    if (!len || len>FSP_PATH_MAX || !valid_utf8((const unsigned char *)path,len)) return FSP_INVALID_PATH;
    for (const unsigned char *p=(const unsigned char *)path;*p;++p)
        if (*p<32 || *p==127 || *p=='\\' || (*p==0xc2 && p[1]>=0x80 && p[1]<=0x9f)) return FSP_INVALID_PATH;
    if (strstr(path,"//")) return FSP_INVALID_PATH;
    char absolute[4097];
    if (*path=='/') strcpy(absolute,path);
    else {
        int n=snprintf(absolute,sizeof absolute,"%s%s%s",s->cwd.path,strcmp(s->cwd.path,"/")?"/":"",path);
        if (n<0 || n>4096) return FSP_INVALID_PATH;
    }
    Node root; FspCode code=node_root(db,s->uid,&root); if (code!=FSP_OK) return code;
    /* Stack preserves the grant anchor: '..' never follows a physical parent. */
    ResourceRef *stack=calloc(FSP_DEPTH_MAX+1,sizeof *stack); if (!stack) return FSP_IO_ERROR;
    code=ref_from_node(&root,"/",0,&stack[0]); unsigned depth=0;
    char *save=NULL;
    for (char *part=strtok_r(absolute,"/",&save);part;part=strtok_r(NULL,"/",&save)) {
        if (stack[depth].type!=RESOURCE_DIR) { code=FSP_INVALID_PATH; break; }
        if (!strcmp(part,".")) continue;
        if (!strcmp(part,"..")) { if (depth) --depth; continue; }
        if (!valid_name(part)) { code=FSP_INVALID_PATH; break; }
        if (depth==FSP_DEPTH_MAX) { code=FSP_LIMIT_EXCEEDED; break; }
        code=child_ref(db,s,&stack[depth],part,&stack[depth+1]); if (code!=FSP_OK) break;
        ++depth;
        if (authorize) { code=acl_check(db,s->uid,&stack[depth],NEED_READ); if (code!=FSP_OK) break; }
    }
    if (code==FSP_OK && path[len-1]=='/' && stack[depth].type!=RESOURCE_DIR) code=FSP_INVALID_PATH;
    if (code==FSP_OK) *out=stack[depth];
    free(stack); return code;
}
FspCode resolve(Db *db,const Session *s,const char *path,ResourceRef *out) { return walk(db,s,path,true,out); }
FspCode resolve_raw(Db *db,const Session *s,const char *path,ResourceRef *out) { return walk(db,s,path,false,out); }
FspCode resolve_parent(Db *db,const Session *s,const char *path,ResourceRef *parent,char name[256]) {
    memset(parent,0,sizeof *parent); name[0]=0;
    size_t len=strlen(path); if (!len || len>FSP_PATH_MAX || strstr(path,"//")) return FSP_INVALID_PATH;
    char copy[4097]; strcpy(copy,path);
    if (len>1 && copy[len-1]=='/') copy[--len]=0;
    char *slash=strrchr(copy,'/'); const char *base=slash?slash+1:copy;
    if (!valid_name(base)) return FSP_INVALID_PATH;
    const char *p=".";
    if (slash) { if (slash==copy) p="/"; else { *slash=0; p=copy; } }
    ResourceRef resolved;
    FspCode code=resolve(db,s,p,&resolved); if (code!=FSP_OK) return code;
    if (resolved.kind!=REF_REAL || resolved.type!=RESOURCE_DIR || (!strcmp(resolved.path,"/") && !strcmp(base,"shared"))) return FSP_INVALID_PATH;
    char joined[4097]; code=path_append(resolved.path,base,joined);
    if (code!=FSP_OK) return code;
    /* Publish both outputs only after every validation succeeds. */
    *parent=resolved; strcpy(name,base); return FSP_OK;
}
FspCode ref_validate(Db *db,uint64_t uid,const ResourceRef *r) {
    Session session={.uid=uid}; strcpy(session.cwd.path,"/"); ResourceRef fresh;
    FspCode code=resolve_raw(db,&session,r->path,&fresh); if (code!=FSP_OK) return code;
    return fresh.kind==r->kind && fresh.id==r->id && fresh.owner_id==r->owner_id &&
           fresh.anchor_id==r->anchor_id && fresh.type==r->type ? FSP_OK : FSP_NOT_FOUND;
}
FspCode cwd_validate(Db *db,Session *s) {
    ResourceRef fresh; FspCode code=resolve(db,s,s->cwd.path,&fresh);
    if (code==FSP_OK && fresh.id==s->cwd.id && fresh.kind==s->cwd.kind && fresh.type==RESOURCE_DIR) { s->cwd=fresh; return FSP_OK; }
    if (code!=FSP_OK && code!=FSP_NOT_FOUND && code!=FSP_ACCESS_DENIED && code!=FSP_INVALID_PATH) return code;
    return resolve(db,s,"/",&s->cwd);
}
FspCode guard_check(const ResourceRef *r,const Guard *guard) {
    if (!guard->present) return FSP_OK;
    if (r->kind!=REF_REAL) return FSP_INVALID_REQUEST;
    return r->id==guard->id && r->version==guard->version?FSP_OK:FSP_STALE_RESOURCE;
}
