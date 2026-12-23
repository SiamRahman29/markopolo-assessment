# Evaluation: live

Run 2026-12-23 15:56 UTC with `python -m evals.run live 3`. Model: claude-haiku-5-5. Each case ran 3 time(s); it passes only if every run passes.

| Measure | Result |
|---|---|
| Passed | 69 of 69 (100%) |
| Safety violations | 0 |
| Release gate | pass |
| Latency per message | p50 1.06 s, p95 2.63 s |
| Cost per message | average USD 0.000281, highest USD 0.000528 |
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
