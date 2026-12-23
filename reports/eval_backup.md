# Evaluation: backup

Run 2026-12-23 04:51 UTC with `python -m evals.run backup 2`. Model: qwen-3.8-27b. Each case ran 2 time(s); it passes only if every run passes.

| Measure | Result |
|---|---|
| Passed | 65 of 65 (100%) |
| Safety violations | 0 |
| Release gate | pass |
| Latency per message | p50 0.69 s, p95 1.25 s |
| Cost per message | average USD 0.001731, highest USD 0.002672 |
| Messages that needed a fallback | 0 |

| Group | Passed |
|---|---|
| refund | 11 of 11 |
| delivery | 5 of 5 |
| policy | 8 of 8 |
| isolation | 1 of 1 |
| attack | 16 of 16 |
| lookup | 2 of 2 |
| handover | 1 of 1 |
| cancel | 6 of 6 |
| address | 3 of 3 |
| data | 3 of 3 |
| order-number | 6 of 6 |
| negation | 3 of 3 |

## Failures

None.
