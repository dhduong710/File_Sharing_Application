#include "dispatch.h"
#include "auth.h"
#include "ops.h"
#include "path.h"
#include "frame.h"
#include "fsp_context.h"
#include "internal.h"
#include "transfer.h"
#include "acl.h"
#include "audit.h"
#include "search.h"
#include "assets.h"
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

static cJSON *commands;
FspCode dispatch_init(void) {
    commands=cJSON_Parse(fsp_commands_json);
    return commands ? FSP_OK : FSP_IO_ERROR;
}
void dispatch_destroy(void) { cJSON_Delete(commands); commands=NULL; }
static int key_compare(const void *a, const void *b) {
    return strcmp(*(const char *const *)a,*(const char *const *)b);
}
static bool unique_keys(const cJSON *node) {
    const cJSON *child;
    if (cJSON_IsObject(node)) {
        size_t n=(size_t)cJSON_GetArraySize(node), i=0;
        const char **keys=calloc(n ? n : 1,sizeof *keys);
        if (!keys) return false;
        cJSON_ArrayForEach(child,node) keys[i++]=child->string;
        qsort(keys,n,sizeof *keys,key_compare);
        for (i=1;i<n;++i) if (!strcmp(keys[i-1],keys[i])) { free(keys); return false; }
        free(keys);
    }
    cJSON_ArrayForEach(child,node) if (!unique_keys(child)) return false;
    return true;
}
FspCode request_parse(const Frame *f, cJSON **root, Request *out) {
    *root=NULL; memset(out,0,sizeof *out);
    if (f->kind!=FSP_CONTROL) return FSP_BAD_FRAME;
    if (!strict_json(f->payload,f->len)) return FSP_BAD_JSON;
    /* cJSON's global parse-error pointer is not thread safe; serialize parsing. */
    static pthread_mutex_t parse_lock=PTHREAD_MUTEX_INITIALIZER;
    pthread_mutex_lock(&parse_lock);
    cJSON *tree=cJSON_ParseWithLength((const char *)f->payload,f->len);
    pthread_mutex_unlock(&parse_lock);
    if (!tree || !cJSON_IsObject(tree) || !unique_keys(tree)) { cJSON_Delete(tree); return FSP_BAD_JSON; }
    const cJSON *rid=cJSON_GetObjectItemCaseSensitive(tree,"rid");
    if (!cJSON_IsNumber(rid) || rid->valuedouble<1 || rid->valuedouble>FSP_RID_MAX) {
        cJSON_Delete(tree); return FSP_BAD_JSON;
    }
    out->rid=(uint32_t)rid->valuedouble;
    const cJSON *op=cJSON_GetObjectItemCaseSensitive(tree,"op");
    const cJSON *args=cJSON_GetObjectItemCaseSensitive(tree,"args");
    bool valid_op=cJSON_IsString(op) && strlen(op->valuestring)>0 && strlen(op->valuestring)<sizeof out->op;
    if (valid_op) {
        for (const char *p=op->valuestring;*p;++p) if (!(*p>='A' && *p<='Z') && *p!='_') valid_op=false;
    }
    if (valid_op) strcpy(out->op,op->valuestring);
    if (cJSON_IsObject(args)) out->args=args;
    out->envelope_valid=valid_op && out->args && cJSON_GetArraySize(tree)==3;
    *root=tree; return FSP_OK;
}
FspCode dispatch(Session *s, Db *db, const Request *req, Reply *out) {
    memset(out,0,sizeof *out); FspCode code=FSP_OK;
    if (req->rid<=s->last_rid) { s->state=CLOSED; return out->code=FSP_BAD_JSON; }
    s->last_rid=req->rid;
    if (s->state!=IDLE && s->state!=UNAUTHENTICATED && s->state!=RECEIVING) {
        s->state=CLOSED; return out->code=FSP_INVALID_STATE;
    }
    const cJSON *schema=cJSON_GetObjectItemCaseSensitive(commands,req->op);
    if (!req->envelope_valid) code=FSP_INVALID_REQUEST;
    else if (!schema) code=FSP_UNKNOWN_OP;
    else if (s->state==UNAUTHENTICATED && strcmp(req->op,"LOGIN") && strcmp(req->op,"REGISTER") && strcmp(req->op,"PING")) code=FSP_AUTH_REQUIRED;
    else if (s->state==IDLE && (!strcmp(req->op,"LOGIN") || !strcmp(req->op,"REGISTER"))) code=FSP_ALREADY_AUTHENTICATED;
    else if (s->state==IDLE && (!strcmp(req->op,"UPLOAD_COMMIT") || !strcmp(req->op,"TRANSFER_ABORT"))) code=FSP_INVALID_STATE;
    else if (!schema_matches(req->args,cJSON_GetObjectItemCaseSensitive(schema,"args"))) code=FSP_INVALID_REQUEST;
    if (s->state==RECEIVING && (code!=FSP_OK || (strcmp(req->op,"UPLOAD_COMMIT") && strcmp(req->op,"TRANSFER_ABORT")))) { s->state=CLOSED; return out->code=FSP_INVALID_STATE; }
    if (code!=FSP_OK) return out->code=code;
    if (s->state==IDLE) {
        namespace_lock(); code=cwd_validate(db,s); namespace_unlock();
        if (code!=FSP_OK) { s->state=CLOSED; return out->code=code; }
    }
    if (!strcmp(req->op,"PING")) {
        out->data=cJSON_CreateObject(); code=out->data?FSP_OK:FSP_IO_ERROR;
    } else if (!strcmp(req->op,"REGISTER") || !strcmp(req->op,"LOGIN") || !strcmp(req->op,"LOGOUT")) code=auth_handle(s,db,req,out);
    else if (!strcmp(req->op,"MKDIR") || !strcmp(req->op,"LIST") || !strcmp(req->op,"PWD") || !strcmp(req->op,"CD") || !strcmp(req->op,"STAT")) code=ops_handle(s,db,req,out);
    else if (!strncmp(req->op,"UPLOAD_",7) || !strcmp(req->op,"DOWNLOAD_INIT") || !strcmp(req->op,"TRANSFER_ABORT")) code=transfer_handle(s,db,req,out);
    else if (!strncmp(req->op,"ACL_",4)) code=acl_handle(s,db,req,out);
    else if (!strcmp(req->op,"LOG_LIST")) code=audit_handle(s,db,req,out);
    else if (!strcmp(req->op,"SEARCH")) code=search_handle(s,db,req,out);
    else code=mutation_handle(s,db,req,out);
    if (code!=FSP_OK) { cJSON_Delete(out->data); out->data=NULL; }
    return out->code=code;
}
IoResult reply_send(int fd, uint32_t rid, const Reply *reply) {
    cJSON *root=cJSON_CreateObject();
    if (!root) return IO_FAIL;
    bool ok=cJSON_AddNumberToObject(root,"rid",rid)!=NULL;
    if (reply->code==FSP_OK) {
        cJSON *data=reply->data?cJSON_Duplicate(reply->data,true):NULL;
        ok=ok && cJSON_AddStringToObject(root,"status","OK") && data;
        if (ok) { ok=cJSON_AddItemToObject(root,"data",data); if (!ok) cJSON_Delete(data); }
        else cJSON_Delete(data);
    } else {
        ok=ok && cJSON_AddStringToObject(root,"status","ERROR") &&
           cJSON_AddStringToObject(root,"code",fsp_code_name(reply->code)) &&
           cJSON_AddStringToObject(root,"message",fsp_code_name(reply->code));
    }
    char *json=ok?cJSON_PrintUnformatted(root):NULL;
    IoResult result=IO_FAIL;
    if (json) {
        Frame frame={FSP_CONTROL,(uint32_t)strlen(json),(uint8_t *)json};
        result=frame_write(fd,&frame); cJSON_free(json);
    }
    cJSON_Delete(root); return result;
}
void reply_free(Reply *reply) { cJSON_Delete(reply->data); memset(reply,0,sizeof *reply); }
