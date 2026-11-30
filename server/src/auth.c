#include "auth.h"
#include "session.h"
#include "db.h"
#include "internal.h"
#include "resource.h"
#include "fsp_context.h"
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/crypto.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

static bool valid_user(const char *s) {
    if (!s || strlen(s) < 3 || strlen(s) > FSP_USER_MAX) return false;
    for (; *s; ++s) if (!(*s >= 'a' && *s <= 'z') && !(*s >= '0' && *s <= '9') && *s != '_') return false;
    return true;
}
static bool valid_password(const char *s) {
    if (!s) return false;
    size_t n = strlen(s);
    return n >= 8 && n <= FSP_PASSWORD_MAX && valid_utf8((const unsigned char *)s, n);
}
static bool derive(const char *pw, const unsigned char *salt, int iterations, unsigned char *hash) {
    return PKCS5_PBKDF2_HMAC(pw, (int)strlen(pw), salt, 16, iterations, EVP_sha256(), 32, hash) == 1;
}
FspCode auth_register(Db *db, const char *user, const char *pw, uint64_t *uid) {
    *uid = 0;
    if (!valid_user(user) || !valid_password(pw)) return FSP_INVALID_REQUEST;
    unsigned char salt[16], hash[32] = {0};
    FspCode code = FSP_IO_ERROR;
    if (RAND_bytes(salt, sizeof(salt)) != 1 || !derive(pw, salt, FSP_KDF_ITERATIONS, hash)) goto clean;
    namespace_lock();
    code = db_begin(db);
    if (code != FSP_OK) goto unlock;
    sqlite3_stmt *stmt = NULL;
    sqlite3 *sql = db_sql(db);
    int rc = sqlite3_prepare_v2(sql, "INSERT INTO users(username,salt,password_hash,kdf_iterations,created_at) VALUES(?,?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'))", -1, &stmt, NULL);
    if (rc == SQLITE_OK) rc = sqlite3_bind_text(stmt,1,user,-1,SQLITE_TRANSIENT);
    if (rc == SQLITE_OK) rc = sqlite3_bind_blob(stmt,2,salt,16,SQLITE_TRANSIENT);
    if (rc == SQLITE_OK) rc = sqlite3_bind_blob(stmt,3,hash,32,SQLITE_TRANSIENT);
    if (rc == SQLITE_OK) rc = sqlite3_bind_int(stmt,4,FSP_KDF_ITERATIONS);
    if (rc == SQLITE_OK) rc = sqlite3_step(stmt);
    int ext = sqlite3_extended_errcode(sql);
    sqlite3_finalize(stmt);
    if (rc != SQLITE_DONE) {
        code = ext == SQLITE_CONSTRAINT_UNIQUE ? FSP_ALREADY_EXISTS : (rc & 255) == SQLITE_CONSTRAINT ? FSP_IO_ERROR : sql_code(rc);
        goto rollback;
    }
    uint64_t id = (uint64_t)sqlite3_last_insert_rowid(sql);
    code = resource_create_root(db,id);
    if (code != FSP_OK) goto rollback;
    code = db_commit(db);
    if (code != FSP_OK) goto rollback;
    *uid = id;
    goto unlock;
rollback:
    db_rollback(db);
unlock:
    namespace_unlock();
clean:
    OPENSSL_cleanse(hash,sizeof(hash));
    OPENSSL_cleanse(salt,sizeof(salt));
    return code;
}
FspCode auth_login(Db *db, Session *s, const char *user, const char *pw) {
    if (s->uid || s->state != UNAUTHENTICATED) return FSP_ALREADY_AUTHENTICATED;
    if (!valid_user(user) || !valid_password(pw)) return FSP_INVALID_REQUEST;
    unsigned char salt[16] = {0}, expected[32] = {0}, hash[32] = {0};
    uint64_t uid = 0;
    int iterations = FSP_KDF_ITERATIONS;
    sqlite3_stmt *stmt = NULL;
    FspCode code = FSP_IO_ERROR;
    int rc = sqlite3_prepare_v2(db_sql(db), "SELECT id,salt,password_hash,kdf_iterations FROM users WHERE username=?", -1,&stmt,NULL);
    if (rc == SQLITE_OK) rc = sqlite3_bind_text(stmt,1,user,-1,SQLITE_TRANSIENT);
    if (rc == SQLITE_OK) rc = sqlite3_step(stmt);
    if (rc == SQLITE_ROW) {
        sqlite3_int64 k = sqlite3_column_int64(stmt,3);
        if (sqlite3_column_bytes(stmt,1)!=16 || sqlite3_column_bytes(stmt,2)!=32 || k<=0 || k>INT_MAX) goto done;
        uid = (uint64_t)sqlite3_column_int64(stmt,0);
        memcpy(salt,sqlite3_column_blob(stmt,1),16);
        memcpy(expected,sqlite3_column_blob(stmt,2),32);
        iterations = (int)k;
    } else if (rc != SQLITE_DONE) { code=sql_code(rc); goto done; }
    sqlite3_finalize(stmt); stmt=NULL;
    if (!derive(pw,salt,iterations,hash)) goto done;
    int mismatch = CRYPTO_memcmp(hash,expected,32);
    if (!uid || mismatch) { code=FSP_AUTH_FAILED; goto done; }
    Node root = {0};
    namespace_lock();
    code = node_root(db,uid,&root);
    namespace_unlock();
    if (code != FSP_OK) goto done;
    if (root.owner_id != uid || root.parent_id || root.type != RESOURCE_DIR) { code=FSP_IO_ERROR; goto done; }
    ResourceRef cwd;
    code = ref_from_node(&root,"/",0,&cwd);
    if (code != FSP_OK) goto done;
    code = session_claim(s,uid,user);
    if (code == FSP_OK) { s->cwd=cwd; s->state=IDLE; }
done:
    sqlite3_finalize(stmt);
    OPENSSL_cleanse(salt,sizeof(salt)); OPENSSL_cleanse(expected,sizeof(expected)); OPENSSL_cleanse(hash,sizeof(hash));
    return code;
}
FspCode auth_handle(Session *s, Db *db, const Request *req, Reply *out) {
    out->data=NULL;
    FspCode code=FSP_UNKNOWN_OP;
    cJSON *data=cJSON_CreateObject();
    if (!data) return out->code=FSP_IO_ERROR;
    const char *user=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(req->args,"username"));
    const char *pw=cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(req->args,"password"));
    if (!strcmp(req->op,"REGISTER")) {
        uint64_t uid=0;
        if (s->uid || s->state!=UNAUTHENTICATED) code=FSP_ALREADY_AUTHENTICATED;
        else {
            cJSON *id=cJSON_AddNumberToObject(data,"user_id",0);
            code=id ? auth_register(db,user,pw,&uid) : FSP_IO_ERROR;
            if (code==FSP_OK) cJSON_SetNumberValue(id,(double)uid);
        }
    } else if (!strcmp(req->op,"LOGIN")) {
        char sid[17];
        snprintf(sid,sizeof(sid),"%016llx",(unsigned long long)s->sid);
        cJSON *id=cJSON_AddNumberToObject(data,"user_id",0);
        if (!id || !user || !cJSON_AddStringToObject(data,"username",user) || !cJSON_AddStringToObject(data,"session_id",sid) || !cJSON_AddStringToObject(data,"cwd","/")) code=user?FSP_IO_ERROR:FSP_INVALID_REQUEST;
        else {
            code=auth_login(db,s,user,pw);
            if (code==FSP_OK) cJSON_SetNumberValue(id,(double)s->uid);
        }
    } else if (!strcmp(req->op,"LOGOUT")) {
        code=s->uid && s->state==IDLE ? FSP_OK : FSP_AUTH_REQUIRED;
        if (code==FSP_OK) s->state=CLOSED;
    }
    if (code==FSP_OK) out->data=data; else cJSON_Delete(data);
    return out->code=code;
}
