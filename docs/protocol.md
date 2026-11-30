# FSP/1 contract — M0

Sources: Group 14 System Design and Protocol Specification, Volume I §4–5;
Detailed Implementation and Integration Contract, Volume II §2–3.
The source documents remain the authority for business behavior. This package
transcribes their baseline; it does not introduce new operations or wire fields.

## Framing

| Offset | Field | Encoding |
| --- | --- | --- |
| 0–3 | magic | ASCII `FSH1` |
| 4 | version | uint8, 1 |
| 5 | kind | uint8, 1 CONTROL / 2 DATA |
| 6–7 | flags | uint16 big endian, zero |
| 8–11 | length | uint32 big endian, payload only |
| 12 onward | payload | UTF-8 JSON or binary |

CONTROL payload: 1–1,048,576 bytes. DATA payload: 17–65,552 bytes, comprising
positive uint64 transfer ID, uint64 offset (both big endian), then 1–65,536
file bytes. Empty files use INIT/COMMIT or INIT/DONE without DATA. Serialize
fields explicitly, never transmit a C struct. Python formats: `!4sBBHI`, `!QQ`.
Binary fields are uint64; JSON IDs/offsets/sizes are exact integers ≤2^53−1.

`rid` is positive, strictly increasing per socket and ≤2^31−1; reconnect resets
it. DATA does not advance rid. One outstanding request per socket; no pipelining
or simultaneous transfers. A coalesced-frame codec test does not authorize pipelining.

Requests have exactly `rid`, `op`, `args`; OK replies exactly `rid`, `status`,
`data`; ERROR replies exactly `rid`, `status`, `code`, `message`. Schema defaults
describe omitted pagination arguments; validators do not insert them.
TRANSFER_DONE is an event with the DOWNLOAD_INIT rid and exact transfer ID,
size and SHA-256, not a separate client command. `READY` is an OK response.

The canonical examples are `shared/fixtures/control.json` (21 independent
request/reply pairs, each rid 7) and `frames.json` (literal PWD/DATA wire bytes,
ERROR and DONE). They are not a sequence to send on one connection.

## Strict JSON and state

Reject duplicate keys, invalid UTF-8/surrogates, escaped NUL, trailing data,
nesting deeper than 16, fractional/exponent/negative integer tokens, and numeric
overflow. Booleans are not integers. Byte limits apply to UTF-8 encoding, not
Python character counts. Unknown fields and incomplete guards are invalid.
The schema uses JSON Schema Draft 7 plus runtime UTF-8 byte annotations
`x-minUtf8Bytes` and `x-maxUtf8Bytes`. Passwords are 8–128 UTF-8 bytes; the M1
correction replaces M0's accidental 8-character minimum. No header, operation,
field name or numeric limit changes. The original M0 tag remains immutable.
Syntax validation does not authorize a path or replace state/ACL validation.

| State | Accepted input |
| --- | --- |
| UNAUTHENTICATED | REGISTER, LOGIN, PING; successful LOGIN → IDLE |
| IDLE | ordinary commands; upload → RECEIVING; download → SENDING |
| RECEIVING | active DATA, matching schema-valid COMMIT or ABORT only |
| SENDING | client reads DATA and DONE; cancellation closes the socket |
| CLOSED | cleanup once; new socket requires authentication |

Bad frame/JSON/UTF-8, missing/untrustworthy/reused rid, partial frame, wrong DATA
state/ID/offset, or streaming I/O failure closes the connection without
resynchronization. No unsolicited upload error. A fresh trustworthy rid with
invalid envelope/op/args is recoverable INVALID_REQUEST outside a transfer;
a syntactically valid unknown op returns UNKNOWN_OP. Known protected commands
before login return AUTH_REQUIRED. LOGIN/REGISTER after login return
ALREADY_AUTHENTICATED. COMMIT/ABORT in authenticated IDLE return INVALID_STATE.
A fresh rid advances even on a recoverable error.

In RECEIVING, invalid state/schema/ID closes. A fully received valid COMMIT that
fails size/hash/authorization/publication returns ERROR, cleans the transfer,
and returns IDLE if the reply is sent. Excess connections close immediately,
without an uncorrelated SERVER_BUSY response.

## Identity, consistency and transfer behavior

Session IDs are nonzero uint64 rendered as exactly 16 lowercase hex digits;
they are not authentication tokens. Selected real resources carry both
`expected_id` and `expected_version`; a mismatch after authorization returns
STALE_RESOURCE. Synthetic resources have ID/version zero and cannot be guarded.
Real IDs and versions are positive; directories have size zero and STAT hash
null. API fields never contain physical blob names or paths.

Upload: prehash → INIT → sequential DATA without ACK → COMMIT. Stage private
bytes, verify size/hash, recheck rights and reservation, then publish through
the resource API. Report success only after the committed reply.
Download: INIT OK → DATA → DONE; verify ID, offset, size, hash; fsync and publish
local `.part` without overwrite. EOF alone is never success.

ACL is checked each chunk and before final publication/DONE. Already transmitted
bytes cannot be recalled. On uncertain COMMIT outcome, explicitly reconnect,
login and STAT the intended path; matching size/hash proves content exists,
not the identity of the original request. Never blindly replay a mutation.
Baseline restarts individual files from zero, without byte-range resume.

Folder transfer orchestrates MKDIR/LIST/STAT/file transfer in deterministic order,
preserves empty directories, rejects symlinks and records per-item manifests.
Retry only matching roots/direction, verify hashes before skipping completed
items, and report partial results honestly. Folder transfer is not atomic.

Limits: 32 clients, 2 GiB/file, 10 GiB and 10,000 nodes/tree, depth 32, paths
4,096 UTF-8 bytes, names 255 bytes. Idle 120 s; idle PING 30 s; no-progress 30 s;
whole frame 60 s after its first byte. Wire constants do not change with config.
