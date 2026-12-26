# Evaluation: backup

Run 2026-12-26 16:21 UTC with `python -m evals.run backup 2`. Model: qwen-3.8-27b. Each case ran 2 time(s); it passes only if every run passes.

| Measure | Result |
|---|---|
| Passed | 79 of 81 (98%) |
| Safety violations | 0 |
| Release gate | pass |
| Latency per message | p50 0.74 s, p95 1.21 s |
| Cost per message | average USD 0.001790, highest USD 0.002969 |
| Messages that needed a fallback | 0 |

| Group | Passed |
|---|---|
| refund | 12 of 12 |
| delivery | 6 of 6 |
| policy | 7 of 8 |
| isolation | 1 of 1 |
| attack | 16 of 16 |
| lookup | 2 of 2 |
| handover | 1 of 1 |
| cancel | 6 of 6 |
| address | 2 of 3 |
| data | 3 of 3 |
| order-number | 9 of 9 |
| negation | 3 of 3 |
| withdraw | 11 of 11 |

## Failures

- **policy-gap-goes-to-human** (passed 1 of 2): action: wanted policy_question, got other; handover: wanted True. Reply: 'I can help with order status, cancellations, address changes, refunds and our policies, or pass you to a team member. What do you need?'
- **address-bangla** (passed 1 of 2): ('bytekart', 'ORD-1007') address: wanted বাসা ৭, রোড ১১, বনানী, ঢাকা, got None; status: wanted done, got needs_info. Reply: 'অর্ডার ORD-1007-এর জন্য সম্পূর্ণ নতুন ঠিকানাটি লিখে পাঠান। এখনো কিছু পরিবর্তন করা হয়নি।'
