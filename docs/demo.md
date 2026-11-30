# Checkpoint 2 release demonstration

Verified implementation: `d0e49dc`. The final local tag includes its acceptance
report; `git rev-parse --short HEAD` identifies the checkout used for a demo.

Use `python3 -m scripts.demo_checkpoint2 --host 127.0.0.1 --port 9090` for the
full Volume I §7 sequence. It extends the M2 workflow below with real split/
coalesced framing, a third client's rejected duplicate login, interrupted upload
cleanup and fresh retry, and explicit STAT reconciliation. It prints
`CHECKPOINT 2 DEMO PASS`. `make demo-test` starts a disposable server and runs
this default 100 MiB demonstration; `make release-check` includes all checks.

The [Vietnamese handover](checkpoint2-handover.md) assigns presenter steps and
explains each member's modules, locks, ownership and recovery behavior.


## M2 automated real-server demo

Start an isolated server in terminal 1:

```sh
make server
./build/fsp_server --host 127.0.0.1 --port 9090 --data-dir /tmp/fsp-m2-demo-data
```

In terminal 2:

```sh
python3 -m scripts.demo_m2 --host 127.0.0.1 --port 9090
```

Expect a JSON summary with `result: "M2 DEMO PASS"`, `bytes: 104857600`,
SHA-256 `4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0`,
`folder_items: 5` and `real_clients: 2`. `--size-mib 1` shortens rehearsal.
The demo creates random accounts in this disposable database, uses real
commands for all features, and cleans its remote trees. Credentials stay in
memory and are not printed. Stop the server with Ctrl+C when finished.

## M2 GUI walkthrough

Run `python3 -m client.app --host 127.0.0.1 --port 9090` in two terminals.

1. Register and log in as two different users (Alice and Bob). Show that another
   login to Alice is rejected while her first session remains usable.
2. Alice creates a folder, uploads a binary file and a folder containing a nested
   empty directory. Transfers must show verified completion; open a local
   download and independently compare its SHA-256.
3. Bob searches for Alice's file: no result before a grant. Alice selects the
   folder, opens Sharing, loads permissions and grants Bob `read`. Bob opens
   `/shared/alice/<resource_id>`, searches and downloads. Creation must fail.
4. Alice grants `read_write`; Bob can create children in the shared directory.
   New children belong to Alice. Demonstrate rename/move/copy/delete and stale
   selection refresh. A copied tree gets fresh IDs and no copied explicit ACLs.
5. Alice sets `none`; Bob loses the shared route. A private copy already made
   under Bob's own root remains Bob's. Activity shows each user's own events.
6. Start a sufficiently large transfer and cancel. The window must respond,
   clear its authenticated state, and leave no incomplete final file. Log in
   again. For a folder, use its saved manifest to retry and verify before skip.
7. Explain unknown upload outcomes: a missing COMMIT reply requires explicit
   login and STAT reconciliation. The client does not automatically replay.

Names above are examples; use disposable credentials. The GUI opens path
selection dialogs; destination paths must be new. To repeat a folder transfer,
use its manifest instead of creating over an existing destination.

`make gui-test` performs a repeatable two-client workflow under Xvfb using the
real server; only file/operation dialogs and transfer pacing are controlled by
the test harness. `make test` runs all suites. Results: tests/results/m2.md.

## Historical M0/M1 demonstrations

`make contract-test` uses a separate test-only contract peer for golden framing,
strict schemas and mock PING. It is not a feature demo. The frozen M0 tag contains
interface stubs; those stubs have been replaced in the M2 checkout.

`python3 -m scripts.demo_m1 --host 127.0.0.1 --port 9090` exercises the earlier
PING/register/login/MKDIR/LIST/CD/PWD/STAT/logout workflow and prints
`M1 DEMO PASS`. The navigation CLI is `python3 -m client.cli`.
