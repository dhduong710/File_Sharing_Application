#include "session.h"
#include <pthread.h>
#include <string.h>

static pthread_mutex_t registry_lock=PTHREAD_MUTEX_INITIALIZER;
static struct { uint64_t uid,sid; } registry[FSP_CLIENT_MAX];
static uint64_t next_sid=1;

FspCode session_init(Session *s, int fd) {
    memset(s,0,sizeof *s); s->fd=fd; s->state=UNAUTHENTICATED;
    pthread_mutex_lock(&registry_lock);
    s->sid=next_sid;
    if (next_sid) ++next_sid;
    pthread_mutex_unlock(&registry_lock);
    return s->sid ? FSP_OK : FSP_LIMIT_EXCEEDED;
}
FspCode session_claim(Session *s, uint64_t uid, const char *user) {
    if (!uid || strlen(user)>FSP_USER_MAX) return FSP_INVALID_REQUEST;
    FspCode code=FSP_SERVER_BUSY; size_t free_slot=FSP_CLIENT_MAX;
    pthread_mutex_lock(&registry_lock);
    for (size_t i=0;i<FSP_CLIENT_MAX;++i) {
        if (registry[i].uid==uid) { code=FSP_ALREADY_LOGGED_IN; goto done; }
        if (!registry[i].sid) free_slot=i;
    }
    if (free_slot<FSP_CLIENT_MAX) {
        registry[free_slot].uid=uid; registry[free_slot].sid=s->sid;
        s->uid=uid; strcpy(s->username,user); code=FSP_OK;
    }
done:
    pthread_mutex_unlock(&registry_lock); return code;
}
void session_release(Session *s) {
    pthread_mutex_lock(&registry_lock);
    for (size_t i=0;i<FSP_CLIENT_MAX;++i)
        if (registry[i].sid==s->sid && registry[i].uid==s->uid)
            memset(&registry[i],0,sizeof registry[i]);
    pthread_mutex_unlock(&registry_lock);
    s->uid=0; s->username[0]=0; memset(&s->cwd,0,sizeof s->cwd); s->state=CLOSED;
}
