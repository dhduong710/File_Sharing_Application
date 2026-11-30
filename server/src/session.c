#include "session.h"
#include <pthread.h>
#include <string.h>

static pthread_mutex_t registry_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t next_sid = 1;
static struct { uint64_t uid, sid; } claims[FSP_CLIENT_MAX];

FspCode session_init(Session *s, int fd) {
    memset(s, 0, sizeof(*s));
    s->fd = fd;
    s->state = UNAUTHENTICATED;
    pthread_mutex_lock(&registry_lock);
    if (next_sid == 0) {
        pthread_mutex_unlock(&registry_lock);
        return FSP_LIMIT_EXCEEDED;
    }
    s->sid = next_sid++;
    pthread_mutex_unlock(&registry_lock);
    return FSP_OK;
}

FspCode session_claim(Session *s, uint64_t uid, const char *user) {
    if (!s->sid || !uid || !user || strlen(user) > FSP_USER_MAX)
        return FSP_INVALID_REQUEST;
    pthread_mutex_lock(&registry_lock);
    FspCode rc = FSP_SERVER_BUSY;
    size_t free_slot = FSP_CLIENT_MAX;
    if (s->uid || s->state != UNAUTHENTICATED) {
        rc = FSP_ALREADY_AUTHENTICATED;
        goto done;
    }
    for (size_t i = 0; i < FSP_CLIENT_MAX; ++i) {
        if (claims[i].uid == uid) { rc = FSP_ALREADY_LOGGED_IN; goto done; }
        if (!claims[i].uid && free_slot == FSP_CLIENT_MAX) free_slot = i;
    }
    if (free_slot != FSP_CLIENT_MAX) {
        claims[free_slot].uid = uid;
        claims[free_slot].sid = s->sid;
        s->uid = uid;
        strcpy(s->username, user);
        rc = FSP_OK;
    }
done:
    pthread_mutex_unlock(&registry_lock);
    return rc;
}

void session_release(Session *s) {
    pthread_mutex_lock(&registry_lock);
    for (size_t i = 0; i < FSP_CLIENT_MAX; ++i) {
        if (claims[i].uid && claims[i].uid == s->uid && claims[i].sid == s->sid) {
            claims[i].uid = claims[i].sid = 0;
            break;
        }
    }
    s->uid = 0;
    memset(s->username, 0, sizeof(s->username));
    memset(&s->cwd, 0, sizeof(s->cwd));
    s->state = CLOSED;
    pthread_mutex_unlock(&registry_lock);
}
