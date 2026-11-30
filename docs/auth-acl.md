# Authentication, sessions, permissions and activity

- `auth.c` validates credentials and creates the user and personal root in one transaction. Passwords use PBKDF2-HMAC-SHA256, a random 16-byte salt and a 32-byte digest.
- `session.c` maintains one authenticated connection per account. The worker calls `session_release` after transfer cleanup on every exit.
- `acl.c` checks ownership, explicit grants, inheritance and traversal. Permission checks require the namespace lock. ACL updates increment the resource version; transfers recheck access before each chunk and commit.
- `audit.c` writes redacted events and lists only the authenticated user's activity. Audit writes occur outside the namespace lock. Transfer outcomes use `UPLOAD`, `DOWNLOAD` and `TRANSFER_ABORT`.
- The three Tkinter panels use `AppController`, `Panel` and `guard` from the shared client. The application owns session transitions, selection refresh and button state.

## Verification

From the integrated repository on Linux or WSL:

```sh
make server
python3 -m unittest discover -s tests -p 'test_auth.py' -v
python3 -m unittest discover -s tests -p 'test_acl.py' -v
python3 -m unittest discover -s tests -p 'test_activity.py' -v
make gui-test
```

The tests use disposable databases and actual TCP connections through `tests/support.py`.
