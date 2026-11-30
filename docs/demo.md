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

At the frozen M0 tag, `make server` reports M1 pending. The current checkout
supports the real M1 listener/client demo below; the full GUI/transfer demo
still belongs to M2/M4.

## M1 live demonstration

```sh
make server
./build/fsp_server --port 9090 --data-dir ./data
# Separate terminal, from repository root:
python3 -m scripts.demo_m1 --port 9090
```

Expected final line: `M1 DEMO PASS`. The script creates two disposable accounts,
checks PING, register/login, duplicate-login rejection, isolated directory/CWD,
logout and subsequent login. It uses real FspConnection and the production
server. It never prints the generated passwords. Repeat with CLI clients for
interactive inspection (`python3 -m client.cli --port 9090`).

Stop/restart the server to demonstrate persistence; the automated suite verifies
this and startup rejection of unknown schema versions/missing committed blobs.
Use a fresh data directory for a clean demo. M1 does not include transfer or
Tkinter panel demos, and headless controller tests are not visual GUI evidence.
