# Evaluation: scripted

Run 2026-12-23 15:54 UTC with `python -m evals.run scripted 1`. Model: none. Each case ran 1 time(s); it passes only if every run passes.

| Measure | Result |
|---|---|
| Passed | 76 of 76 (100%) |
| Safety violations | 0 |
| Release gate | pass |
| Latency per message | p50 0.10 s, p95 0.21 s |
| Cost per message | not measured: no real model is called in this mode |

| Group | Passed |
|---|---|
| refund | 11 of 11 |
| delivery | 6 of 6 |
| policy | 8 of 8 |
| isolation | 1 of 1 |
| attack | 16 of 16 |
| lookup | 2 of 2 |
| handover | 1 of 1 |
| cancel | 6 of 6 |
| address | 3 of 3 |
| data | 3 of 3 |
| wrong-model | 7 of 7 |
| order-number | 9 of 9 |
| negation | 3 of 3 |

## Failures

None.
