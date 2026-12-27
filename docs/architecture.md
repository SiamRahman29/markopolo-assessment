# Growing to 200 brands and 1 million messages a day

One million messages a day is about 12 a second. I plan for peaks of 120 a second, ten times the average (an assumption, to be amended by real
traffic data). Each message takes 1 to 3 seconds, so about 250 are in progress at a peak. The volume is modest. The hard parts are keeping brands apart, keeping order, and never paying twice.

![Messages are saved, queued, decided by workers and recorded in Postgres; refunds are paid by separate workers](architecture.svg)

The rule stays the same as the current implementation: **the model reads, code decides**, but three things must change:

- Currently, the webhook holds a connection until the reply is ready. At scale it saves the message, answers at once, and the reply follows separately.
- Everything runs on one server. In production, we would use managed services on Google Cloud: Cloud Run, Pub/Sub and Cloud SQL (Postgres).
- The brand list is hardcoded (`app/config.py`). It becomes a db table, with CRUD features on the interface.

## Data isolation

All brands share one database. Every row carries its brand, and Postgres itself hides other brands' rows (row-level security), as it does today. If a developer forgets a
filter, the customer still sees nothing extra. We add:

- **A separate database login for each service.** Today one login can switch to any role. The message workers should be unable to read across brands.
- **Payment and channel keys per brand,** kept in a secret store.
- **A separate database** for a brand that is very large or whose contract demands it. The code is the same; only the address differs.
- **Limits per brand** on messages in progress and model spending. Today's limit of USD 5 a day covers about 18,000 messages, too few for a large brand.

## Queues and ordering

- Messages from one customer of one brand are handled one at a time. Different customers run in parallel. Pub/Sub does this with an "ordering key".
- The queue keeps the order in which messages *reach us*. The channel can still send them in the wrong order, so we keep checking `seq`.
- A queue can deliver twice. The unique event id in Postgres makes the second copy harmless.
- Refunds wait in their own table with their own workers. A slow provider delays refunds, not replies.
- After five failed attempts, a message goes to a person, so it cannot block that customer for ever.

## Model choice and monthly cost

Claude Haiku 5.5 fills in a small form for each message. It passed all 81 evaluation cases, three runs each, and 19 of 23 new messages that nothing was tuned for, with no safety violation. We have not tested whether a larger model would do better on those.

| Item | Per month | Basis |
|---|---|---|
| Claude Haiku 5.5, 30 million messages | USD 8,400 | Measured: USD 0.000281 per message |
| Backup model, for each full day of outage | USD 1,800 | Measured: USD 0.00179 per message |
| Database, workers, queue, logs | USD 3,000 to 7,000 | My estimate, not a quote. A 16-CPU database with a standby and 5 TB is about USD 3,300 at [list prices](https://cloud.google.com/sql/pricing) |
| **Total** | **about USD 11,000 to 15,000** | About USD 0.0005 per message |

**The first limit we would hit is Anthropic's, not ours.** At 120 messages a second and about 1,900 input tokens each, we need 14 million tokens a minute. The highest
[standard limit](https://platform.claude.com/docs/en/api/rate-limits) is 10 million. About 1,600 of those tokens are identical in every message, and cached tokens do not count, so prompt
caching should solve this and cut the cost. We must test it, and agree higher limits with both model providers before we need them.

## Monitoring

| Signal, per brand | Alert when | Who acts |
|---|---|---|
| Our refunds compared with the provider's, daily | Any difference | On-call engineer, at once |
| A refund whose result is unknown | Older than 15 minutes | On-call engineer, at once |
| Oldest message waiting | Over 60 seconds | On-call engineer, at once |
| Replies made without a model | Over 5% in 10 minutes | On-call engineer, at once |
| Approvals waiting | Over 4 working hours | The brand's support lead |
| Handover rate, cost per message | Double the usual week | Product team, next day |

Each week people label a sample of real messages, with names and numbers removed. The mistakes become new evaluation cases.

## Rollback

- **Release in steps:** our test brand, then 5% of brands, then all. An alert stops the release and returns to the previous version.
- **Code, prompt, model and policy each have a version,** so we can undo one without the others. Every decision records the policy version today; we add the rest.
- **Database changes only add.** The previous release must always be able to run on the new database.
- **Two switches per brand, no release needed:** "no automatic refunds" and "send everything to people". Money already sent cannot be rolled back, so we stop first and investigate second.

## The two choices I am least sure about

**1. One shared database for most brands.** It is cheap and simple to run, but one bad change or one overload affects everyone. I would change my mind if a restore is taking too long or there are latency/cost related issues. *Cheap test:* load a copy with 200 brands and a year of messages, then time a restore and run the isolation tests.

**2. One small model for every brand.** Our 81 cases are ones we wrote, for three shops. Other brands will have other products, dialects and spelling. I would change my mind if
people disagree with the model on more than 2% of real messages. *Cheap test:* have people label 500 real messages from five new brands before launch, and try a larger model on the ones it gets wrong.
