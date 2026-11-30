#include "search.h"
#include "internal.h"
#include "resource.h"
#include "path.h"
#include "fsp_context.h"
#include <stdlib.h>
#include <string.h>

typedef struct { Entry *items; size_t count,capacity,visited; uint64_t bytes; const char *query; } Results;
static unsigned char fold(unsigned char c) { return c>='A' && c<='Z'?(unsigned char)(c+32):c; }
static bool contains(const char *name,const char *query) {
    for (const unsigned char *p=(const unsigned char *)name;*p;++p) {
        const unsigned char *a=p,*b=(const unsigned char *)query;
        while (*a && *b && fold(*a)==fold(*b)) { ++a; ++b; }
        if (!*b) return true;
    }
    return false;
}
static FspCode walk(Db *db,Session *s,const ResourceRef *ref,unsigned depth,Results *r) {
    if (++r->visited>FSP_NODE_MAX || depth>FSP_DEPTH_MAX) return FSP_LIMIT_EXCEEDED;
    Entry entry; FspCode code=resource_stat(db,s,ref,&entry);
    if (code==FSP_ACCESS_DENIED || code==FSP_NOT_FOUND) return FSP_OK;
    if (code!=FSP_OK) return code;
    r->bytes+=entry.size; if (r->bytes>FSP_TREE_MAX) return FSP_LIMIT_EXCEEDED;
    if (entry.type==RESOURCE_FILE) {
        if (!contains(entry.name,r->query)) return FSP_OK;
        if (r->count==r->capacity) {
            size_t cap=r->capacity?r->capacity*2:16;
            Entry *items=realloc(r->items,cap*sizeof *items); if (!items) return FSP_IO_ERROR;
            r->items=items; r->capacity=cap;
        }
        r->items[r->count++]=entry; return FSP_OK;
    }
    uint64_t cursor=0;
    do {
        cJSON *args=cJSON_CreateObject(),*data=cJSON_CreateObject();
        if (!args || !data || !cJSON_AddNumberToObject(args,"cursor",(double)cursor) || !cJSON_AddNumberToObject(args,"limit",FSP_PAGE_MAX)) { cJSON_Delete(args); cJSON_Delete(data); return FSP_IO_ERROR; }
        Request req={.args=args}; code=list_directory(db,s,&req,ref,data); cJSON_Delete(args);
        if (code==FSP_OK) {
            cJSON *item=NULL;
            cJSON_ArrayForEach(item,cJSON_GetObjectItemCaseSensitive(data,"entries")) {
                ResourceRef child;
                code=resolve(db,s,cJSON_GetObjectItemCaseSensitive(item,"path")->valuestring,&child);
                if (code==FSP_OK) code=walk(db,s,&child,depth+1,r);
                if (code!=FSP_OK) break;
            }
        }
        const cJSON *next=cJSON_GetObjectItemCaseSensitive(data,"next_cursor");
        cursor=cJSON_IsNumber(next)?(uint64_t)next->valuedouble:0;
        cJSON_Delete(data);
    } while (code==FSP_OK && cursor);
    return code;
}
static int by_id(const void *a,const void *b) {
    const Entry *x=a,*y=b;
    return x->id<y->id?-1:x->id>y->id?1:strcmp(x->path,y->path);
}
static int by_path(const void *a,const void *b) {
    const Entry *x=a,*y=b; int cmp=strcmp(x->path,y->path); return cmp?cmp:x->id<y->id?-1:x->id>y->id;
}
FspCode search_handle(Session *s,Db *db,const Request *req,Reply *out) {
    Results results={.query=cJSON_GetObjectItemCaseSensitive(req->args,"query")->valuestring};
    ResourceRef base; namespace_lock();
    FspCode code=resolve(db,s,cJSON_GetObjectItemCaseSensitive(req->args,"base_path")->valuestring,&base);
    if (code==FSP_OK && base.type!=RESOURCE_DIR) code=FSP_INVALID_PATH;
    if (code==FSP_OK) code=walk(db,s,&base,0,&results);
    namespace_unlock();
    if (code!=FSP_OK) { free(results.items); return code; }
    if (results.count) qsort(results.items,results.count,sizeof(Entry),by_id);
    size_t count=0;
    for (size_t i=0;i<results.count;++i) if (!count || results.items[i].id!=results.items[count-1].id) results.items[count++]=results.items[i];
    if (count) qsort(results.items,count,sizeof(Entry),by_path);
    const cJSON *c=cJSON_GetObjectItemCaseSensitive(req->args,"cursor"),*l=cJSON_GetObjectItemCaseSensitive(req->args,"limit");
    uint64_t cursor=c?(uint64_t)c->valuedouble:0; size_t limit=l?(size_t)l->valuedouble:FSP_PAGE_DEFAULT;
    cJSON *data=cJSON_CreateObject(),*entries=data?cJSON_AddArrayToObject(data,"entries"):NULL;
    if (!entries) code=FSP_IO_ERROR;
    size_t bytes=128,returned=0;
    while (code==FSP_OK && cursor+returned<count && returned<limit) {
        cJSON *item=entry_to_json(&results.items[cursor+returned]); char *json=item?cJSON_PrintUnformatted(item):NULL;
        if (!json) { cJSON_Delete(item); code=FSP_IO_ERROR; break; }
        bytes+=strlen(json)+1; cJSON_free(json);
        if (bytes>FSP_CONTROL_MAX-256) { cJSON_Delete(item); break; }
        if (!cJSON_AddItemToArray(entries,item)) { cJSON_Delete(item); code=FSP_IO_ERROR; break; }
        ++returned;
    }
    if (code==FSP_OK && !(cursor+returned<count?cJSON_AddNumberToObject(data,"next_cursor",(double)(cursor+returned)):cJSON_AddNullToObject(data,"next_cursor"))) code=FSP_IO_ERROR;
    free(results.items);
    if (code!=FSP_OK) cJSON_Delete(data); else out->data=data;
    return code;
}
