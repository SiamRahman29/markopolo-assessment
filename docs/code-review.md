# Review of `pr/refund.py`: "Add refund endpoint"

Hey, unfortunately there seem to be quite a few issues in this PR. I've detailed them the best I could, and some are critical.
Take some time with these and let me know if you have any questions or need any assistance. Also, if you need a walkthrough,
I'd be happy to jump on a call to discuss any of the points.

**DO NOT merge this without solving the issues.**

## Issues

These are in order of severity. I ran your code against a stand-in for the payment provider and encountered issues 2, 3, 4, 5, 7
and 9. Issues 8 and 13 come from an automated review.

**1. [Critical] Lines 8 and 21: SQL injection vulnerability.**
`order_id` is pasted into the SQL. If a user inputs `x' OR '1'='1` as the order number, the update would mark **every order in the
table** as refunded.
*Fix:* please pass query terms as parameters, like `db.execute("... WHERE tenant = ? AND order_id = ?", (tenant, order_id))`.

**2. [Critical] Lines 8 and 21: the query ignores `tenant`.**
Our brands reuse order numbers: 61 of them exist in more than one brand. I refunded ByteKart's `ORD-1`, and Aurora's `ORD-1` was marked
refunded too. The first query can also read another brand's order. Last month a customer was told about another brand's order, so this matters to this client.
*Fix:* add `AND tenant = ?` to both queries.

**3. [Critical] Lines 12–20: a retry can pay twice.**
If the connection drops after the provider has paid, we land in `except` and send again. I got three payments for one refund. The
old system retried like this on 18 December and paid seven customers twice ([postmortem](postmortem.md)).
*Fix:* send an `Idempotency-Key` header built from brand and order number, the same on every attempt. The provider then pays once.

**4. [Critical] Lines 7 and 10: the approval limit can be bypassed.**
- `approved` is whatever the caller says. Nothing records who approved.
- `approved=None` and `approved="false"` both skip the check, because neither equals `False`.
- `amount="nan"` passes, because `nan > 2000` is false. So do negative amounts.
- Two refunds of BDT 2,000 on one order pass, because we never add them up.

*Fix:* read the approval from a saved record with a name and a time. Allow one refund per order.

**5. [Critical] Lines 21–24: we report success when every attempt failed.**
After three failures the loop simply ends, and the code carries on to "refunded" and `ok`. The customer is told the money is
coming, and it never does.
*Fix:* mark the order refunded only after a 200. Otherwise save "unknown" or "failed" and let a worker or a person finish it.

**6. [Critical] Lines 3 and 23: the payment key is in the code and in the logs.**
Anyone who can read either could send refunds. Importantly, if a real key was ever here, please notify the team, because git keeps
the history. Deleting the line is not enough.
*Fix:* read secrets from environment variables and never print them.

**7. [High] Line 8: we load the order but never look at it.**
`row` is not used. I could refund an order that does not exist, one already refunded, and BDT 1,999 on a BDT 900 order.
*Fix:* stop if there is no row, check the status, and take the amount from the order, not from the caller.

**8. [High] Lines 14–22: nothing is saved before we pay.**
If the process dies between paying and `commit`, no trace is left and the next request pays again.
*Fix:* save the refund first, then pay, then record the result.

**9. [High] Line 15: the provider rejects this request.**
It expects `tenant`, `order_id` and `amount_bdt`. We send `order` and `amount`, and `mock_payments.py` answers 400 every time. Together
with comment 5, **every refund would say "ok" and nobody would be paid.** A test against `mock_payments.py` would have caught this.

**10. [High] Line 14: no timeout.**
`requests` waits for ever by default, so one stuck call blocks the worker.
*Fix:* the provider can take 12 s, so use 15 s. A timeout means "we do not know", so retry only with the same key (see comment 3).

**11. [Medium] Lines 19–20: `except Exception: pass`.**
This hides every error, including our own bugs.
*Fix:* catch exceptions and log them following the logging conventions.

**12. [Medium] Lines 12–20: no wait between attempts.**
We could be hitting rate limits and getting a 429, which means "slow down", but we send again at once. Also, if we hit a 400 there
is no point in retrying.
*Fix:* wait longer between each retry to give the payment service time to be ready, and handle the 400 separately.

**13. [Medium] No audit record.**
We must be able to show who decided a refund, when, and under which policy version.

## Smaller points [Low]

- Use whole taka (`int`), not `float`, for money.
- Use the logger according to the conventions, not `print`.
- Use a constant to store the number of retry attempts instead of hardcoding them and put all constants in one place according to conventions.
- The title says "endpoint", but there is no route or login check yet.
- "Tested locally" does not tell me what you tried. Please add the tests to the pull request.

## How I would continue

1. Start with four failing tests: same order number in two brands, connection lost after payment, three failures in a row, and the
   same refund requested twice.
2. Make them pass by fixing comments 1 to 12.
3. Compare your version with [`app/refunds.py`](../app/refunds.py). It solves the same problem, and its first comment explains why it cannot pay twice.

This is a lot of comments. It says more about refunds than about you, and I should have pointed you to `app/refunds.py` before you
started. Try to follow this idea: **save it, pay with a fixed key, then record the result.**
