# Checkpoint 2 acceptance record

As of 2026-11-30 (Asia/Saigon), implementation has reached M2. This is not a
checkpoint release acceptance or an all-scenarios PASS.

| Gate | Evidence/status |
| --- | --- |
| M0 | [Contract verification](m0.md); user confirmed group freeze; fsp-contract-v1 retained |
| M1 | [Real vertical slice](m1.md); UTF-8 password correction approved by the group |
| M2 implementation | [Feature, transfer and GUI results](m2.md); commits 28d9204 and 84e5332 |
| M2 group review | Not independently recorded; three-member sign-off remains with the team |
| M3 | Full P0/P1 acceptance matrix and systematic fault injection not yet completed |
| M4 | Team clean builds/live acceptance and checkpoint2-demo tag not yet completed |

For actual hashes, memory observations, test commands, environment and known
unrun cases, use the M2 report. For the live workflow, use docs/demo.md and
scripts/demo_m2.py. Do not infer scenario completion from a mocked contract test.
