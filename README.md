# Support agent for Aurora, ByteKart and GreenLeaf

The endpoint `POST /webhook` takes one line of `events.jsonl` and returns the reply and the action taken.

**Live URLs:** [playground](https://34-9-53-91.sslip.io/playground), [approvals page](https://34-9-53-91.sslip.io/approvals),
[API reference](https://34-9-53-91.sslip.io/docs).
The approval page requires a staff token which can be found in the submission email.

The live site is hooked up to both real models, Claude and the Cerebras backup, and the credit comes out of my own pocket.
Please test it properly, but go easy: no order can be refunded twice, and neither can my API bill.

In the playground you can interact with the agent as a customer and see its responses. It uses the live `/webhook` endpoint, so order changes
and refund requests are saved. To send a sample event from the command line instead:

```sh
head -1 data/events.jsonl | curl -s https://34-9-53-91.sslip.io/webhook -H 'content-type: application/json' -d @-
```

**The model reads; code decides.** A model (Claude Haiku 5.5, with Qwen on Cerebras as backup) turns a message into a
small form: intent, order, reason, topic. It has no tools, sees one customer and one brand, and writes nothing a
customer sees. Code checks every field against that customer's own orders and the brand's versioned rules, then acts.
Replies are fixed templates and wording each brand has approved, in English, Bangla and Banglish. If the policy or the
data does not settle a question, a person decides.

## Part B and the incident

| Document | PDF |
|---|---|
| [Architecture](docs/architecture.md) for 200 brands and 1 million messages a day | [PDF](docs/pdf/architecture.pdf) |
| [Code review](docs/code-review.md) of `pr/refund.py` | [PDF](docs/pdf/code-review.pdf) |
| [Team plan](docs/team-plan.md) for two weeks | [PDF](docs/pdf/team-plan.pdf) |
| [Client message](docs/client-message.md) | [PDF](docs/pdf/client-message.pdf) |
| [Postmortem](docs/postmortem.md) of the double refunds; `python scripts/incident.py` recalculates its figures | [PDF](docs/pdf/postmortem.pdf) |

## Running it locally

You need Docker.

```sh
cp .env.example .env        # set ANTHROPIC_API_KEY, and CEREBRAS_API_KEY for the backup
docker compose up -d --build --wait
head -1 data/events.jsonl | curl -s localhost:8000/webhook -H 'content-type: application/json' -d @-
```

Playground: <http://localhost:8000/playground>.
Approvals page: <http://localhost:8000/approvals>, token `dev-rina` (all brands) or `dev-karim` (Aurora only).
API reference: <http://localhost:8000/docs>.

## How it works

```
message -> store (unique event id) -> wait for earlier seq -> model fills form (Claude, else backup, else keywords)
        -> ONE transaction as customer_session: decide, change order, create refund, audit, save reply
approved refund -> worker: ask provider "already paid?" -> send with a fixed key -> record -> notify customer
```

| Requirement | How it is met | Where |
|---|---|---|
| Isolation | Postgres row-level security: a message runs as a role that sees one brand and one phone | `app/schema.sql`, `app/db.py` |
| Same order id in two brands | Orders are keyed by (brand, order id). "Not found" and "not yours" get the same reply | `app/engine.py` |
| Duplicates | Event id is unique per brand; a copy gets the stored reply with `"duplicate": true` | `app/service.py` |
| Out of order | A message waits up to 2 s for a missing predecessor. A late message never cancels or changes an order, unless all that followed it was "please" or "thank you" | `app/service.py` |
| No double refund | One refund row per order, one key per order, look up before every send, timeout means "unknown" | `app/refunds.py` |
| Human above BDT 2,000 | Checked in code and by a database constraint | `app/schema.sql` |
| Two approvers | A conditional update: one wins, the other gets HTTP 409 with who decided | `app/main.py` |
| Crash | All work is stored before it starts. Leases expire and another worker resumes | `app/service.py`, `app/refunds.py` |
| Policy change | `POST /api/policies` with `effective_from`. The version in force when the message was sent applies. An upload is refused if a time limit in its rules is not in the text with the same unit, or if its wording has other numbers | `app/policies.py` |
| Audit | `GET /api/audit?order_id=` or `event_id=`, `refund_id=`. The table is append-only | `app/schema.sql` |
| Model outage | Claude, then a second provider, then keywords: lookups work, every refund needs a person, cancel and address change are handed over | `app/model.py`, `app/engine.py` |
| Wrong order | A typed number that is not the customer's order is never guessed at. If the model thinks another order is meant ("keep ORD-1031, cancel the other one"), we ask. "Don't cancel" is never a cancellation | `app/engine.py`, `app/text.py` |
| Changed minds | "Don't refund, I will keep it" is added to the pending refund, with or without a model. Approving without having read it gets HTTP 409 (`withdrawals_seen` says how many were read). If the money or the order has already moved, a person follows up | `app/engine.py`, `app/main.py` |
| Return condition | A refund without a person needs the customer's own words ("unworn, tags on"), or "yes" to our question. The model's opinion is not enough, and "I wore it" outweighs both | `app/text.py` |
| Cost | One small call per message, a daily limit per brand and an hourly message limit per customer | `app/model.py` |

Replies that finish after the webhook call has ended (refund results, crash recovery) are in `GET /api/outbound`.

## Results

| Report | Result |
|---|---|
| [Order cleaning](reports/orders_cleaning.md) | 185 rows, 184 loaded, 1 duplicate rejected, 28 values undecided |
| [Evaluation, Claude](reports/eval_live.md), each case 3 times | 81 of 81 (100%), no safety violations. p50 1.14 s, p95 2.67 s. Cost: average USD 0.000281, highest USD 0.000587 |
| [Evaluation, backup model alone](reports/eval_backup.md), each case twice | 79 of 81 (98%), no safety violations. p50 0.74 s, p95 1.21 s. Cost: average USD 0.001790, highest USD 0.002969 |
| [Evaluation, new messages](reports/eval_heldout.md), Claude, run once and nothing tuned to pass | **19 of 23 (83%)**, no safety violations. The better guide to real use |
| [Evaluation, no model at all](reports/eval_outage.md) | 81 of 81 (100%); 19 of them check only that nothing unsafe happens |
| [Evaluation, scripted model](reports/eval_scripted.md), including one that is wrong | 93 of 93 (100%) |
| [Load test](reports/loadtest.md) | 50 at once, 20 of them duplicates, two approvers per refund: pass. 1.95 / 3.81 / 4.06 s (p50 / p95 / max) |
| [Crash test](reports/crashtest.md) | Killed with 3 paid but unrecorded; every refund paid once |
| [Chaos test](reports/chaostest.md) | Two copies, 6 kills and a database outage: every message answered, every refund paid once |
| [Sabotage test](reports/sabotage.md) | 30 of 30 removed safeguards noticed by the tests |

On the live server (e2-micro, real Claude calls, 23 December 2026):

| Check | Result |
|---|---|
| 50 messages at once, 20 of them duplicates | All answered. 4.8 / 5.5 / 5.6 s (p50 / p95 / max), measured from outside |
| Two approvers at once on each of 16 refunds | One wins, the other gets HTTP 409 |
| Service killed with 4 refunds paid but unrecorded | All 16 paid once and each customer told once, 28 s after the restart |
| Rollback to the previous release, then forward again | Live after 46 s and 36 s from the request. Stored messages kept |

What still fails, and how each figure was measured, is in the reports. The model stand-in in the load, crash and chaos
tests is local, so their latency is not Claude's; the live report has that.

## Develop and test

You need [uv](https://docs.astral.sh/uv/) and a local Postgres:

```sh
docker run -d --name support-dev-pg -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:55432:5432 postgres:16-alpine
uv run pytest -q
uv run python -m evals.run scripted     # or: outage, live 3, backup 2, heldout (the last three need keys and cost money)
uv run python scripts/loadtest.py
uv run python scripts/crashtest.py
uv run python scripts/chaostest.py
uv run python scripts/sabotage.py       # removes each safeguard in turn; every removal must be noticed
uv run python -m app.cleaning data/orders.csv reports
```

Each uses its own database, so they can run side by side. The evaluations erase databases ending in `_eval`; the
load and crash tests replace those ending in `_test`.

## Deploy and roll back

`infra/main.tf` defines one always-on free-tier VM on Google Cloud that runs `compose.yaml`. `.github/workflows/release.yml`
runs every suite above except `heldout`, on both models, then builds and deploys. Any failure stops the release.

A release that does not become healthy is replaced by the previous one. A manual rollback is the same
workflow run with `rollback_to` set to an earlier commit. Schema changes are additive, so an older release still runs.

## Decisions where the brief or the data was unclear

- **Aurora's policy contradicts itself.** The 15 November notice replaces the 7-day rule, so it is stored as version 2.
  A saree counts as a sale item if it was *ordered* in December.
- **There is no delivery date in the export.** A return is automatic only if even the order date is inside the window.
  Otherwise a person checks.
- **Damage claims always go to a person at Aurora**, because the policy requires a photo and the webhook carries text only.
- **Policies say nothing about refunds after cancelling a prepaid order.** The order is cancelled and a person approves the refund.
- **Aurora has no cancellation or address rule**, so those requests go to a person.
- **An order is refunded once, in full.** Partial refunds and exchanges go to a person.
- **Small refunds cannot add up past the limit.** After BDT 2,000 of automatic refunds to one customer in 30 days, a
  person decides.

## Known gaps

- **The webhook trusts `from`.** Anyone who can call it can claim any phone number. A shared secret
  (`WEBHOOK_TOKEN`) is supported but off, so that sample events can be posted as they are.
- **It also trusts `sent_at`.** A caller who backdates a message can make an old order look returnable, for refunds up to
  BDT 2,000. We do not compare it with our clock, because the sample events have fixed dates.
- The policy upload compares numbers, not meaning. Text that forbids cancelling with a rule that allows it is accepted, so the
  author must check that the two agree.
- "Cancel it, I don't need it" in Bangla or Banglish can be read as "don't cancel". We then ask, and change nothing.
- The mock provider keeps its records and keys in memory. If *it* restarts between a timeout and our next look-up, no
  client can tell that the money moved.
- "Unworn, with tags" is the customer's word. Refunds up to BDT 2,000 rely on it. The check looks for common phrases in
  three languages; a phrase it does not know goes to a person.
- What failed on new messages: "can you bring the order back?" after a cancellation, "are you open on Fridays?" and a
  customer with a lost SIM got the general help reply instead of a person.
- "Why have you not refunded me?" in Banglish can be read as "don't refund". The refund stays pending and the approver sees
  the message, but the customer gets an odd reply.
- Staff cannot yet create a refund themselves after a handover, and staff tokens are shared secrets, not a login.
- Messages and phone numbers are kept with no deletion schedule. During a Claude outage, message text also goes to
  Cerebras, which needs the client's agreement. Without `CEREBRAS_API_KEY` the service skips that step.
- The Cerebras price is from third-party listings, not from a bill.
- One copy of the service runs, so a release or rollback interrupts it briefly (health checks failed for part of the
  switch). The channel must resend a message that got no answer; resending is safe.
- After a crash, unfinished work resumes when its lease ends, within about 50 seconds.

## AI tools

Built with Claude Code. Its first version passed all of its own 49 tests and was still wrong in ways later attacks found:

- "ORD-1005ta cancel koro" cancelled a *different* order, because a letter after the number hid it from the parser.
- A model answer of "return a saree within 10 days" passed the check, because 10 is in the policy, but not for sarees.
  The model no longer writes answers.
- Three safeguards could be removed without any test failing. `scripts/sabotage.py` now checks for that.
- A load and a crash report were invalid: they had talked to a payment provider left running by an earlier test. The
  test harness now refuses occupied ports and checks that the provider starts empty.
- "Keep ORD-1031. Cancel the other one." cancelled ORD-1031, every time. The model had usually understood; the code trusted the only
  number typed. The evaluation scored 100%, because no case named one order and meant another.
- A customer who wrote "please don't refund, I will keep it" got the general help reply, and the approver never saw the
  message. After a cancellation, "sorry, don't cancel" could get "Nothing has been changed". All 69 cases passed, because
  none of them asked what happens when a customer changes their mind.
- A draft of the Part B documents promised the client real customers a week earlier than the team plan did, and cited a price
  example that was not on the linked page. Both were corrected.
