# Checkpoint 2 technical acceptance — 2026-11-30 (Asia/Saigon)

Implementation under acceptance: **`d0e49dc`**, branch **feat/net-transfer**.
M0/M1/M2 historical evidence remains in [m0.md](m0.md), [m1.md](m1.md) and
[m2.md](m2.md). M3 fixes and fault mechanisms are explained in [m3.md](m3.md).

**Final result: PASS.** `make release-check` exited 0 from a clean clone of
`d0e49dc`: 96 full-suite tests, zero failures/skips, plus the separate real-time
deadline acceptance test and the complete uninstrumented 100 MiB demo.
All P0 S01–S22 and the implemented P1 S23–S26 scenarios below passed.

## Scenario matrix

PASS means the stated acceptance behavior was observed in the cited real
handler/client test. It is not an assertion that every possible fault timing
or deployment environment has been exhausted. Contract-peer tests supplement
real server cases and are never substituted for the feature demonstration.

| ID | Priority | Status | Observed behavior / executable evidence |
| --- | --- | --- | --- |
| S01 | P0 | PASS | Split 1/2/9 header and coalesced requests preserve correlation; test_framing, real fragmented-request integration and checkpoint demo |
| S02 | P0 | PASS | Disconnect during DATA leaves no resource; session/reservation released; explicit login and retry succeeds; hardening s02 |
| S03 | P0 | PASS | Lost download removes part, creates no final; restart from zero succeeds; test_m2 disconnect_download |
| S04 | P0 | PASS | Lost reply and post-COMMIT allocation failure reconcile by STAT; matching/missing/different outcomes checked without replay; hardening s04 and test_m2 lost_commit |
| S05 | P0 | PASS | Concurrent duplicate login has exactly one winner; correct duplicate rejected, first session usable; integration + checkpoint demo |
| S06 | P0 | PASS | Independent sessions/CWD; another user PWD/LIST completes while 100 MiB upload awaits DATA; hardening s06 |
| S07 | P0 | PASS | EOF and actual 120 s idle expiry release claims; heartbeat survives; integration + slow/test_deadlines |
| S08 | P0 | PASS | Two authorized users race same destination; exactly one succeeds, other conflict/exists; one committed row/blob; hardening s08 |
| S09 | P0 | PASS | Active download pin blocks source/ancestor rename/move/delete; upload reservation blocks mutations; release after close/abort; hardening s09 + test_m2 |
| S10 | P0 | PASS | ACL revoked during upload DATA/COMMIT/download rejects further transfer/publication; local partial removed; test_m2 ACL revoke cases |
| S11 | P0 | PASS | Read-only peer can download but cannot MKDIR/upload/delete/rename/move; hardening s11 |
| S12 | P0 | PASS | Virtual root/alias boundaries, invalid paths, local ancestor/target symlinks, manifest traversal rejection; integration + test_m2 |
| S13 | P0 | PASS | Unique registration, generic bad credentials, salted PBKDF2 recomputed, no password in stored log; integration + audit tests |
| S14 | P0 | PASS | Injected OS ENOSPC/EACCES/SQLITE_FULL, actual directory permission denial and local write failure clean up; metadata allocation failures roll back; hardening s14 |
| S15 | P0 | PASS | Wrong ID/offset/overflow closes; valid COMMIT hash/size mismatch returns ERROR and preserves prior data; test_m2 upload error cases |
| S16 | P0 | PASS | Zero-byte files, nested/empty directories and Unicode binary round trip; test_m2 + full demo |
| S17 | P0 | PASS | Partial manifest persists completed/failed items; reconnect retry verifies and skips completed content; hardening s17 + test_m2 folder tests |
| S18 | P0 | PASS | Deleted/recreated search result fails guard; revoked alias fails at DOWNLOAD_INIT; hardening s18 |
| S19 | P0 | PASS | Copy/move into subtree rejected; complete descendant ACL checks reject whole operation; no partial destination; test_m2 mutations/ACL |
| S20 | P0 | PASS | Close Tk window during real upload drains worker, no final resource; another GUI remains usable; test_gui_smoke s20 |
| S21 | P0 | PASS | Oversized/invalid frame/JSON rejected; malformed connection isolated; framing + strict real-server integration tests |
| S22 | P0 | PASS | Existing destination and race-created destination are unchanged; exclusive part/no-replace publish; hardening s22 + test_m2 |
| S23 | P1 | PASS | Process crashes across stage/blob/INSERT/COMMIT boundaries; restart sweeps orphans and preserves committed whole file/tree; hardening s23 |
| S24 | P1 | PASS | 32 workers, frame/transfer/idle deadlines, depth via aliases, 10,000 nodes and 10 GiB exact/overflow metadata boundaries; integration/hardening/slow tests |
| S25 | P1 | PASS | Real SQLite lock produces bounded SERVER_BUSY; audit failure redacted and PING still succeeds; fifth AUTH_FAILED replies then closes; hardening s25 |
| S26 | P1 | PASS | UTF-8 round trips, byte-count password boundary, incompatible local filename recorded/persisted/displayed as individual failure; integration/hardening/GUI |

## Reproduction

```sh
git clone --no-local /home/duong/File_Sharing_Application /tmp/fsp-checkpoint2-d0e49dc
cd /tmp/fsp-checkpoint2-d0e49dc
make release-check
```

The clone contains committed source only, no original untracked DOCX/lecture/
rubric documents or working data. `release-check` builds/runs contract checks,
the full suite with Xvfb, actual production deadlines and the uninstrumented
100 MiB live demo. Tests isolate their databases and close/drain workers.

Observed final run:

| Phase | Result |
| --- | --- |
| Contract/header/schema/migration + framing | 16 + 9 tests PASS (also included in the full suite) |
| Full suite under Xvfb, including 3 GUI cases and 21 hardening cases | 96 tests PASS, 0 failures, 0 skips; 77.972 s |
| Actual production deadlines | 1 test PASS; 120.669 s |
| Idle / upload no-progress / partial header / absolute trickle | 120.056 / 29.980 / 30.032 / 60.005 seconds; heartbeat survived |
| 100 MiB real transfer Python allocation peak | 339,284 bytes (tracemalloc) |
| 100 MiB real transfer server VmHWM | 8,336 KiB |
| Uninstrumented complete live demo | CHECKPOINT 2 DEMO PASS, two authenticated clients, 104,857,600 bytes, 5 folder items |

[Raw clean-clone release output](checkpoint2-clean-release.txt) records the
compiler invocation, all tests, measured deadlines/memory and final JSON demo.
[The M3 sanitizer report](m3.md) separately records the 95-test UBSan run of the
same C implementation; subsequent Tk-only changes are covered by the final
96-test normal run above.

The 100 MiB SHA-256 is:

```text
4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0
```

The live demo additionally reports `fragmented_and_coalesced_frames: true`,
`duplicate_login_rejected: true`, `interrupted_upload_retried_from_zero: true`
and `stat_reconciliation: true`. It has no mocked handler or seeded metadata.

Environment: Ubuntu, GCC 11.4.0, Python 3.10.12, Tk 8.6, SQLite 3.37.2,
jsonschema 3.2.0, system OpenSSL/cJSON and Xvfb. Test networking required the
execution permission unavailable inside the default socket-restricted sandbox.
No external service or real credentials were used by acceptance tests.

## M4 handover and authorization

The user requested completion of M3/M4 and later specified that **they will run
git push themselves**. This authorizes preparing the local release commit/tag;
no GitHub push is performed by the assistant. `checkpoint2-demo` identifies the
technical release after the final local acceptance gate. M0's
`fsp-contract-v1` stays at `05ec7aa`.

[The Vietnamese handover](../../docs/checkpoint2-handover.md) supplies setup,
the seven-step live demonstration, each member's module/API/ownership/locking
explanation and the push commands. GitHub Actions is configured to run the
same `make release-check` after push; remote CI is **NOT RUN** before that push.

A single independent clean clone and two real client controllers were tested
by the assistant. Three separate teammate machines, signatures, and each
member's oral presentation were **not independently observed**. The handover
contains that human rehearsal checklist; the technical results do not claim
those attestations or replace the team's review.

## Limits of the evidence

Disk-full is exercised by deterministic syscall/SQLite faults, not by filling
the host disk. Crash injection models process death, not hardware power loss.
The 10 GiB test uses sparse files and metadata to check limits; 100 MiB is
actually streamed and hashed. Memory figures are local observations, not
production capacity guarantees. Plain TCP, one session per account, no
byte-range resume, no overwrite and non-atomic folder transfer remain the
agreed baseline. No public wire contract or schema changed in M3/M4.
