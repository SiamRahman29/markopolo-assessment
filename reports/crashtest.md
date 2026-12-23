# Crash test

Run 2026-12-23 04:58 UTC with `python scripts/crashtest.py`. The model is a local stand-in; the payment provider is the unmodified `mock_payments.py`.

Result: **pass**

| Check | Result |
|---|---|
| Killed while money had moved but was not recorded | pass |
| Killed while a customer message was half processed | pass |
| Every refund finished after restart | pass |
| Provider holds exactly one refund per order | pass |
| Each customer told exactly once | pass |
| The half-processed message was answered through outbound | pass |
| Redelivering it returns the stored reply | pass |

| Measured | Value |
|---|---|
| Refunds approved before the kill | 16 |
| Not finished at the kill | 12 |
| Paid at the provider but unrecorded at the kill | 4 |
| Time from restart to everything finished | 46 s |
