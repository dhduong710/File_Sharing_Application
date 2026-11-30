#include "auth.h"
#include "session.h"
#include "db.h"
#include "resource.h"
#include "fsp_context.h"
#include "internal.h"
#include <limits.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <stdio.h>
#include <string.h>

static bool credentials_valid(const char *user,const char *pw) {
    size_t n=strlen(user), p=strlen(pw);
    return n>=3 && n<=32 && strspn(user,"abcdefghijklmnopqrstuvwxyz0123456789_")==n &&
           p>=8 && p<=128 && valid_utf8((const unsigned char *)pw,p);
}
static bool derive(const char *pw,const unsigned char salt[16],int iterations,unsigned char hash[32]) {
    return PKCS5_PBKDF2_HMAC(pw,(int)strlen(pw),salt,16,iterations,EVP_sha256(),32,hash)==1;
}
FspCode auth_register(Db *db,const char *user,const char *pw,uint64_t *uid) {
    *uid=0; if (!credentials_valid(user,pw)) return FSP_INVALID_REQUEST;
    unsigned char salt[16],hash[32];
    if (RAND_bytes(salt,sizeof salt)!=1 || !derive(pw,salt,FSP_KDF_ITERATIONS,hash)) return FSP_IO_ERROR;
    namespace_lock(); FspCode code=db_begin(db); sqlite3_stmt *q=NULL;
    if (code==FSP_OK) code=sql_prepare(db,"INSERT INTO users(username,salt,password_hash,kdf_iterations,created_at) VALUES(?,?,?,?,?)",&q);
    if (code==FSP_OK) {
        char now[21]; utc_now(now);
        sqlite3_bind_text(q,1,user,-1,SQLITE_TRANSIENT); sqlite3_bind_blob(q,2,salt,16,SQLITE_TRANSIENT);
        sqlite3_bind_blob(q,3,hash,32,SQLITE_TRANSIENT); sqlite3_bind_int(q,4,FSP_KDF_ITERATIONS);
        sqlite3_bind_text(q,5,now,-1,SQLITE_TRANSIENT); code=sql_code(sqlite3_step(q));
    }
    sqlite3_finalize(q);
    if (code==FSP_OK) { *uid=(uint64_t)sqlite3_last_insert_rowid(db_sql(db)); code=resource_create_root(db,*uid); }
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) { db_rollback(db); *uid=0; }
    namespace_unlock(); OPENSSL_cleanse(hash,sizeof hash); OPENSSL_cleanse(salt,sizeof salt); return code;
}
FspCode auth_login(Db *db,Session *s,const char *user,const char *pw) {
    if (!credentials_valid(user,pw)) return FSP_INVALID_REQUEST;
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"SELECT id,salt,password_hash,kdf_iterations FROM users WHERE username=?",&q);
    if (code!=FSP_OK) return code;
    sqlite3_bind_text(q,1,user,-1,SQLITE_TRANSIENT);
    unsigned char salt[16]={0}, expected[32]={0}, actual[32];
    uint64_t uid=0; int iterations=FSP_KDF_ITERATIONS;
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        sqlite3_int64 count=sqlite3_column_int64(q,3);
        if (sqlite3_column_bytes(q,1)!=16 || sqlite3_column_bytes(q,2)!=32 || count<1 || count>INT_MAX) code=FSP_IO_ERROR;
        else {
            uid=(uint64_t)sqlite3_column_int64(q,0); memcpy(salt,sqlite3_column_blob(q,1),16);
            memcpy(expected,sqlite3_column_blob(q,2),32); iterations=(int)count;
        }
    } else code=sql_code(rc);
    sqlite3_finalize(q);
    if (code==FSP_OK && !derive(pw,salt,iterations,actual)) code=FSP_IO_ERROR;
    if (code==FSP_OK) {
        int difference=CRYPTO_memcmp(expected,actual,32);
        if (!uid || difference) code=FSP_AUTH_FAILED;
    }
    OPENSSL_cleanse(actual,sizeof actual); OPENSSL_cleanse(expected,sizeof expected); OPENSSL_cleanse(salt,sizeof salt);
    if (code!=FSP_OK) return code;
    Node root; ResourceRef cwd;
    namespace_lock(); code=node_root(db,uid,&root);
    if (code==FSP_OK) code=ref_from_node(&root,"/",0,&cwd);
    namespace_unlock();
    if (code==FSP_OK) code=session_claim(s,uid,user);
    if (code==FSP_OK) { s->cwd=cwd; s->state=IDLE; }
    return code;
}
FspCode auth_handle(Session *s,Db *db,const Request *req,Reply *out) {
    cJSON *data=cJSON_CreateObject(); if (!data) return FSP_IO_ERROR;
    FspCode code=FSP_OK;
    if (!strcmp(req->op,"LOGOUT")) s->state=CLOSED;
    else {
        const char *user=cJSON_GetObjectItemCaseSensitive(req->args,"username")->valuestring;
        const char *pw=cJSON_GetObjectItemCaseSensitive(req->args,"password")->valuestring;
        uint64_t uid=0;
        if (!strcmp(req->op,"REGISTER")) code=auth_register(db,user,pw,&uid);
        else { code=auth_login(db,s,user,pw); uid=s->uid; }
        if (code==FSP_OK && !cJSON_AddNumberToObject(data,"user_id",(double)uid)) code=FSP_IO_ERROR;
        if (code==FSP_OK && !strcmp(req->op,"LOGIN")) {
            char sid[17]; snprintf(sid,sizeof sid,"%016llx",(unsigned long long)s->sid);
            if (!cJSON_AddStringToObject(data,"username",s->username) || !cJSON_AddStringToObject(data,"session_id",sid) ||
                !cJSON_AddStringToObject(data,"cwd",s->cwd.path)) { code=FSP_IO_ERROR; session_release(s); }
        }
    }
    if (code!=FSP_OK) {
        cJSON_Delete(data);
        if (!strcmp(req->op,"LOGIN") && s->state==IDLE) session_release(s);
    } else out->data=data;
    return out->code=code;
}
