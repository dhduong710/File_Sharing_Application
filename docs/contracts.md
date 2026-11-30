# M0 integration handover

The technical artifact set is approved for `fsp-contract-v1`. On 2026-11-30
(Asia/Saigon), the user confirmed that the group agreed and explicitly authorized
the freeze tag. This records the reported group agreement, not an independent
claim that each teammate ran the tests.

## Ownership and deliverables

| Owner | Provider interfaces | Implementation responsibility |
| --- | --- | --- |
| Dương | common/types/context, net/frame/dispatch/transfer/reservation; Python models/errors/connection/controller/transfer | real dispatcher, listener lifecycle, reservations, transfer engine and panel |
| Bảo | auth/session/ACL/audit headers and `002_acl_log.sql` | credentials, exact session claims/releases, ACL, audit and panels |
| Đức | DB/resource/path/ops/search headers and `001_core.sql` | DB lifecycle, virtual paths, resource publication, operations/search/main GUI |

Public declarations are transcribed from Volume II. `fsp_common.h` and the
supporting `codes.c` are generated from protocol.json; codes.c only maps internal
enums to wire names. `fsp_types.h` declares shared structs once. There are no
business implementations hidden behind success-returning stubs.

M0 implements reusable frame/net primitives and Python codec validation so tests
exercise the future production framing implementation. Python connection,
controller and transfer methods are explicit interface stubs. The test-only C
PING peer uses cJSON to handle fixtures; strict C JSON parsing and state dispatch
remain M1 work. It cannot authenticate or authorize any resource.

The preceding paragraph describes the frozen M0 tag. The current M2–M4 checkout
implements all public provider APIs and all 21 operations. The C listener,
auth/session, namespace/storage, ACL/audit/search/mutations and transfer engine
are connected to the real Python connection, transfer service and Tk panels.
No handler returns placeholder success or a milestone-only INVALID_STATE.
Private helpers in server/src/internal.h coordinate storage and tree operations;
no frozen public header or wire schema was changed for M2. Technical evidence
is in tests/results/m2.md; historical M1 evidence remains in tests/results/m1.md.

M1 schema correction for review: Volume I §3.1 specifies 8–128 UTF-8 **bytes**
for passwords. The M0 generator accidentally required 8 characters. M1 uses
`minLength: 1` plus `x-minUtf8Bytes: 8` and retains the 128-byte maximum. Both
runtime validators and integration tests cover a four-character/eight-byte
password. This restores the documented baseline; no wire format changes.
On 2026-11-30 (Asia/Saigon), the user explicitly confirmed group agreement to
this correction. The source volumes already specify UTF-8 bytes, so their
normative behavior is unchanged. The original M0 tag is not moved.

## C ownership and locks

- `Frame.payload` is owned by the Frame; `frame_free` releases and zeroes it.
- `Request.args` borrows the parsed cJSON tree until dispatch returns. Never
  retain it. `Reply.data` owns an object on success; dispatcher frees it once.
- Only db.c defines Db; only transfer.c defines TransferContext. Db is per
  worker, not shared across threads. Output values start zero/NULL/fd=-1 on failure.
- Session registry mutex and namespace mutex are separate and never nested.
  No shared lock spans network I/O, hashing or bulk copying. Audit runs after
  releasing the namespace lock in its own short transaction.
- Raw `node_*` and `ref_validate` never invoke ACL. `resolve`/resource reads may
  call ACL; ACL may call raw lookup/ref_validate. This prevents recursion.
- Caller holds namespace lock for path/resource/ACL/reservation calls unless
  documented otherwise. Staging creation/discard and transfer_cleanup start
  without that lock. All reservation spans are acquired atomically or none.
- Reservations compare physical ancestor/equality overlaps including same sid;
  any overlap with a write conflicts. READ(file) for download, WRITE(parent)
  for upload. ACL changes bypass reservations; recheck each chunk/commit.
- Register inserts user and root in one transaction. `resource_create_root`
  does not commit. `resource_publish` owns its short transaction, consumes
  staging on success only, and never releases the caller's reservation.
- Worker cleanup order: transfer_cleanup → session_release → db_close → close
  fd → decrement worker count exactly once. Transfer cleanup never unregisters
  session; session_release never closes fd. Shutdown drains workers first.

SQL migrations contain DDL only. db_init enables WAL, applies both migrations
in one transaction, sets user_version=1, rejects unsupported nonzero versions,
sweeps stale staging/orphans, and fails closed on missing committed blobs.
Each connection enables foreign keys, synchronous=FULL and busy_timeout=3000.
SQL alone does not enforce route/ACL/cycle/depth/root mutation business rules.

## Python consumer contract

One AppController owns one worker, FspConnection and TransferService. Panels
submit jobs; they never construct sockets or send JSON directly. Worker handles
I/O, main thread handles Tk callbacks. `interrupt` is the only thread-safe
socket exception (shutdown), with final close owned by worker. One active or
pending job; busy submit raises RuntimeError. Heartbeat runs only when idle.

FspError is a recoverable server ERROR; TransportError makes the socket unusable.
ProtocolError/CancelledError derive from TransportError. UncertainUploadError
also carries immutable UploadIntent(path/size/hash); reconnect requires explicit
login before reconciliation. LocalFileError during an active transfer must close
the connection before reporting. Clear session even if a folder job returns a
partial manifest after its socket closed.

Progress is streamed bytes, not publication. Main-thread callbacks fire once;
terminal callbacks clear busy first, late progress is discarded. Transfers
publish without overwrite. Folder retry state stores no credentials.

## Gates and review

| Gate | Status / condition |
| --- | --- |
| M0 technical artifacts | See tests/results/m0.md for actual results |
| Dương review | Group agreement confirmed by user, 2026-11-30 |
| Bảo review | Group agreement confirmed by user, 2026-11-30 |
| Đức review | Group agreement confirmed by user, 2026-11-30 |
| `fsp-contract-v1` tag | Authorized by user after group agreement; points to the final handover commit |
| M1 | Real workflow implemented; see current test evidence in tests/results/m1.md |
| M2 | All real handlers/client panels implemented; measured evidence in tests/results/m2.md; team sign-off remains a group review |
| M3 | S01–S26 technical results in tests/results/checkpoint2.md; private fault shim, unchanged public contract |
| M4 | Local technical release, clean-clone/two-client/demo evidence and handover; user performs push, human attestations not asserted |

Volume II §8.2 states “Required outcome (all three sign off)” and lists
“tag fsp-contract-v1” for M0. The review order in §1.1 is Đức → Dương,
Dương → Bảo, Bảo → Đức; individual checklist wording later is ambiguous.
All-three confirmation avoids depending on that wording discrepancy.

No wire/type/schema changes were made to the supplied baseline. Generated
schema conditions make the documented synthetic-entry and directory/hash
rules explicit. Test-only jsonschema uses Draft 7; no runtime networking library
was added. GUI/network orchestration tests are not M0 acceptance claims.
