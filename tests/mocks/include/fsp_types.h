#ifndef FSP_TYPES_H
#define FSP_TYPES_H
#include "fsp_common.h"
#include <cjson/cJSON.h>
#include <sqlite3.h>
typedef struct Db Db;
typedef struct TransferContext TransferContext;
typedef enum { IO_OK, IO_EOF, IO_TIMEOUT, IO_FAIL } IoResult;
typedef enum { UNAUTHENTICATED, IDLE, RECEIVING,
               SENDING, CLOSED } ConnState;
typedef enum { ACCESS_NONE=0, ACCESS_READ=1,
               ACCESS_READ_WRITE=2, ACCESS_OWNER=3,
               ACCESS_INHERIT=4 } Access;
typedef enum { NEED_READ, NEED_WRITE, NEED_OWNER } Need;
typedef enum { RESOURCE_FILE=1, RESOURCE_DIR=2 } ResourceType;
typedef enum { REF_REAL, REF_SHARED, REF_OWNER_GROUP } RefKind;
typedef enum { LOCK_READ, LOCK_WRITE } LockMode;

typedef struct {
 uint8_t kind; uint32_t len; uint8_t *payload;
} Frame;
typedef struct {
 uint32_t rid; char op[32]; const cJSON *args;
 bool envelope_valid;
} Request;
typedef struct { FspCode code; cJSON *data; } Reply;
typedef struct { bool present; uint64_t id, version; } Guard;
typedef struct {
 uint64_t id, owner_id, parent_id, version, size;
 ResourceType type;
 char name[256], owner[33], blob_id[33], sha256[65];
} Node;
typedef struct {
 RefKind kind; uint64_t id, owner_id, anchor_id, version;
 ResourceType type; char owner[33], path[4097];
} ResourceRef;
typedef struct {
 uint64_t id, version, size; ResourceType type; Access access;
 char name[256], path[4097], owner[33], sha256[65];
} Entry;
typedef struct { uint64_t anchor_id; LockMode mode; } LockSpan;
typedef struct { uint64_t token, sid; } Reservation;
typedef struct { LockSpan spans[3]; size_t count; } MutationScope;
typedef struct {
 Reservation handle; ResourceRef parent;
 char name[256]; uint64_t size; char sha256[65];
} UploadReservation;
typedef struct {
 uint64_t size; char sha256[65]; char staged_name[64];
} VerifiedUpload;
typedef struct {
 uint64_t sid, uid; int fd; ConnState state; uint32_t last_rid;
 char username[33]; ResourceRef cwd; TransferContext *transfer;
} Session;
typedef struct {
 uint64_t sid, uid; const char *op, *path, *outcome;
 FspCode code; bool has_bytes; uint64_t bytes;
} AuditEvent;
typedef struct { const char *data_dir; uint16_t port;
                 const char *host; } ServerConfig;
#endif
