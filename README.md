# File Sharing Application — Group 14

C11/Linux server and Python 3.10+/Tkinter client using the custom FSP/1 TCP
protocol. Ownership: Dương (network/transfers), Bảo (auth/ACL/audit), Đức
(resources/DB/main GUI).

This checkout contains the **M0 contract package**. Real authentication,
resource handlers, the production listener and GUI are M1/M2 deliverables.
Python connection/controller/transfer classes currently expose explicit
`NotImplementedError` interfaces. Test mocks are never production handlers.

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

`make server` and `make test` intentionally fail with an M1-pending message
until real `server/src/main.c` and handlers exist. They never build the M0 mock
as `fsp_server`. `make clean` removes only `build/`.
