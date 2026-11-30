#include "mock_services.h"
#include "auth.h"
#include "acl.h"
#include "session.h"
#include "audit.h"
#include "db.h"
#include "fsp_context.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

static void seed(Db *db) {
    test_sql(db,"INSERT INTO users(username,salt,password_hash,kdf_iterations,created_at) VALUES('alice',randomblob(16),randomblob(32),600000,'now'),('bob',randomblob(16),randomblob(32),600000,'now'); INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(1,NULL,'','dir',0,'now','now'),(2,NULL,'','dir',0,'now','now'),(1,1,'docs','dir',0,'now','now'),(1,3,'private','dir',0,'now','now'),(1,4,'leaf','dir',0,'now','now');");
}
static long count(Db *db,const char *query) { sqlite3_stmt *st=NULL; assert(sqlite3_prepare_v2(db_sql(db),query,-1,&st,NULL)==SQLITE_OK); assert(sqlite3_step(st)==SQLITE_ROW); long n=sqlite3_column_int(st,0); sqlite3_finalize(st); return n; }
typedef struct { Session s; FspCode code; } Claim;
static void *claim(void *arg) { Claim *c=arg; c->code=session_claim(&c->s,42,"alice"); return NULL; }
static void auth_test(Db *db) {
    uint64_t a,b,id; assert(auth_register(db,"alice","password123",&a)==FSP_OK); assert(auth_register(db,"bob","password123",&b)==FSP_OK && a!=b);
    assert(auth_register(db,"alice","password123",&id)==FSP_ALREADY_EXISTS && id==0);
    assert(auth_register(db,"Alice","password123",&id)==FSP_INVALID_REQUEST);
    assert(auth_register(db,"valid","short",&id)==FSP_INVALID_REQUEST);
    assert(count(db,"SELECT count(*) FROM resources WHERE parent_id IS NULL")==2);
    assert(count(db,"SELECT count(DISTINCT hex(salt)) FROM users")==2);
    assert(count(db,"SELECT count(*) FROM users WHERE length(password_hash)=32 AND kdf_iterations=600000 AND password_hash != 'password123'")==2);
    Session x,y,z; assert(session_init(&x,1)==FSP_OK); assert(session_init(&y,2)==FSP_OK); assert(session_init(&z,3)==FSP_OK);
    assert(auth_login(db,&x,"alice","incorrect")==FSP_AUTH_FAILED);
    assert(auth_login(db,&x,"unknown","password123")==FSP_AUTH_FAILED);
    assert(auth_login(db,&x,"alice","password123")==FSP_OK && x.state==IDLE && !strcmp(x.cwd.path,"/"));
    assert(auth_login(db,&y,"alice","incorrect")==FSP_AUTH_FAILED);
    assert(auth_login(db,&y,"alice","password123")==FSP_ALREADY_LOGGED_IN);
    assert(auth_login(db,&z,"bob","password123")==FSP_OK);
    Session stale=x; session_release(&x); assert(auth_login(db,&y,"alice","password123")==FSP_OK); session_release(&stale);
    assert(session_init(&x,1)==FSP_OK); assert(auth_login(db,&x,"alice","password123")==FSP_ALREADY_LOGGED_IN);
    session_release(&y); session_release(&z); session_release(&x);
    Claim c[2]; pthread_t t[2]; for(int i=0;i<2;i++) { assert(session_init(&c[i].s,i)==FSP_OK); assert(!pthread_create(&t[i],NULL,claim,&c[i])); } for(int i=0;i<2;i++) pthread_join(t[i],NULL);
    assert((c[0].code==FSP_OK && c[1].code==FSP_ALREADY_LOGGED_IN)||(c[1].code==FSP_OK && c[0].code==FSP_ALREADY_LOGGED_IN)); for(int i=0;i<2;i++) session_release(&c[i].s);
    test_sql(db,"CREATE TRIGGER fail_root BEFORE INSERT ON resources BEGIN SELECT RAISE(ABORT,'fixture failure'); END;");
    assert(auth_register(db,"charlie","password123",&id)!=FSP_OK && id==0); assert(count(db,"SELECT count(*) FROM users WHERE username='charlie'")==0);
}
static void acl_test(Db *db) {
    seed(db); ResourceRef docs=test_ref(db,3,0,"/docs"), private=test_ref(db,4,0,"/docs/private"), alias=test_ref(db,3,3,"/shared/alice/3"), child=test_ref(db,4,3,"/shared/alice/3/private"), direct=test_ref(db,4,4,"/shared/alice/4"), leaf=test_ref(db,5,3,"/shared/alice/3/private/leaf");
    namespace_lock();
    assert(acl_check(db,1,&docs,NEED_OWNER)==FSP_OK); assert(acl_check(db,2,&alias,NEED_READ)==FSP_NOT_FOUND);
    assert(acl_set(db,1,&docs,"bob",ACCESS_READ)==FSP_OK); assert(acl_check(db,2,&child,NEED_READ)==FSP_OK); assert(acl_check(db,2,&child,NEED_WRITE)==FSP_ACCESS_DENIED);
    assert(acl_set(db,2,&alias,"alice",ACCESS_NONE)==FSP_ACCESS_DENIED);
    assert(acl_set(db,1,&docs,"alice",ACCESS_READ)==FSP_INVALID_REQUEST);
    assert(acl_set(db,1,&docs,"nobody",ACCESS_READ)==FSP_NOT_FOUND);
    assert(acl_set(db,1,&private,"bob",ACCESS_NONE)==FSP_OK); assert(acl_check(db,2,&leaf,NEED_READ)==FSP_ACCESS_DENIED);
    assert(acl_set(db,1,&private,"bob",ACCESS_INHERIT)==FSP_OK); assert(acl_check(db,2,&leaf,NEED_READ)==FSP_OK);
    assert(acl_set(db,1,&docs,"bob",ACCESS_READ_WRITE)==FSP_OK); assert(acl_check(db,2,&child,NEED_WRITE)==FSP_OK);
    cJSON *json=NULL; assert(acl_get(db,2,&alias,&json)==FSP_OK); assert(cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(json,"grants"))==0); cJSON_Delete(json);
    assert(acl_get(db,1,&docs,&json)==FSP_OK); assert(cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(json,"grants"))==1); cJSON_Delete(json);
    assert(acl_set(db,1,&private,"bob",ACCESS_READ)==FSP_OK); assert(acl_set(db,1,&docs,"bob",ACCESS_NONE)==FSP_OK);
    assert(acl_check(db,2,&child,NEED_READ)==FSP_NOT_FOUND); assert(acl_check(db,2,&direct,NEED_READ)==FSP_OK);
    ResourceRef root=test_ref(db,1,0,"/"); assert(acl_set(db,1,&root,"bob",ACCESS_READ)==FSP_INVALID_REQUEST);
    namespace_unlock();
    Session s; assert(session_init(&s,1)==FSP_OK); assert(session_claim(&s,1,"alice")==FSP_OK); s.state=IDLE;
    Request req={.op="ACL_SET",.args=cJSON_Parse("{\"path\":\"/docs\",\"user\":\"bob\",\"access\":\"read\",\"expected_id\":3,\"expected_version\":1}")}; Reply reply;
    assert(acl_handle(&s,db,&req,&reply)==FSP_STALE_RESOURCE && !reply.data); cJSON_Delete((cJSON *)req.args); session_release(&s);
}
static void activity_test(Db *db) {
    seed(db); AuditEvent e={.sid=1,.uid=1,.op="LOGIN",.path="password123",.outcome="ok",.code=FSP_OK}; assert(audit_write(db,&e)==FSP_OK);
    e.op="DOWNLOAD_INIT";e.path="/docs/file";e.outcome="sent";e.has_bytes=true;e.bytes=123;assert(audit_write(db,&e)==FSP_OK);
    e.uid=2; e.op="LOGIN";e.path="secret";e.has_bytes=false;e.outcome="ok";assert(audit_write(db,&e)==FSP_OK);
    e.uid=1;e.op="LOGIN";e.outcome="error";e.code=FSP_AUTH_FAILED;assert(audit_write(db,&e)==FSP_OK);
    e.op="LOG_LIST";assert(audit_write(db,&e)==FSP_OK);
    assert(count(db,"SELECT count(*) FROM activity_log")==4); assert(count(db,"SELECT count(*) FROM activity_log WHERE path='password123' OR path='secret'")==0); assert(count(db,"SELECT count(*) FROM activity_log WHERE user_id IS NULL")==1);
    cJSON *out=NULL; assert(audit_list(db,1,0,1,&out)==FSP_OK); assert(cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(out,"entries"))==1); assert(cJSON_GetNumberValue(cJSON_GetObjectItemCaseSensitive(out,"next_cursor"))==1); cJSON_Delete(out);
    assert(audit_list(db,1,1,1,&out)==FSP_OK); assert(cJSON_IsNull(cJSON_GetObjectItemCaseSensitive(out,"next_cursor"))); cJSON_Delete(out);
    assert(audit_list(db,2,0,100,&out)==FSP_OK); assert(cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(out,"entries"))==1); cJSON_Delete(out);
    assert(audit_list(db,0,0,1,&out)==FSP_AUTH_REQUIRED && !out);
}
int main(int argc,char **argv) { assert(argc==2); Db *db=test_db_open(); if(!strcmp(argv[1],"auth")) auth_test(db); else if(!strcmp(argv[1],"acl")) acl_test(db); else if(!strcmp(argv[1],"activity")) activity_test(db); else return 2; test_db_close(db); printf("%s module tests passed\n",argv[1]); return 0; }
