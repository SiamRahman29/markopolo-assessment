# Team plan: two weeks, two junior engineers

**Goal:** by day 10, one brand (ByteKart) uses the service with real customers, and staff can handle everything it passes to them.

The core already works: decisions, refunds and isolation between brands. What is missing is the part that connects it to people. That
work is useful, visible to the client, and cannot send money by mistake, so it suits the two of you. I take the money path.

| | Week 1 | Week 2 |
|---|---|---|
| **Junior A: messages** | Accept only signed webhook calls. Send the replies waiting in `outbound`, each one once. Connect the client's test channel. | Replay duplicate, late and missing messages through the channel. Move to the real one. |
| **Junior B: staff tools** | Replace shared tokens with a login per person. Let staff create a refund from a handover. | A page per brand with cost, speed, failures and waiting approvals. Alerts for the ones that matter. |
| **Me** | Daily comparison of our refunds with the provider's. Reviews. Weekly call with the client. | Run the trial, write the on-call guide, decide go or no-go. |

**Checkpoints.** Day 5: ByteKart's own staff start a trial, writing as customers on the test channel and approving refunds under their own names.
Day 8: we fix what they found. Day 10: real ByteKart customers, if every check has passed.

A staff refund touches money, so B and I design it together, and it goes through the existing approval and payment code.

## What we will not build

- **Photo checks and voice messages.** A person looks at the photo for now.
- **Partial refunds and exchanges.** They change the "one refund per order" rule that prevents double payment.
- **The 200-brand platform.** Three brands do not need it. We build it when the numbers do.
- **A higher automatic refund limit.** We need trial results before we discuss it.

If we run late, we drop the dashboard page first and keep its alerts. We never drop tests, the login or the daily comparison.

## How I will check your work

1. **Before code:** write half a page on what you will build, what could go wrong and how you will know. We talk for 15 minutes.
2. **Small pull requests,** about 300 lines at most, each with a test that failed before your change. I reply within half a day.
3. **The pipeline decides, not me.** Tests, evaluation, load and crash tests must pass. If you add a safeguard, add it to
   `scripts/sabotage.py`, which removes it and checks that a test notices.
4. **You show me it failing.** To finish a task, break something in front of me (stop the database, send a message twice) and show that
   the customer is still safe.
5. **I read every line** that touches money, customer data or permissions. You review each other's work first.

## How we work

We meet for 15 minutes each morning: what is done, what is next, what is stuck. **If you are stuck for 45 minutes, ask.** I pair with each of you twice a
week. If you break something, tell us straight away; we fix it together and add a test. By the end, each of you can explain and change the other's part.
