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

#include <string.h>
FspCode audit_list(Db *db,uint64_t uid,uint64_t cursor,uint32_t limit,cJSON **out) {
    *out=NULL;
    cJSON *data=cJSON_CreateObject(),*entries=data?cJSON_AddArrayToObject(data,"entries"):NULL;
    if (!entries) { cJSON_Delete(data); return FSP_IO_ERROR; }
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"SELECT id,ts_utc,op,path,outcome,code,bytes FROM activity_log WHERE user_id=? ORDER BY id LIMIT ? OFFSET ?",&q);
    if (code==FSP_OK) { sqlite3_bind_int64(q,1,(sqlite3_int64)uid); sqlite3_bind_int(q,2,(int)limit+1); sqlite3_bind_int64(q,3,(sqlite3_int64)cursor); }
    unsigned count=0; size_t bytes=128; bool more=false; int rc=SQLITE_DONE;
    while (code==FSP_OK && (rc=sqlite3_step(q))==SQLITE_ROW) {
        if (count==limit) { more=true; break; }
        cJSON *item=cJSON_CreateObject(); if (!item) { code=FSP_IO_ERROR; break; }
        bool ok=cJSON_AddNumberToObject(item,"id",(double)sqlite3_column_int64(q,0))!=NULL;
        const char *names[]={"ts_utc","op","path","outcome","code"};
        for (int i=1;i<=5;++i) {
            const char *text=(const char *)sqlite3_column_text(q,i);
            ok=ok && (text?cJSON_AddStringToObject(item,names[i-1],text):cJSON_AddNullToObject(item,names[i-1]));
        }
        ok=ok && (sqlite3_column_type(q,6)==SQLITE_NULL?cJSON_AddNullToObject(item,"bytes"):cJSON_AddNumberToObject(item,"bytes",(double)sqlite3_column_int64(q,6)));
        char *serialized=ok?cJSON_PrintUnformatted(item):NULL;
        if (!serialized) { cJSON_Delete(item); code=FSP_IO_ERROR; break; }
        bytes+=strlen(serialized)+1; cJSON_free(serialized);
        if (bytes>FSP_CONTROL_MAX-256) { cJSON_Delete(item); more=true; break; }
        if (!cJSON_AddItemToArray(entries,item)) { cJSON_Delete(item); code=FSP_IO_ERROR; break; }
        ++count;
    }
    if (code==FSP_OK && !more) code=sql_code(rc);
    sqlite3_finalize(q);
    if (code==FSP_OK && !(more?cJSON_AddNumberToObject(data,"next_cursor",(double)(cursor+count)):cJSON_AddNullToObject(data,"next_cursor"))) code=FSP_IO_ERROR;
    if (code!=FSP_OK) cJSON_Delete(data); else *out=data;
    return code;
}
FspCode audit_handle(Session *s,Db *db,const Request *req,Reply *out) {
    const cJSON *c=cJSON_GetObjectItemCaseSensitive(req->args,"cursor"),*l=cJSON_GetObjectItemCaseSensitive(req->args,"limit");
    return audit_list(db,s->uid,c?(uint64_t)c->valuedouble:0,l?(uint32_t)l->valuedouble:FSP_PAGE_DEFAULT,&out->data);
}
