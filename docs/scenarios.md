# Acceptance coverage

Volume I §6 is authoritative for S01–S26. M0 is a contract gate, not the complete
S01–S22 production gate. Current observed results are in tests/results/m0.md.

| M0 check | Scope |
| --- | --- |
| headers/types/constants | 17 headers standalone/together with -Werror; compiled constants/error names match JSON |
| command schemas | 21 pairs; missing/extra fields, guards, numeric/UTF-8 bounds, Entry/STAT semantics |
| JSON lexical behavior | Python codec rejects malformed Unicode, duplicates, NUL, floats/exponents, overflow, depth/trailing data |
| migration | Fresh DDL, repeat application, FK/unique/root/blob/ACL constraints, rollback and cascade |
| framing | C/Python golden bytes, 1/2/9 header fragments, coalesced frames, min/max bounds, truncation and absolute read deadline |
| mock PING | C/Python socketpair exchange; unsupported handlers reject; no production authentication |

S01/S21 have low-level framing coverage only. Full C request/state validation
and isolation of concurrent authenticated clients remain M1/M3 checks. S15
offset/checksum semantics need a real transfer context; the M0 DATA codec check
does not count as passing S15.

Dương's M2/M3 evidence must cover S02–S04, S14–S17, S20–S22 and integration with
S06–S10/S12. Include file sizes 0, 1, 65,536, 65,537 and 100 MiB, verified hashes,
bounded RSS, controlled disconnect after commit before reply, released
reservations, no partial final files, empty directories and manifest retries.

Auth/ACL/ops/search/GUI/P1 scenarios are NOT RUN at M0. Record actual PASS/FAIL/
NOT RUN per scenario at later gates; never substitute a mocked result. Fault
injection stays in tests. Production release may not link tests/mocks.

## M1 coverage

The real C server and Python client now pass the M1 workflow. Details and actual
commands are recorded in tests/results/m1.md. Integration tests cover account
uniqueness, password hashing, atomic duplicate-login rejection, independent CWD,
EOF cleanup, authenticated navigation, paging/guards, direct-grant anchor
boundaries, malformed request isolation and graceful shutdown of 32 workers.

S05 and S13 have real workflow coverage. S01/S06/S07/S12/S21 have supporting
coverage; this is not a claim that their complete transfer-related or timeout
acceptance criteria pass. Server idle expiration at 120 s has not been observed
in a wall-clock test; absolute I/O deadline and client slow-trickle/cancellation
tests exercise the timeout mechanisms. M1 startup tests verify staging/orphan
cleanup and fail-closed missing references, but do not claim full S23 crash
injection coverage. GUI layout, file transfer and complete S01–S22 remain M2/M3.
