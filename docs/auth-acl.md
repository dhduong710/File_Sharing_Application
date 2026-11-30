# Authentication, sessions, ACL and activity integration

Target branch: `feat/auth-acl`. This change contains only the assigned production files and isolated tests. It does not supply the peer-owned production server, dispatcher, DB/resource/path services, controller, models or application shell.

## Consumer contract

- Worker calls `session_init`, dispatches `REGISTER`, `LOGIN`, `LOGOUT` to `auth_handle`, `ACL_GET`, `ACL_SET` to `acl_handle`, and `LOG_LIST` to `audit_handle`. Dispatcher validates envelopes, schema, request IDs and connection state before calling handlers. Handlers return `Reply.code` and an owned JSON object on success; no socket writes.
- Worker sends the LOGOUT reply before closing. On every exit, invoke `transfer_cleanup` then `session_release`, `db_close`, and close the socket. `session_release` does not close the file descriptor and releases only the exact `(uid,sid)` claim. The worker owns idle deadlines and optional P1 login-attempt counting.
- DB startup applies `001_core.sql` and `002_acl_log.sql` in one transaction. `auth_register` creates user and root in one transaction. The root service must not start its own transaction. Login derives and compares the password before claiming the account. Password hashes are PBKDF2-HMAC-SHA256 (600,000 iterations, 16-byte salt, 32-byte hash).
- `acl_effective`, `acl_check`, `acl_get`, `acl_set` require the caller to hold the namespace lock; `acl_handle` obtains/releases it itself. `ref_validate` and raw node lookups must not call ACL. A shared anchor requires an explicit positive grant; intermediate directories must remain traversable. ACL changes update the target version and bypass transfer reservations. Transfer/resource services must call `acl_check` under lock before each chunk and final commit as specified. Do not hold the lock while sending or receiving.
- `audit_write` and `audit_list` run without the namespace lock. Dispatcher/worker records one sanitized summary per ordinary request (except LOG_LIST), terminal transfer and disconnect. Use the authenticated UID, and NULL/zero for failed register/login or pre-login traffic. Never pass raw JSON or credential data as a path. Audit failure must not undo a committed operation. The service filters reads by UID and caps serialized pages.
- Python panels require the shared `AppController` and `Entry`/`SessionData` models. Embed `AccountView(parent, controller, on_login, on_logout)`, `SharingView(parent, controller, on_changed)`, and `ActivityView(parent, controller)`. On browser selection call `sharing.set_entry(entry)`; after ACL mutation refresh browser entries so a fresh version guard is available. Call `activity.refresh()` when idle. All jobs use the controller's existing connection; callbacks update Tk widgets on the main thread.

## Independent verification (Linux/WSL)

```sh
sudo apt install build-essential libsqlite3-dev libssl-dev libcjson-dev python3 python3-tk xvfb xauth
python3 -m unittest discover -s tests -p 'test_auth.py' -v
python3 -m unittest discover -s tests -p 'test_acl.py' -v
python3 -m unittest discover -s tests -p 'test_activity.py' -v
xvfb-run -a python3 tests/mocks/gui_smoke.py
```

Test-only fixtures under `tests/mocks` reproduce the relevant peer declarations and core SQL migration. `mock_services.c` uses an in-memory SQLite database and a fixture-only resolver. They are not production implementations and must never be compiled into `build/fsp_server`. The compiler harness uses the system cJSON development header when present; on Linux with only the runtime library installed, a minimal test-only ABI declaration header is used with the actual cJSON shared library. No fake cryptography, database or JSON implementation is used.

## Verification record

- PASS: all four assigned C modules compile with `-Wall -Wextra -Werror` against the contract fixtures; three independent C test groups passed (registration rollback, username/password validation, actual KDF and salt, duplicate/independent sessions, concurrent claims, stale release, ACL inheritance/deny/restore/direct grant/revoke/guard, private paginated redacted logs).
- PASS: Python syntax compilation and Tk panel smoke test using a fake controller under Xvfb.
- NOT RUN: three real-server integration tests (session workflow, sharing workflow and activity privacy) skip until the peer server binary and Python connection exist.
- NOT RUN: full socket EOF/idle-timeout cleanup, revocation during a real streamed transfer, authorized search-to-download, real GUI integration, P1 repeated-login and busy DB failure injection. These require the peer implementations and joint acceptance testing. Mock success is not Checkpoint 2 acceptance evidence.

Implementation choices: oversized non-paginated ACL_GET results return LIMIT_EXCEEDED rather than truncating grants. The audit service expects canonical sanitized logical paths from its caller and excludes credential operations. Optional P1 login-attempt enforcement belongs in the dispatcher/worker because connection termination is outside auth handlers. No changes to production interfaces or wire constants.
