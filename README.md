# File Sharing Application — Group 14

C11/Linux server and Python 3.10+/Tkinter client using the custom FSP/1 TCP
protocol. Ownership: Dương (network/transfers), Bảo (auth/ACL/audit), Đức
(resources/DB/main GUI).

The **Checkpoint 2 implementation (M3/M4)** includes all 21 commands and the integrated desktop
client: verified file/folder transfers, file management, shared resources,
search, permissions and private activity history. Production binaries and the
demo use real handlers, SQLite metadata and immutable file blobs.

Accepted implementation reference: `d0e49dc`; the local `checkpoint2-demo`
tag also includes the final evidence report. Exact commands/results are in
[Checkpoint 2 acceptance](tests/results/checkpoint2.md).

## Setup and run

Ubuntu dependencies:

```sh
sudo apt-get install build-essential libsqlite3-dev libssl-dev libcjson-dev python3 python3-tk python3-jsonschema xvfb
make server
./build/fsp_server --host 127.0.0.1 --port 9090 --data-dir ./data
```

In two other terminals, start two desktop clients:

```sh
python3 -m client.app --host 127.0.0.1 --port 9090
```

Register different accounts, then log in. Browse supports navigation, creation,
rename, move, copy and recursive delete. Upload/download buttons open local path
dialogs. Sharing loads permissions for the selected resource; Search searches
readable filenames; Activity displays only the current user's log. Transfers
shows progress, cancellation, folder manifests and recovery controls.

A second login to the same account is rejected. Passwords are cleared from the
form after submission and are not cached. Use localhost or a trusted isolated
LAN: this baseline protocol is plain TCP, without TLS.

The server prints `READY <port>` after initialization/listen. `--port 0` selects
an isolated test port. SIGINT/SIGTERM drains workers. Command-line flags override
defaults; config/server.example.conf documents defaults and is not loaded.

## Verification and demo

```sh
make contract-test
make test
make gui-test                  # real Tk windows/server under Xvfb
make hardening-test            # deterministic storage/crash/concurrency faults
make slow-test                 # actual 120/30/60-second deadlines (~2 minutes)
make demo-test                 # real 100 MiB checkpoint demo on a temporary server
make release-check             # complete local acceptance sequence
python3 -m scripts.demo_checkpoint2 --host 127.0.0.1 --port 9090
```

The checkpoint demo uses two disposable accounts, transfers 100 MiB with exact SHA-256,
preserves nested/empty directories, exercises operations/search/ACL/log, and
checks denial/revocation/conflicts. It prints `CHECKPOINT 2 DEMO PASS` in its JSON summary. It also verifies
fragmented/coalesced framing, duplicate login, interruption/retry and STAT reconciliation.
Use a disposable server data directory; demo credentials are generated in memory
and are neither printed nor saved. `--size-mib 1` offers a shorter rehearsal.

Tests use disposable data and localhost TCP; no external service is contacted.
The separate M0 contract peer remains test-only. GUI tests explicitly skip if
DISPLAY is absent; `make gui-test` supplies Xvfb. See
[Checkpoint 2 acceptance](tests/results/checkpoint2.md) for the final matrix
and [Vietnamese handover guide](docs/checkpoint2-handover.md) for the team demo.
`make clean` removes only build output. The test-only jsonschema dependency can
also be installed from requirements-dev.txt in a virtual environment.

## Transfer and recovery behavior

Files stream in chunks up to 64 KiB. Both ends verify size/SHA-256. Server uploads
become visible only after publication; local downloads use exclusive temporary
files and publication without overwrite. Empty files require no DATA frames.
Existing destinations are never replaced. Local symlinks are rejected using
Linux directory descriptors and no-follow opens.

Folder transfers are sequential and can partially complete. A manifest is saved
after each item beside the local root as `.fsp-manifest-<key>.json`; it contains
relative paths, status, sizes and hashes, without credentials. The Transfers tab
can load it and retry after explicit login to the original account. Retrying
requires the same direction and roots, verifies content before skipping, and
starts incomplete files again at byte zero. A failed/interrupted item is never
reported as a fully completed folder.

If an upload's COMMIT reply is lost, its result is unknown. Reconnect/login and
use **Reconcile upload** to compare STAT size/hash before deciding whether to
retry. Matching content does not prove which request created it. Cancellation
closes the connection; folder cancellation retains its partial manifest. A
verified transfer that finished just before cancellation still reports its
actual successful publication.

## Contracts and milestones

- [Protocol](docs/protocol.md): frozen framing, schemas and error/state rules.
- [Integration contracts](docs/contracts.md): ownership and locking/API rules.
- [Scenarios](docs/scenarios.md): milestone coverage and acceptance limits.
- [Demo guide](docs/demo.md): repeatable automated and GUI workflows.
- [M0 evidence](tests/results/m0.md), [M1 evidence](tests/results/m1.md), [M2 evidence](tests/results/m2.md).
- [M0 verification on Đức's checkout](tests/results/m0-duc.md): ownership checklist, API consumer and current contract/build results.
- [M1 completion for Đức](tests/results/m1-duc.md): SQLite startup/path fixes, six provider/namespace tests and integration results. Run the focused suite after `make server` with `PYTHONPATH=tests python3 -m unittest test_m1_duc test_integration test_connection test_controller -v`.
- [M2 completion for Đức](tests/results/m2-duc.md): browser/search/selection fixes, file destination validation and 112 passing tests including real Tk GUI. Focused suite: `PYTHONPATH=tests xvfb-run -a python3 -m unittest test_ops test_search test_gui_duc test_gui_smoke -v` after `make server`. Full hardening requires a Linux checkout path without spaces because its `LD_PRELOAD` library path is split on spaces.
- [M3 completion for Đức](tests/results/m3-duc.md): nonblocking validation of invalid storage objects, COPY ACL/version races, same-name MKDIR and current regression/deadline evidence. Focused suite: `PYTHONPATH=tests python3 -m unittest test_m3_duc -v` after `make server build/io_faults.so`, from a Linux path without spaces.
- [Đức's checkpoint handover](docs/checkpoint2-duc-handover.md): clone the `feat/resources-gui` branch, run acceptance, rehearse the two-window resource/search demo and explain provider contracts. [M4 evidence](tests/results/m4-duc.md) records the exact implementation commit and clean-clone results. The M0 API consumer now lives in `tests/test_contract_duc.py`; the shared baseline test file is unchanged.
- shared/protocol.json, shared/commands.schema.json, server/include/,
  server/schema/ and shared/fixtures/ are the shared contract artifacts.

`make generate` regenerates derived constants and schemas;
`python3 scripts/generate_contract.py --check` detects drift. M2 preserves the
public headers, schemas and `fsp-contract-v1` tag, including the previously
approved UTF-8 password correction. M3 adds OS/SQLite fault injection, crash/restart boundaries, real deadlines
and robustness fixes; M4 supplies clean-clone acceptance, the complete live
demo, handover and the local checkpoint release tag. Individual teammate
rehearsals are a human checklist, not an automated-test claim. The current Đức
handover is on `feat/resources-gui`; the existing `checkpoint2-demo` tag belongs
to the earlier team baseline. The current request authorizes pushing Đức's
branch after acceptance; consult the M4 evidence for the delivered commits.

The M1 interactive navigation CLI and demo remain available as
`python3 -m client.cli` and `python3 -m scripts.demo_m1`.
