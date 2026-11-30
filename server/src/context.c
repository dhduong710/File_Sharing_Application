#include "fsp_context.h"
#include <pthread.h>
static pthread_mutex_t namespace_mutex = PTHREAD_MUTEX_INITIALIZER;
void namespace_lock(void) { pthread_mutex_lock(&namespace_mutex); }
void namespace_unlock(void) { pthread_mutex_unlock(&namespace_mutex); }
