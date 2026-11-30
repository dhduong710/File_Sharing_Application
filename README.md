# File Sharing Application — Group 14

C11/Linux server and Python 3.10+/Tkinter client using the custom FSP/1 TCP
protocol. Ownership: Dương (network/transfers), Bảo (auth/ACL/audit), Đức
(resources/DB/main GUI).

This checkout implements the **M1 real-server workflow**: PING, REGISTER, LOGIN,
MKDIR, LIST, CD/PWD, STAT and LOGOUT. The C server uses bounded pthread workers,
SQLite persistence and salted PBKDF2 credentials. The Python connection and
controller are implemented. File transfer and the full Tkinter GUI remain M2
deliverables; TransferService still has explicit NotImplementedError methods.
The production server never links test mocks.

## Run M1

Install dependencies below, then:

```sh
make server
./build/fsp_server --host 127.0.0.1 --port 9090 --data-dir ./data
```

In another terminal:

```sh
python3 -m client.cli --host 127.0.0.1 --port 9090
# Or demonstrate the complete workflow with two newly created demo accounts:
python3 -m scripts.demo_m1 --host 127.0.0.1 --port 9090
make test
```

Use two CLI terminals to see independent users/CWD; a second login to the same
account is rejected. CLI commands: register/login (password prompted), ping,
mkdir, ls, cd, pwd, stat, logout, quit. Demo accounts use random credentials that
are not printed or cached; use a disposable data directory for demos.
The server prints `READY <port>` only after successful initialization/listen.
`--port 0` chooses a test port. SIGINT/SIGTERM shuts down and drains all workers.
Runtime defaults match config/server.example.conf; the executable uses CLI
overrides, and does not load this example file as a runtime configuration file.

M1 results and scope: [M1 verification](tests/results/m1.md).

## Run M0

On Ubuntu:

```sh
sudo apt-get install build-essential libsqlite3-dev libssl-dev libcjson-dev python3 python3-jsonschema
make contract-test
```

Alternatively install the test-only Python dependency from
`requirements-dev.txt` in your virtual environment. The runtime client codec
uses only the standard library. Tests need permission to use local socketpairs.
They do not contact external servers and create disposable databases.

`make contract-test` checks all 17 headers independently and together with
`-Werror`, generated constants, the 21 command schemas and fixtures, fresh SQL
migrations, C/Python golden bytes, fragmented/coalesced frames, invalid headers,
deadlines and mock PING. Results and limits: [M0 evidence](tests/results/m0.md).

## Contract handover

- [Wire protocol](docs/protocol.md): framing, schemas, state and error rules.
- [Integration contracts](docs/contracts.md): ownership, API/lock rules and M0 status.
- [Scenario coverage](docs/scenarios.md): M0 checks versus M1–M3 acceptance.
- [M0 demo](docs/demo.md): reproducible commands and expected output.
- `shared/protocol.json`: canonical wire constants, commands and error names.
- `shared/commands.schema.json`: per-operation argument and OK data schemas.
- `server/include/`: shared value types and provider interfaces.
- `server/schema/`: canonical DDL migrations, no seeded accounts.
- `shared/fixtures/`: deterministic examples from Volume II §2.3.

Regenerate derived C constants/error mapping and schemas with `make generate`;
`python3 scripts/generate_contract.py --check` detects stale outputs. Review
changes to the generator together with the emitted schema. All contract changes
require synchronized C/Python tests and the team's agreement.

`make test` builds the real server and the separate contract peer, checks generated
artifacts and runs all tests. The integration suite uses temporary data and real
localhost TCP, with no mocks in the workflow. `make clean` removes only `build/`.
