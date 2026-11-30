/* M0 fixture peer over a passed socketpair FD. NOT a production server.
 * Uses production net/frame code. Its PING-only handler does not substitute
 * for the strict C request parser/state machine due in M1.
 */
#include "frame.h"
#include "net.h"
#include "dispatch.h"
#include "auth.h"
#include "acl.h"
#include "audit.h"
#include "ops.h"
#include "search.h"
#include "transfer.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int mocks_reject(void) {
    CommandHandler handlers[] = {auth_handle, acl_handle, audit_handle,
                                 ops_handle, search_handle, transfer_handle};
    Session session = {0}; Request request = {0};
    for (size_t i=0; i<sizeof handlers/sizeof handlers[0]; ++i) {
        Reply reply = {0};
        if (handlers[i](&session, NULL, &request, &reply) != FSP_UNKNOWN_OP ||
            reply.code != FSP_UNKNOWN_OP || reply.data != NULL) return 1;
    }
    return 0;
}

static int ping(int fd, const Frame *frame) {
    if (frame->kind != FSP_CONTROL) return 1;
    const char *end = NULL;
    cJSON *request = cJSON_ParseWithLengthOpts((const char *)frame->payload,
                                              frame->len, &end, 0);
    if (!request) return 1;
    cJSON *rid = cJSON_GetObjectItemCaseSensitive(request, "rid");
    cJSON *op = cJSON_GetObjectItemCaseSensitive(request, "op");
    cJSON *args = cJSON_GetObjectItemCaseSensitive(request, "args");
    bool ok = cJSON_IsNumber(rid) && rid->valuedouble >= 1 &&
              rid->valuedouble <= FSP_RID_MAX &&
              rid->valuedouble == (double)(uint32_t)rid->valuedouble &&
              cJSON_IsString(op) && cJSON_IsObject(args);
    if (!ok) { cJSON_Delete(request); return 1; }
    cJSON *reply = cJSON_CreateObject();
    if (!reply) { cJSON_Delete(request); return 1; }
    ok = cJSON_AddNumberToObject(reply, "rid", rid->valuedouble) != NULL;
    if (strcmp(op->valuestring, "PING") == 0 && cJSON_GetArraySize(args) == 0) {
        ok = ok && cJSON_AddStringToObject(reply, "status", "OK") &&
             cJSON_AddObjectToObject(reply, "data");
    } else {
        ok = ok && cJSON_AddStringToObject(reply, "status", "ERROR") &&
             cJSON_AddStringToObject(reply, "code", "UNKNOWN_OP") &&
             cJSON_AddStringToObject(reply, "message", "M0 mock supports only PING");
    }
    char *json = ok ? cJSON_PrintUnformatted(reply) : NULL;
    int result = 1;
    if (json) {
        Frame out = {.kind=FSP_CONTROL, .len=(uint32_t)strlen(json), .payload=(uint8_t *)json};
        result = frame_write(fd, &out) != IO_OK;
        cJSON_free(json);
    }
    cJSON_Delete(reply); cJSON_Delete(request);
    return result;
}

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "check-mocks") == 0) return mocks_reject();
    if (argc != 3) return 2;
    int fd = atoi(argv[2]);
    if (strcmp(argv[1], "timeout") == 0) {
        unsigned char byte;
        return read_exact(fd, &byte, 1, monotonic_ms()+40) == IO_TIMEOUT ? 0 : 1;
    }
    if (strcmp(argv[1], "golden") == 0) {
        uint8_t pwd[] = "{\"rid\":7,\"op\":\"PWD\",\"args\":{}}";
        uint8_t data[] = {0,0,0,0,0,0,0,123, 0,0,0,0,0,0,0,0, 'A','B','C'};
        Frame a={FSP_CONTROL, sizeof pwd-1, pwd}, b={FSP_DATA, sizeof data, data};
        return frame_write(fd, &a) != IO_OK || frame_write(fd, &b) != IO_OK;
    }
    for (;;) {
        Frame f; FspCode why;
        IoResult rc = frame_read(fd, &f, &why, monotonic_ms()+2000);
        if (rc != IO_OK) {
            close(fd);
            return rc == IO_EOF ? 0 : 1;
        }
        int result = strcmp(argv[1], "ping") == 0 ? ping(fd, &f) : frame_write(fd, &f) != IO_OK;
        frame_free(&f);
        if (result) { close(fd); return 1; }
    }
}
