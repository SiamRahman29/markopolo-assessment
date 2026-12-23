# Review of `pr/refund.py`: "Add refund endpoint"

**Request changes. Please do not merge this yet.**

Thank you for this. You put the approval limit before the payment, you thought about retries, and the function is short enough to
review properly. Those are good instincts. Refund code is hard because the network can fail *after* the money has moved, and
that is where most of my comments come from.

I ran your code against a stand-in for the payment provider and saw every blocker below happen. Comments are in order of severity.

## Blockers: these lose money or mix up customers

**1. Lines 8 and 21: the query ignores `tenant`.**
Our brands reuse order numbers: 61 of them exist in more than one brand. I refunded ByteKart's `ORD-1`, and Aurora's `ORD-1` was marked
refunded too. The first query can also read another brand's order. Last month a customer was told about another brand's order, so this matters to this client.
*Fix:* add `AND tenant = ?` to both queries.

**2. Lines 12–20: a retry can pay twice.**
If the connection drops after the provider has paid, we land in `except` and send again. I got three payments for one refund. The
old system retried like this on 18 December and paid seven customers twice ([postmortem](postmortem.md)).
*Fix:* send an `Idempotency-Key` header built from brand and order number, the same on every attempt. The provider then pays once.

**3. Lines 21–24: we report success when every attempt failed.**
After three failures the loop simply ends, and the code carries on to "refunded" and `ok`. The customer is told the money is
coming, and it never does.
*Fix:* mark the order refunded only after a 200. Otherwise save "unknown" or "failed" and let a worker or a person finish it.

**4. Line 15: the provider rejects this request.**
It expects `tenant`, `order_id` and `amount_bdt`. We send `order` and `amount`, and `mock_payments.py` answers 400 every time. Together
with comment 3, **every refund would say "ok" and nobody would be paid.** A test against `mock_payments.py` would have caught this.

**5. Line 8: we load the order but never look at it.**
`row` is not used. I could refund an order that does not exist, one already refunded, and BDT 1,999 on a BDT 900 order.
*Fix:* stop if there is no row, check the status, and take the amount from the order, not from the caller.

**6. Lines 7 and 10: the approval limit can be bypassed.**
- `approved` is whatever the caller says. Nothing records who approved.
- `approved=None` and `approved="false"` both skip the check, because neither equals `False`.
- `amount="nan"` passes, because `nan > 2000` is false. So do negative amounts.
- Two refunds of BDT 2,000 on one order pass, because we never add them up.

*Fix:* read the approval from a saved record with a name and a time. Allow one refund per order.

**7. Lines 8 and 21: SQL injection.**
`order_id` is pasted into the SQL. With `x' OR '1'='1` as the order number, the update marked **every order in the table** as refunded.
*Fix:* `db.execute("... WHERE tenant = ? AND order_id = ?", (tenant, order_id))`.

**8. Lines 3 and 23: the payment key is in the code and in the logs.**
Anyone who can read either could send refunds. This value is a placeholder. If a real key was ever here, tell me today and we will
replace it; nobody will be in trouble. Deleting the line is not enough, because git keeps the history.
*Fix:* read it from an environment variable and never print it.

## Must fix before release

**9. Nothing is saved before we pay (lines 14–22).** If the process dies between paying and `commit`, no trace is left and the next
request pays again. Save the refund first, then pay, then record the result.

**10. No timeout on line 14.** `requests` waits for ever by default, so one stuck call blocks the worker. The provider can take 12 s, so use 15 s.
A timeout means "we do not know", so retry only with the same key.

**11. `except Exception: pass` (lines 19–20).** This hides every error, including our own bugs. Catch `requests.RequestException` and log it.

**12. No wait between attempts.** A 429 means "slow down", and we send again at once. Wait longer each time. Do not retry a 400: it will never succeed.

**13. One SQLite connection shared by all threads (line 5).** `check_same_thread=False` turns off the warning, not the problem. One
request's `commit` can save another's half-finished work. Use one connection per request.

**14. No audit record.** We must be able to show who decided a refund, when, and under which policy version.

## Smaller points

- Use whole taka (`int`), not `float`, for money.
- Use the logger, not `print`.
- The title says "endpoint", but there is no route or login check yet.
- "Tested locally" does not tell me what you tried. Please add the tests to the pull request.

## How I would continue

1. Start with four failing tests: same order number in two brands, connection lost after payment, three failures in a row, and the
   same refund requested twice.
2. Make them pass by fixing comments 1 to 9.
3. Compare your version with [`app/refunds.py`](../app/refunds.py). It solves the same problem, and its first comment explains why it cannot pay twice.

This is a lot of comments. It says more about refunds than about you, and I should have pointed you to `app/refunds.py` before you
started. Let's pair on comments 2, 3 and 9, because they are one idea: **save it, pay with a fixed key, then record the result.**
