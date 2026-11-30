# M0 contract demonstration

1. Install dependencies in README, then run `make contract-test`.
2. Show protocol.json, the PWD 42-byte fixture and DATA ABC fixture in
   shared/fixtures/frames.json. Both C and Python reproduce those literal bytes.
3. Show test output for 17 headers, 21 schemas, fresh migrations and mock PING.
   The peer is `build/contract_peer`, using local socketpairs and real net/frame
   primitives; it is explicitly a test harness, not `build/fsp_server`.
4. Show `client/connection.py`, controller.py and transfer.py to consumers:
   signatures are ready to implement and currently raise NotImplementedError.
5. Review docs/contracts.md with all three owners, record confirmation, then
   create the annotated `fsp-contract-v1` tag on the reviewed commit.

The runtime listener/GUI/full feature demo from Volume I §7 belongs to later
gates. `make server` reports M1 pending at this stage instead of running mocks.
