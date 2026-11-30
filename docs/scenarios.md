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


## M2 feature evidence

All 21 operations now execute through real C handlers. See tests/test_m2.py,
tests/test_gui_smoke.py, scripts/demo_m2.py and tests/results/m2.md. The M2 tests
cover empty/1/65536/65537-byte files, 100 MiB hash equality and bounded memory;
nested/empty folders and persisted retry manifests; wrong transfer IDs/offsets,
commit size/hash errors, abort/disconnect cleanup and ambiguous-commit STAT
reconciliation; all mutations, descendant ACL checks, shared aliases, search
and log pagination; ACL revocation during upload/download; source mutation,
local symlinks, and physical depth limits even through aliases.

The real two-client Tk test covers authentication, browser refresh, upload,
sharing, search/download, rename, activity and responsive cancellation with
session/cache clearing. Controller tests cover returning a partial folder
manifest after cancellation and preserving a verified result on late cancel.

These are feature-completion checks, not a blanket PASS for all S01–S26.
M3 still needs systematic fault injection at storage/publication crash points,
wall-clock idle/progress deadlines, database busy/disk-full, the full 10,000-node
and 10 GiB boundaries, plus the complete scenario-by-scenario acceptance record.
M4 needs the team's own clean builds, live review and release authorization.


## M3/M4 final acceptance

The current technical release resolves the earlier M2 omissions. The
scenario-by-scenario observed S01–S26 matrix, fault-injection scope, final
clean-clone run and 100 MiB demonstration are in tests/results/checkpoint2.md.
Tests use production deadline values; the separate slow target takes about
120 seconds. tests/faults/io_faults.c is loaded only by disposable hardening
fixtures, never linked into the production binary or used by the live demo.

M3 additionally fixes ENOSPC reporting, post-COMMIT response ambiguity,
pre-COMMIT metadata reply allocation, incompatible-name manifests/Tk display,
and Tk timer/callback cleanup. See tests/results/m3.md. Individual teammate
presentation/sign-offs remain a human rehearsal checklist, explicitly separate
from observed technical acceptance. The user will perform GitHub push.
