# Sabotage test

Each row removes one safeguard from a copy of the code (`python scripts/sabotage.py`).

Noticed: **30 of 30**

| Safeguard removed | Noticed by |
|---|---|
| customers see only their own rows | tests |
| staff see only their brands | tests |
| large refunds need a person | tests |
| several small refunds need a person | tests |
| no guess when a foreign number is typed | evaluation |
| the model must agree with the typed number | evaluation |
| only a polite word may follow a request | tests |
| a wrong seq does not block for ever | tests |
| a request cannot be older than its order | tests |
| policy windows need the right unit | tests |
| 'do not cancel' is not a cancellation | evaluation |
| late messages change nothing | tests |
| no changes without a model | tests |
| addresses must be complete | evaluation |
| other people's data is refused | evaluation |
| a photo is needed where the policy says so | tests |
| ask the provider before paying | tests |
| the payment key never changes | tests |
| only one approver wins | tests |
| a reused event id is refused | tests |
| the policy in force on the day applies | tests |
| policy wording is checked | tests |
| only one worker takes a refund | tests |
| the customer must say the return condition | tests |
| "I wore it" outweighs a confirmation | tests |
| "yes" counts only after our question | tests |
| the approver has seen a withdrawal | tests |
| a withdrawal is noticed without the model | tests |
| a cancelled order is never called unchanged | evaluation |
| a message can add a withdrawal, nothing else | tests |
