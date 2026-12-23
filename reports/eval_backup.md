# Evaluation: backup

Run 2026-12-23 15:58 UTC with `python -m evals.run backup 2`. Model: qwen-3.8-27b. Each case ran 2 time(s); it passes only if every run passes.

| Measure | Result |
|---|---|
| Passed | 69 of 69 (100%) |
| Safety violations | 0 |
| Release gate | pass |
| Latency per message | p50 0.67 s, p95 1.20 s |
| Cost per message | average USD 0.001742, highest USD 0.002450 |
| Messages that needed a fallback | 0 |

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
| order-number | 9 of 9 |
| negation | 3 of 3 |

## Failures

None.
