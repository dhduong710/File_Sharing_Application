#include "transfer.h"
#include "resource.h"
#include "path.h"
#include "acl.h"
#include "reservation.h"
#include "frame.h"
#include "audit.h"
#include "fsp_context.h"
#include "internal.h"
#include <errno.h>
#include <openssl/evp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct TransferContext {
    uint64_t id,offset,size; uint32_t rid; int fd; bool upload,audited,aborted;
    EVP_MD_CTX *digest; char hash[65],stage[64],path[4097];
    ResourceRef ref; UploadReservation upload_res; Reservation pin;
};
static uint64_t next_id=1;
static uint64_t get64(const uint8_t *p) { uint64_t n=0; for(unsigned i=0;i<8;++i) n=(n<<8)|p[i]; return n; }
static void put64(uint8_t *p,uint64_t n) { for(unsigned i=8;i>0;--i) { p[i-1]=(uint8_t)n; n>>=8; } }
static bool finish_hash(EVP_MD_CTX *ctx,char out[65]) {
    unsigned char bytes[32]; unsigned len=0;
    if (EVP_DigestFinal_ex(ctx,bytes,&len)!=1 || len!=32) return false;
    for(unsigned i=0;i<32;++i) snprintf(out+2*i,3,"%02x",bytes[i]);
    return true;
}
static void transfer_audit(Session *s,Db *db,FspCode code,bool sent) {
    TransferContext *t=s->transfer; if (!t || t->audited) return;
    AuditEvent e={.sid=s->sid,.uid=s->uid,.op=t->aborted?"TRANSFER_ABORT":t->upload?"UPLOAD":"DOWNLOAD",.path=t->path,
        .outcome=code!=FSP_OK?"error":sent?"sent":"ok",.code=code,.has_bytes=true,.bytes=t->offset};
    (void)audit_write(db,&e); t->audited=true;
}
void transfer_record_failure(Session *s,Db *db,FspCode code) { transfer_audit(s,db,code==FSP_OK?FSP_IO_ERROR:code,false); }
void transfer_cleanup(Session *s,Db *db) {
    TransferContext *t=s->transfer; if (!t) return;
    transfer_audit(s,db,FSP_IO_ERROR,false);
    if (t->fd>=0) close(t->fd);
    EVP_MD_CTX_free(t->digest); staging_discard(db,t->stage);
    namespace_lock(); reservation_release(&t->upload_res.handle); reservation_release(&t->pin); namespace_unlock();
    free(t); s->transfer=NULL; if (s->state!=CLOSED) s->state=IDLE;
}
static FspCode check_rights(Session *s,Db *db) {
    TransferContext *t=s->transfer;
    namespace_lock();
    FspCode code=acl_check(db,s->uid,t->upload?&t->upload_res.parent:&t->ref,t->upload?NEED_WRITE:NEED_READ);
    if (code==FSP_OK && !reservation_valid(t->upload?&t->upload_res.handle:&t->pin)) code=FSP_TRANSFER_CONFLICT;
    namespace_unlock(); return code;
}
FspCode transfer_handle(Session *s,Db *db,const Request *req,Reply *out) {
    if (s->state==RECEIVING) {
        TransferContext *t=s->transfer;
        uint64_t id=(uint64_t)cJSON_GetObjectItemCaseSensitive(req->args,"transfer_id")->valuedouble;
        if (!t || id!=t->id) { s->state=CLOSED; return FSP_INVALID_STATE; }
        t->aborted=!strcmp(req->op,"TRANSFER_ABORT");
        FspCode code=FSP_OK; bool published=false;
        cJSON *data=cJSON_CreateObject(); if (!data) code=FSP_IO_ERROR;
        if (code==FSP_OK && !strcmp(req->op,"UPLOAD_COMMIT")) {
            VerifiedUpload v={.size=t->offset}; strcpy(v.staged_name,t->stage);
            if (t->offset!=t->size) code=FSP_SIZE_MISMATCH;
            else if (!finish_hash(t->digest,v.sha256)) code=FSP_IO_ERROR;
            else if (strcmp(v.sha256,t->hash)) code=FSP_CHECKSUM_MISMATCH;
            if (code==FSP_OK && fsync(t->fd)) code=errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR;
            if (close(t->fd) && code==FSP_OK) code=FSP_IO_ERROR;
            t->fd=-1;
            Entry entry;
            if (code==FSP_OK) { namespace_lock(); code=resource_publish(db,s,&t->upload_res,&v,&entry); namespace_unlock(); }
            if (code==FSP_OK) {
                published=true;
                cJSON *e=entry_to_json(&entry);
                if (!e || !cJSON_AddItemToObject(data,"entry",e)) { cJSON_Delete(e); code=FSP_IO_ERROR; }
                if (code==FSP_OK && !cJSON_AddStringToObject(data,"sha256",v.sha256)) code=FSP_IO_ERROR;
            }
        }
        /* After publication, a reply allocation failure is an unknown outcome
         * to the client. Close so it reconciles; never send a false ERROR. */
        if (published && code!=FSP_OK) s->state=CLOSED;
        transfer_audit(s,db,published?FSP_OK:code,false); transfer_cleanup(s,db);
        if (code!=FSP_OK) cJSON_Delete(data); else out->data=data;
        return code;
    }
    bool upload=!strcmp(req->op,"UPLOAD_INIT");
    TransferContext *t=calloc(1,sizeof *t); if (!t) return FSP_IO_ERROR;
    t->fd=-1; t->upload=upload; t->rid=req->rid;
    t->digest=EVP_MD_CTX_new();
    if (!t->digest || EVP_DigestInit_ex(t->digest,EVP_sha256(),NULL)!=1) { EVP_MD_CTX_free(t->digest); free(t); return FSP_IO_ERROR; }
    const char *path=cJSON_GetObjectItemCaseSensitive(req->args,"path")->valuestring;
    FspCode code; namespace_lock();
    if (next_id>FSP_JSON_MAX) code=FSP_LIMIT_EXCEEDED;
    else { t->id=next_id++; code=FSP_OK; }
    if (code==FSP_OK && upload) {
        ResourceRef parent; char name[256];
        t->size=(uint64_t)cJSON_GetObjectItemCaseSensitive(req->args,"size")->valuedouble;
        strcpy(t->hash,cJSON_GetObjectItemCaseSensitive(req->args,"sha256")->valuestring);
        code=resolve_parent(db,s,path,&parent,name);
        if (code==FSP_OK) code=acl_check(db,s->uid,&parent,NEED_WRITE);
        if (code==FSP_OK) code=path_append(parent.path,name,t->path);
        if (code==FSP_OK) code=resource_destination_limits(db,&parent,name,0,0);
        if (code==FSP_OK) code=reserve_upload(db,&parent,name,t->size,t->hash,s->sid,&t->upload_res);
    } else if (code==FSP_OK) {
        Entry e; Guard g=request_guard(req);
        code=resolve(db,s,path,&t->ref);
        if (code==FSP_OK) code=guard_check(&t->ref,&g);
        if (code==FSP_OK && (t->ref.kind!=REF_REAL || t->ref.type!=RESOURCE_FILE)) code=FSP_INVALID_PATH;
        if (code==FSP_OK) code=pin_read(db,&t->ref,s->sid,&t->pin);
        if (code==FSP_OK) code=resource_open_read(db,s,&t->ref,&t->fd,&e);
        if (code==FSP_OK) { t->size=e.size; strcpy(t->hash,e.sha256); strcpy(t->path,e.path); }
    }
    namespace_unlock();
    if (code==FSP_OK && upload) code=staging_create(db,t->size,t->stage,&t->fd);
    s->transfer=t;
    cJSON *data=NULL;
    if (code==FSP_OK) {
        data=cJSON_CreateObject();
        if (!data || !cJSON_AddNumberToObject(data,"transfer_id",(double)t->id) ||
            !cJSON_AddNumberToObject(data,"offset",0) || !cJSON_AddNumberToObject(data,"chunk_size",FSP_CHUNK_MAX)) code=FSP_IO_ERROR;
        if (code==FSP_OK && !upload && (!cJSON_AddNumberToObject(data,"size",(double)t->size) || !cJSON_AddStringToObject(data,"sha256",t->hash))) code=FSP_IO_ERROR;
    }
    if (code!=FSP_OK) { t->audited=true; transfer_cleanup(s,db); cJSON_Delete(data); return code; }
    s->state=upload?RECEIVING:SENDING; out->data=data; return FSP_OK;
}
FspCode transfer_data(Session *s,Db *db,const Frame *f) {
    TransferContext *t=s->transfer;
    if (s->state!=RECEIVING || !t || f->kind!=FSP_DATA || f->len<=16) return FSP_INVALID_STATE;
    if (get64(f->payload)!=t->id) return FSP_INVALID_STATE;
    if (get64(f->payload+8)!=t->offset) return FSP_OFFSET_MISMATCH;
    size_t len=f->len-16;
    if (len>t->size-t->offset) return FSP_SIZE_MISMATCH;
    FspCode code=check_rights(s,db); if (code!=FSP_OK) return code;
    size_t done=0;
    while (done<len) {
        ssize_t n=write(t->fd,f->payload+16+done,len-done);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) return errno==ENOSPC?FSP_NO_SPACE:FSP_IO_ERROR;
        done+=(size_t)n;
    }
    if (EVP_DigestUpdate(t->digest,f->payload+16,len)!=1) return FSP_IO_ERROR;
    t->offset+=len; return FSP_OK;
}
IoResult transfer_stream_download(Session *s,Db *db) {
    TransferContext *t=s->transfer; if (!t || t->upload) return IO_FAIL;
    unsigned char payload[FSP_DATA_MAX]; FspCode code=FSP_OK; IoResult io=IO_OK;
    while (t->offset<t->size) {
        code=check_rights(s,db); if (code!=FSP_OK) break;
        size_t count=t->size-t->offset>FSP_CHUNK_MAX?FSP_CHUNK_MAX:(size_t)(t->size-t->offset);
        ssize_t n=read(t->fd,payload+16,count);
        if (n<0 && errno==EINTR) continue;
        if (n<=0 || EVP_DigestUpdate(t->digest,payload+16,(size_t)n)!=1) { code=FSP_IO_ERROR; break; }
        put64(payload,t->id); put64(payload+8,t->offset);
        Frame f={FSP_DATA,(uint32_t)n+16,payload}; io=frame_write(s->fd,&f);
        if (io!=IO_OK) { code=FSP_IO_ERROR; break; }
        t->offset+=(uint64_t)n;
    }
    char hash[65];
    if (code==FSP_OK) code=check_rights(s,db);
    if (code==FSP_OK && (!finish_hash(t->digest,hash) || strcmp(hash,t->hash))) code=FSP_CHECKSUM_MISMATCH;
    if (code==FSP_OK) {
        char json[300]; int n=snprintf(json,sizeof json,"{\"rid\":%u,\"op\":\"TRANSFER_DONE\",\"data\":{\"transfer_id\":%llu,\"size\":%llu,\"sha256\":\"%s\"}}",t->rid,(unsigned long long)t->id,(unsigned long long)t->size,t->hash);
        Frame f={FSP_CONTROL,(uint32_t)n,(uint8_t *)json}; io=frame_write(s->fd,&f);
        if (io!=IO_OK) code=FSP_IO_ERROR;
    }
    transfer_audit(s,db,code,code==FSP_OK);
    if (code!=FSP_OK) s->state=CLOSED;
    transfer_cleanup(s,db); return code==FSP_OK?IO_OK:IO_FAIL;
}
