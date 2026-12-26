# Load test

Run 2026-12-26 16:22 UTC with `python scripts/loadtest.py`. The model is a local stand-in; the payment provider is the unmodified `mock_payments.py`.

Result: **pass**

| Check | Result |
|---|---|
| All 50 messages answered with HTTP 200 | pass |
| Every copy of a duplicate got the same reply | pass |
| One stored event and one decision per message | pass |
| Double clicks: exactly one approver wins each refund | pass |
| Every approved refund reached 'succeeded' | pass |
| Provider holds exactly one refund per order, right amount | pass |

| Measured | Value |
|---|---|
| Messages sent at once | 50 (30 different, 20 duplicates; model stand-in takes about 1.5 s) |
| Wall time for all 50 | 3.9 s |
| Latency p50 / p95 / max | 1.75 / 3.78 / 3.83 s |
| Refunds requested / waiting for approval | 12 / 12 |
| Payment attempts needed | 14 |
| Time to settle all refunds | 12 s |
