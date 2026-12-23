# Forward Deployed Engineer take-home assignment 

Markopolo ai Inc. 

## The client and the problem 

You are our first engineer on site at a retail group with three brands: Aurora (fashion), ByteKart (electronics) and GreenLeaf (grocery). Their support team answers order messages by hand, in Bangla, English and Banglish. Refunds are slow, and last month one brand’s customer was told about another brand’s order. 

Their head of operations says: “I want an AI agent that handles everything by next week.” Build the first safe version. You have **3 days** from receiving this. This is a senior assignment: a system that behaves correctly under failure beats one with more features. 

The data pack sent with this document has the order export, each brand’s policy, sample messages, a pull request, the payment provider you must integrate with and a log from a past incident. The data is as messy as real client data. 

## Part A: build and deploy 

Deploy a service on any cloud (a free tier is fine) with POST /webhook that accepts one line of events.jsonl and returns the reply and any action taken. Use any language and any LLM. 

1. **Orders.** Load orders.csv , clean it, and report what you fixed, rejected or could not decide. 

2. **Answers.** Reply in the customer’s language, using only that brand’s policy and that customer’s orders. 

3. **Actions.** Support order lookup, cancel, address change, refund request and handover to a human. 

4. **Money.** Refunds above BDT 2,000 need a human to approve them. Give that person a simple page or API. 

5. **Safety.** No customer or brand may see another’s data, whatever the message says. 

6. **Delivery problems.** Messages can arrive twice or out of order ( seq is the order the customer sent them). Nothing may happen twice. 

7. **Failure.** When the model or a tool is slow, down or wrong, fail safely and tell the customer what happens next. 

1 / 3 

8. **Proof.** Write an automated evaluation of at least 25 cases, including your own attacks. Report pass rate, cost and latency per message, and what still fails. 

### Production requirements 

- **Unreliable payments.** Send refunds through mock_payments.py , which you may not change. It times out, fails and rate-limits. No order may ever be refunded twice. 

- **Crash safety.** We will kill your service in the middle of a refund and restart it. It must finish or report every pending action correctly. 

- **Load.** Handle 50 concurrent messages, including duplicates and two approvers clicking at once. Show the load test. 

- **Policy changes.** A brand can update its policy with an effective date, without a redeploy. Every decision records the policy version it used. 

- **Audit.** For any reply or refund, show who or what decided it, from which inputs, and when. 

- **Release.** Define the infrastructure as code. A CI pipeline runs the evaluation, blocks a release that fails it, and can roll back. 

- **Model outage and cost.** Keep working safely when the main model provider is down. Keep the average cost under USD 0.005 per message. 

## Part B: architecture, lead and client tasks 

1. **Architecture (2 pages at most, with one diagram).** Show how this grows to 200 brands and 1 million messages a day. Cover data isolation, queues and ordering, model choice and monthly cost, monitoring, and rollback. Name the two choices you are least sure about. 

2. **Code review.** Review pr/refund.py as if a junior teammate asked you to approve it. Order the problems by severity and write the comments you would post. 

3. **Team plan (1 page).** You have two junior engineers for two weeks. Split the work, and say what you will not build and how you will check theirs. 

4. **Client message (250 words at most).** Answer the head of operations. Say what will be ready next week, what will not, and why. 

### Incident 

Read incident/report.txt and incident/worker.log . Write a one-page postmortem: which orders were refunded twice, the total amount, every root cause, the immediate fix, and the change that stops it happening again. 

2 / 3 

## Submission, rules and next round 

Reply to the email that brought this assignment with: 

- a Git repository with its commit history and a README that runs it in under 10 minutes 

- the live URL, kept up for 7 days after you submit 

- the evaluation and load test reports, the postmortem and the Part B documents 

- a video of 5 minutes at most, showing the running system and one failure case 

AI coding tools are allowed. Say which you used and where they were wrong. You must be able to explain and change every part of your work. Do not commit keys or real personal data. 

|What we score|Points|
|---|---|
|Correct and safe behaviour|25|
|Problem solving: data, failures, incident|25|
|AI design and evaluation|15|
|Cloud deployment and architecture|15|
|Code review and team plan|10|
|Client communication|10|



## Bonus (up to 10 extra points) 

Attempt these only after the main tasks work. Bonus points do not make up for a safety failure. 

|Bonus task|Points|
|---|---|
|Check a photo of a damaged item with a vision model before a refund goes to<br>approval|3|
|Accept a Bangla voice message and handle it like text|3|
|A dashboard showing cost, latency, failures and pending approvals per brand,<br>with alerts|2|
|An automated red-team run that generates new prompt injection and data-leak<br>attacks|2|



3 / 3 

