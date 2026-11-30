#include "audit.h"
#include "db.h"
#include "internal.h"
#include <stdio.h>

FspCode audit_write(Db *db,const AuditEvent *event) {
    FspCode code=db_begin(db); sqlite3_stmt *q=NULL;
    if (code==FSP_OK) code=sql_prepare(db,"INSERT INTO activity_log(ts_utc,session_id,user_id,op,path,outcome,code,bytes) VALUES(?,?,?,?,?,?,?,?)",&q);
    if (code==FSP_OK) {
        char now[21],sid[17]; utc_now(now); snprintf(sid,sizeof sid,"%016llx",(unsigned long long)event->sid);
        sqlite3_bind_text(q,1,now,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,2,sid,-1,SQLITE_TRANSIENT);
        if (event->uid) sqlite3_bind_int64(q,3,(sqlite3_int64)event->uid); else sqlite3_bind_null(q,3);
        sqlite3_bind_text(q,4,event->op,-1,SQLITE_TRANSIENT);
        if (event->path) sqlite3_bind_text(q,5,event->path,-1,SQLITE_TRANSIENT); else sqlite3_bind_null(q,5);
        sqlite3_bind_text(q,6,event->outcome,-1,SQLITE_TRANSIENT);
        if (event->code==FSP_OK) sqlite3_bind_null(q,7); else sqlite3_bind_text(q,7,fsp_code_name(event->code),-1,SQLITE_STATIC);
        if (event->has_bytes) sqlite3_bind_int64(q,8,(sqlite3_int64)event->bytes); else sqlite3_bind_null(q,8);
        code=sql_code(sqlite3_step(q));
    }
    sqlite3_finalize(q);
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) { db_rollback(db); fprintf(stderr,"audit: %s\n",fsp_code_name(code)); }
    return code;
}
