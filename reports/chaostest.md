# Chaos test

Run 2026-12-23 15:59 UTC with `python scripts/chaostest.py`. The model is a local stand-in; the payment provider is the unmodified `mock_payments.py`.

Result: **pass**

| Check | Result |
|---|---|
| Every message was answered in the end | pass |
| Copies of a message always got the same reply | pass |
| Exactly one decision per message | pass |
| Every refund finished | pass |
| Provider holds exactly one refund per order, right amount | pass |
| Each refund was approved once and each customer told once | pass |

| Measured | Value |
|---|---|
| Random seed (`CHAOS_SEED`) | 60739 |
| Copies of the service | 2 |
| Messages | 28 |
| SIGKILLs | 6 |
| Database outages (3 s) | 1 |
| Redeliveries needed | 67 |
| Refunds paid | 14 |
| Payment attempts | 22 |
| Time to settle afterwards | 3 s |
