/* Generated from shared/protocol.json. */
#include "fsp_common.h"
const char *fsp_code_name(FspCode code) {
    switch (code) {
    case FSP_OK: return "OK";
    case FSP_BAD_FRAME: return "BAD_FRAME";
    case FSP_BAD_JSON: return "BAD_JSON";
    case FSP_INVALID_REQUEST: return "INVALID_REQUEST";
    case FSP_UNKNOWN_OP: return "UNKNOWN_OP";
    case FSP_AUTH_REQUIRED: return "AUTH_REQUIRED";
    case FSP_AUTH_FAILED: return "AUTH_FAILED";
    case FSP_ALREADY_LOGGED_IN: return "ALREADY_LOGGED_IN";
    case FSP_ALREADY_AUTHENTICATED: return "ALREADY_AUTHENTICATED";
    case FSP_ACCESS_DENIED: return "ACCESS_DENIED";
    case FSP_NOT_FOUND: return "NOT_FOUND";
    case FSP_ALREADY_EXISTS: return "ALREADY_EXISTS";
    case FSP_INVALID_PATH: return "INVALID_PATH";
    case FSP_NOT_EMPTY: return "NOT_EMPTY";
    case FSP_TRANSFER_CONFLICT: return "TRANSFER_CONFLICT";
    case FSP_OFFSET_MISMATCH: return "OFFSET_MISMATCH";
    case FSP_SIZE_MISMATCH: return "SIZE_MISMATCH";
    case FSP_CHECKSUM_MISMATCH: return "CHECKSUM_MISMATCH";
    case FSP_NO_SPACE: return "NO_SPACE";
    case FSP_IO_ERROR: return "IO_ERROR";
    case FSP_SERVER_BUSY: return "SERVER_BUSY";
    case FSP_LIMIT_EXCEEDED: return "LIMIT_EXCEEDED";
    case FSP_STALE_RESOURCE: return "STALE_RESOURCE";
    case FSP_INVALID_STATE: return "INVALID_STATE";
    default: return "IO_ERROR";
    }
}
