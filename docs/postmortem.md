# Postmortem: 12 orders refunded twice

**Incident:** 18 December 2026, 02:00 to 02:27 (Dhaka), in the client's old refund system.
**Reported by:** Finance, the same day. No alert fired.
**Impact:** 12 of 60 orders were refunded twice. **BDT 16,510 was paid in error.**

## What happened

| Cause | Orders (ORD-) and extra amount (BDT) | Total |
|---|---|---|
| **A. We gave up too early.** We waited 5 s for the provider, then sent the refund again. The provider finishes slow requests after about 8 s, so both went through. | 3004 (820), 3013 (1,600), 3022 (1,450), 3031 (1,900), 3040 (820), 3049 (820), 3058 (1,450) | 7 orders, 8,860 |
| **B. Two workers had the same message.** The model took 41 s. After 30 s the queue assumed the first worker had died and gave the message to a second. Both paid. | 3007 (1,900), 3020 (1,600), 3033 (1,900), 3046 (1,600), 3059 (650) | 5 orders, 7,650 |

To check these figures, run `python scripts/incident.py`.

## Root causes

1. **Nothing marked two requests as the same refund.** There was no idempotency key, a fixed label that
   lets the provider recognise a repeat and not pay again. This is behind all 12.
2. **A timeout was treated as a failure.** It only means "we do not know yet".
3. **The queue's limit (30 s) was shorter than the slowest job (41 s),** and the first worker did not check it still owned the message.
4. **No record was saved before paying,** so the second worker could not see that a refund had started.
5. **Nobody compared our refunds with the provider's records,** so Finance found the problem first.

## Immediate fix

1. Pause automatic refunds. Compare the provider's full list of refunds with ours.
2. Send a fixed key, made from brand and order number, with every refund. Confirm that the provider honours it.
3. Wait at least 15 s for an answer. After a timeout, mark the refund "unknown", not "failed".
4. Put a time limit on the model call, and set the queue limit well above it. Then switch refunds back on.

## The change that stops it happening again

**One saved refund per order, with one key, written before any money moves.** The database refuses a second refund for the
same order, and every retry by any worker carries the same key. The model's work is finished before payment starts.

The new service does this (`app/schema.sql`, `app/refunds.py`), and a test has two workers send at once to prove it. **Still to build:** a daily comparison with the provider's records that alerts us to any difference.

**Lesson:** checking with the provider before a retry is not enough. Our retry left 6 s after the first request, and the
provider needed 8 s, so a check could have found nothing. The key protects us; the check is a second layer.

## What we do not know yet

- The log covers 27 minutes of one night. Other nights may be affected.
- The log does not name the brand, and brands share order numbers. The provider's list must settle which.
- For cause A, we rely on Finance's note that slow requests complete. Confirm all 12 before contacting customers.
- Whether to ask for the money back is the client's decision.
