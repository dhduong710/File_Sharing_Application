#include "reservation.h"
#include "resource.h"
#include "internal.h"
#include <stdlib.h>
#include <string.h>

typedef struct Held { Reservation handle; MutationScope scope; struct Held *next; } Held;
static Held *held;
static uint64_t next_token=1;
FspCode reserve_mutation(Db *db,const MutationScope *scope,uint64_t sid,Reservation *out) {
    memset(out,0,sizeof *out);
    if (!sid || !scope->count || scope->count>3) return FSP_INVALID_REQUEST;
    for (size_t i=0;i<scope->count;++i) {
        Node node;
        FspCode code=node_by_id(db,scope->spans[i].anchor_id,&node); if (code!=FSP_OK) return code;
        if (scope->spans[i].mode!=LOCK_READ && scope->spans[i].mode!=LOCK_WRITE) return FSP_INVALID_REQUEST;
        for (Held *h=held;h;h=h->next) for (size_t j=0;j<h->scope.count;++j) {
            if (scope->spans[i].mode==LOCK_READ && h->scope.spans[j].mode==LOCK_READ) continue;
            bool a=false,b=false;
            code=node_is_ancestor(db,scope->spans[i].anchor_id,h->scope.spans[j].anchor_id,&a);
            if (code==FSP_OK) code=node_is_ancestor(db,h->scope.spans[j].anchor_id,scope->spans[i].anchor_id,&b);
            if (code!=FSP_OK) return code;
            if (a || b) return FSP_TRANSFER_CONFLICT;
        }
    }
    if (!next_token) return FSP_LIMIT_EXCEEDED;
    Held *h=calloc(1,sizeof *h); if (!h) return FSP_IO_ERROR;
    h->scope=*scope; h->handle=(Reservation){next_token++,sid}; h->next=held; held=h; *out=h->handle; return FSP_OK;
}
bool reservation_valid(const Reservation *r) {
    for (Held *h=held;h;h=h->next) if (h->handle.token==r->token && h->handle.sid==r->sid) return true;
    return false;
}
void reservation_release(Reservation *r) {
    Held **cursor=&held;
    while (*cursor) {
        Held *h=*cursor;
        if (h->handle.token==r->token && h->handle.sid==r->sid) { *cursor=h->next; free(h); break; }
        cursor=&h->next;
    }
    memset(r,0,sizeof *r);
}
FspCode pin_read(Db *db,const ResourceRef *r,uint64_t sid,Reservation *out) {
    MutationScope scope={.spans={{r->id,LOCK_READ}},.count=1};
    return reserve_mutation(db,&scope,sid,out);
}
FspCode reserve_upload(Db *db,const ResourceRef *parent,const char *name,uint64_t size,const char *sha256,uint64_t sid,UploadReservation *out) {
    memset(out,0,sizeof *out);
    if (parent->kind!=REF_REAL || parent->type!=RESOURCE_DIR || !valid_name(name) ||
        strlen(sha256)!=64 || strspn(sha256,"0123456789abcdef")!=64) return FSP_INVALID_REQUEST;
    if (size>FSP_FILE_MAX) return FSP_LIMIT_EXCEEDED;
    Node node; FspCode code=node_child(db,parent->id,name,&node);
    if (code==FSP_OK) return FSP_ALREADY_EXISTS;
    if (code!=FSP_NOT_FOUND) return code;
    MutationScope scope={.spans={{parent->id,LOCK_WRITE}},.count=1};
    code=reserve_mutation(db,&scope,sid,&out->handle);
    if (code==FSP_OK) { out->parent=*parent; strcpy(out->name,name); out->size=size; strcpy(out->sha256,sha256); }
    return code;
}
