#include "mock_services.h"
#include "db.h"
#include "resource.h"
#include "path.h"
#include "acl.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
struct Db { sqlite3 *sql; };
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
void namespace_lock(void) { pthread_mutex_lock(&lock); }
void namespace_unlock(void) { pthread_mutex_unlock(&lock); }
const char *fsp_code_name(FspCode c) {
    static const char *names[]={"OK","BAD_FRAME","BAD_JSON","INVALID_REQUEST","UNKNOWN_OP","AUTH_REQUIRED","AUTH_FAILED","ALREADY_LOGGED_IN","ALREADY_AUTHENTICATED","ACCESS_DENIED","NOT_FOUND","ALREADY_EXISTS","INVALID_PATH","NOT_EMPTY","TRANSFER_CONFLICT","OFFSET_MISMATCH","SIZE_MISMATCH","CHECKSUM_MISMATCH","NO_SPACE","IO_ERROR","SERVER_BUSY","LIMIT_EXCEEDED","STALE_RESOURCE","INVALID_STATE"};
    return (unsigned)c<sizeof(names)/sizeof(*names)?names[c]:"IO_ERROR";
}
void test_sql(Db *db,const char *sql) { char *err=NULL; if(sqlite3_exec(db->sql,sql,NULL,NULL,&err)!=SQLITE_OK) { fprintf(stderr,"%s\n",err); abort(); } }
static void migration(Db *db,const char *path) { FILE *f=fopen(path,"r"); assert(f); char buf[16384]; size_t n=fread(buf,1,sizeof(buf)-1,f); assert(feof(f)); fclose(f); buf[n]=0; test_sql(db,buf); }
Db *test_db_open(void) { Db *db=calloc(1,sizeof(*db)); assert(db && sqlite3_open(":memory:",&db->sql)==SQLITE_OK); test_sql(db,"PRAGMA foreign_keys=ON"); migration(db,"tests/mocks/001_core.sql"); migration(db,"server/schema/002_acl_log.sql"); return db; }
void test_db_close(Db *db) { assert(sqlite3_close(db->sql)==SQLITE_OK); free(db); }
sqlite3 *db_sql(Db *db) { return db->sql; }
static FspCode exec(Db *db,const char *sql) { return sqlite3_exec(db->sql,sql,NULL,NULL,NULL)==SQLITE_OK?FSP_OK:FSP_IO_ERROR; }
FspCode db_begin(Db *db) { return exec(db,"BEGIN IMMEDIATE"); }
FspCode db_commit(Db *db) { return exec(db,"COMMIT"); }
void db_rollback(Db *db) { (void)exec(db,"ROLLBACK"); }
FspCode resource_create_root(Db *db,uint64_t uid) { sqlite3_stmt *st=NULL; int rc=sqlite3_prepare_v2(db->sql,"INSERT INTO resources(owner_id,name,type,size,created_at,updated_at) VALUES(?,'','dir',0,'now','now')",-1,&st,NULL); if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)uid); if(rc==SQLITE_OK) rc=sqlite3_step(st); sqlite3_finalize(st); return rc==SQLITE_DONE?FSP_OK:FSP_IO_ERROR; }
FspCode node_by_id(Db *db,uint64_t id,Node *out) { memset(out,0,sizeof(*out)); sqlite3_stmt *st=NULL; int rc=sqlite3_prepare_v2(db->sql,"SELECT resources.id,owner_id,parent_id,version,size,type,name,username FROM resources JOIN users ON users.id=owner_id WHERE resources.id=?",-1,&st,NULL); if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)id); if(rc==SQLITE_OK) rc=sqlite3_step(st); if(rc==SQLITE_ROW) { out->id=sqlite3_column_int64(st,0); out->owner_id=sqlite3_column_int64(st,1); out->parent_id=sqlite3_column_int64(st,2); out->version=sqlite3_column_int64(st,3); out->size=sqlite3_column_int64(st,4); out->type=!strcmp((const char *)sqlite3_column_text(st,5),"dir")?RESOURCE_DIR:RESOURCE_FILE; strcpy(out->name,(const char *)sqlite3_column_text(st,6)); strcpy(out->owner,(const char *)sqlite3_column_text(st,7)); } sqlite3_finalize(st); return rc==SQLITE_ROW?FSP_OK:rc==SQLITE_DONE?FSP_NOT_FOUND:FSP_IO_ERROR; }
FspCode node_root(Db *db,uint64_t uid,Node *out) { sqlite3_stmt *st=NULL; int rc=sqlite3_prepare_v2(db->sql,"SELECT id FROM resources WHERE owner_id=? AND parent_id IS NULL",-1,&st,NULL); if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)uid); if(rc==SQLITE_OK) rc=sqlite3_step(st); uint64_t id=rc==SQLITE_ROW?(uint64_t)sqlite3_column_int64(st,0):0; sqlite3_finalize(st); return id?node_by_id(db,id,out):FSP_NOT_FOUND; }
ResourceRef test_ref(Db *db,uint64_t id,uint64_t anchor,const char *path) { Node n; assert(node_by_id(db,id,&n)==FSP_OK); ResourceRef r={.kind=REF_REAL,.id=id,.owner_id=n.owner_id,.anchor_id=anchor,.version=n.version,.type=n.type}; strcpy(r.owner,n.owner); strcpy(r.path,path); return r; }
FspCode ref_validate(Db *db,uint64_t uid,const ResourceRef *r) { if(r->kind==REF_SHARED) return !strcmp(r->path,"/shared")?FSP_OK:FSP_NOT_FOUND; if(r->kind==REF_OWNER_GROUP) return r->owner_id?FSP_OK:FSP_NOT_FOUND; Node n; FspCode c=node_by_id(db,r->id,&n); if(c!=FSP_OK) return c; if(n.owner_id!=r->owner_id || n.type!=r->type) return FSP_NOT_FOUND; if(!r->anchor_id && n.owner_id!=uid) return FSP_NOT_FOUND; if(r->anchor_id) { for(unsigned i=0;i<=FSP_DEPTH_MAX;i++) { if(n.id==r->anchor_id) return FSP_OK; if(!n.parent_id || node_by_id(db,n.parent_id,&n)!=FSP_OK) break; } return FSP_NOT_FOUND; } return FSP_OK; }
FspCode resolve(Db *db,const Session *s,const char *path,ResourceRef *out) { /* Only fixture paths are supported. */ uint64_t id=0,anchor=0; if(!strcmp(path,"/")) { Node root; if(node_root(db,s->uid,&root)!=FSP_OK) return FSP_NOT_FOUND; id=root.id; } else if(!strcmp(path,"/docs")) id=3; else if(!strcmp(path,"/docs/private")) id=4; else if(!strcmp(path,"/shared/alice/3")) id=anchor=3; else if(!strcmp(path,"/shared/alice/3/private")) { id=4; anchor=3; } else if(!strcmp(path,"/shared/alice/4")) id=anchor=4; else return FSP_NOT_FOUND; *out=test_ref(db,id,anchor,path); return acl_check(db,s->uid,out,NEED_READ); }
FspCode guard_check(const ResourceRef *r,const Guard *g) { if(!g->present) return FSP_OK; if(r->kind!=REF_REAL) return FSP_INVALID_REQUEST; return r->id==g->id && r->version==g->version?FSP_OK:FSP_STALE_RESOURCE; }
