#include "audit.h"
#include "db.h"
#include <stdio.h>
#include <string.h>

static FspCode sql_code(int rc) {
    switch(rc&255) { case SQLITE_BUSY: case SQLITE_LOCKED: return FSP_SERVER_BUSY; case SQLITE_FULL: return FSP_NO_SPACE; default: return FSP_IO_ERROR; }
}
static const char *safe_op(const char *op) {
    static const char *const allowed[]={"REGISTER","LOGIN","LOGOUT","PING","PWD","CD","LIST","MKDIR","STAT","RENAME","MOVE","COPY","DELETE","SEARCH","ACL_GET","ACL_SET","UPLOAD_INIT","UPLOAD_COMMIT","DOWNLOAD_INIT","TRANSFER_ABORT","TRANSFER_DONE","DISCONNECT","BAD_FRAME","BAD_JSON"};
    if(op) for(size_t i=0;i<sizeof(allowed)/sizeof(*allowed);++i) if(!strcmp(op,allowed[i])) return allowed[i];
    return "UNKNOWN";
}
static const char *safe_path(const AuditEvent *e,const char *op) {
    if(!e->uid || !e->path || !strcmp(op,"LOGIN") || !strcmp(op,"REGISTER") || !strcmp(op,"UNKNOWN") || !strcmp(op,"LOGOUT") || !strcmp(op,"PING") || !strcmp(op,"BAD_JSON") || !strcmp(op,"BAD_FRAME")) return NULL;
    if(strlen(e->path)>FSP_PATH_MAX) return NULL;
    for(const unsigned char *p=(const unsigned char *)e->path;*p;++p) if(*p<32 || *p==127) return NULL;
    return e->path; /* Caller provides a sanitized logical path, never raw arguments. */
}
FspCode audit_write(Db *db,const AuditEvent *e) {
    const char *op=safe_op(e->op),*path=safe_path(e,op);
    const char *outcome=e->outcome;
    if(e->op && !strcmp(e->op,"LOG_LIST")) return FSP_OK;
    if(!outcome || (strcmp(outcome,"ok") && strcmp(outcome,"error") && strcmp(outcome,"sent")) || !e->sid || (e->has_bytes && e->bytes>FSP_JSON_MAX)) return FSP_INVALID_REQUEST;
    FspCode code=db_begin(db);
    if(code!=FSP_OK) goto error;
    sqlite3_stmt *st=NULL; char sid[17];
    snprintf(sid,sizeof(sid),"%016llx",(unsigned long long)e->sid);
    int rc=sqlite3_prepare_v2(db_sql(db),"INSERT INTO activity_log(ts_utc,session_id,user_id,op,path,outcome,code,bytes) VALUES(strftime('%Y-%m-%dT%H:%M:%SZ','now'),?,?,?,?,?,?,?)",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_text(st,1,sid,-1,SQLITE_TRANSIENT);
    uint64_t uid=e->uid;
    if(!strcmp(outcome,"error") && (!strcmp(op,"LOGIN")||!strcmp(op,"REGISTER"))) uid=0;
    if(rc==SQLITE_OK) rc=uid?sqlite3_bind_int64(st,2,(sqlite3_int64)uid):sqlite3_bind_null(st,2);
    if(rc==SQLITE_OK) rc=sqlite3_bind_text(st,3,op,-1,SQLITE_STATIC);
    if(rc==SQLITE_OK) rc=path?sqlite3_bind_text(st,4,path,-1,SQLITE_TRANSIENT):sqlite3_bind_null(st,4);
    if(rc==SQLITE_OK) rc=sqlite3_bind_text(st,5,outcome,-1,SQLITE_TRANSIENT);
    if(rc==SQLITE_OK) rc=e->code==FSP_OK?sqlite3_bind_null(st,6):sqlite3_bind_text(st,6,fsp_code_name(e->code),-1,SQLITE_STATIC);
    if(rc==SQLITE_OK) rc=e->has_bytes?sqlite3_bind_int64(st,7,(sqlite3_int64)e->bytes):sqlite3_bind_null(st,7);
    if(rc==SQLITE_OK) rc=sqlite3_step(st);
    sqlite3_finalize(st);
    code=rc==SQLITE_DONE?db_commit(db):sql_code(rc);
    if(code==FSP_OK) return code;
    db_rollback(db);
error: fprintf(stderr,"Audit write failed: %s\n",fsp_code_name(code)); return code;
}
static bool nullable_text(cJSON *obj,const char *key,sqlite3_stmt *st,int col) {
    return sqlite3_column_type(st,col)==SQLITE_NULL?cJSON_AddNullToObject(obj,key)!=NULL:cJSON_AddStringToObject(obj,key,(const char *)sqlite3_column_text(st,col))!=NULL;
}
FspCode audit_list(Db *db,uint64_t uid,uint64_t cursor,uint32_t limit,cJSON **out) {
    *out=NULL;
    if(!uid) return FSP_AUTH_REQUIRED;
    if(!limit || limit>FSP_PAGE_MAX || cursor>FSP_JSON_MAX) return FSP_INVALID_REQUEST;
    cJSON *data=cJSON_CreateObject();
    if(!data) return FSP_IO_ERROR;
    cJSON *entries=cJSON_AddArrayToObject(data,"entries");
    if(!entries) { cJSON_Delete(data); return FSP_IO_ERROR; }
    sqlite3_stmt *st=NULL;
    int rc=sqlite3_prepare_v2(db_sql(db),"SELECT id,ts_utc,op,path,outcome,code,bytes FROM activity_log WHERE user_id=? ORDER BY id LIMIT ? OFFSET ?",-1,&st,NULL);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,1,(sqlite3_int64)uid);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int(st,2,(int)limit+1);
    if(rc==SQLITE_OK) rc=sqlite3_bind_int64(st,3,(sqlite3_int64)cursor);
    uint32_t count=0; bool more=false; size_t budget=0;
    if(rc==SQLITE_OK) while((rc=sqlite3_step(st))==SQLITE_ROW) {
        if(count==limit) { more=true; break; }
        cJSON *row=cJSON_CreateObject();
        if(!row || !cJSON_AddNumberToObject(row,"id",(double)sqlite3_column_int64(st,0)) || !nullable_text(row,"ts_utc",st,1) || !nullable_text(row,"op",st,2) || !nullable_text(row,"path",st,3) || !nullable_text(row,"outcome",st,4) || !nullable_text(row,"code",st,5) || !(sqlite3_column_type(st,6)==SQLITE_NULL?cJSON_AddNullToObject(row,"bytes"):cJSON_AddNumberToObject(row,"bytes",(double)sqlite3_column_int64(st,6)))) { cJSON_Delete(row); rc=SQLITE_NOMEM; break; }
        char *encoded=cJSON_PrintUnformatted(row);
        if(!encoded) { cJSON_Delete(row); rc=SQLITE_NOMEM; break; }
        size_t n=strlen(encoded)+1; cJSON_free(encoded);
        if(budget+n>FSP_CONTROL_MAX-256) { cJSON_Delete(row); more=true; break; }
        if(!cJSON_AddItemToArray(entries,row)) { cJSON_Delete(row); rc=SQLITE_NOMEM; break; }
        budget+=n; ++count;
    }
    sqlite3_finalize(st);
    if(rc!=SQLITE_DONE && !(rc==SQLITE_ROW && more)) { cJSON_Delete(data); return sql_code(rc); }
    if((more && (!count || cursor>FSP_JSON_MAX-count)) || !(more?cJSON_AddNumberToObject(data,"next_cursor",(double)(cursor+count)):cJSON_AddNullToObject(data,"next_cursor"))) { cJSON_Delete(data); return FSP_IO_ERROR; }
    *out=data; return FSP_OK;
}
FspCode audit_handle(Session *s,Db *db,const Request *req,Reply *out) {
    out->data=NULL;
    if(strcmp(req->op,"LOG_LIST")) return out->code=FSP_UNKNOWN_OP;
    const cJSON *cursor=cJSON_GetObjectItemCaseSensitive(req->args,"cursor"),*limit=cJSON_GetObjectItemCaseSensitive(req->args,"limit");
    return out->code=audit_list(db,s->uid,cursor?(uint64_t)cJSON_GetNumberValue(cursor):0,limit?(uint32_t)cJSON_GetNumberValue(limit):FSP_PAGE_DEFAULT,&out->data);
}
