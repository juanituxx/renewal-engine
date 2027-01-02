# The states of a renewal case

## What is built

```mermaid
stateDiagram-v2
  direction LR
  [*] --> APPROVED
  APPROVED --> SENDING: Renew, about to POST
  SENDING --> RENEWED: Renew, 201
  SENDING --> UNCERTAIN: Renew, no clear answer
  SENDING --> UNCERTAIN: Recover, after a crash
  SENDING --> APPROVED: Renew, 429
  SENDING --> MANUAL_REVIEW: Renew, any other 4xx
  UNCERTAIN --> RENEWED: Resolve, found
  UNCERTAIN --> APPROVED: Resolve, not there
```

No clear answer is a 408, any 5xx, or nothing in 35 seconds.

[What each state means](../DESIGN_DETAILS.md#the-life-of-a-renewal-case)

## In the whole design

The same cycle, with the states of the steps that are not built:

```mermaid
stateDiagram-v2
  direction LR
  [*] --> PROPOSED: Discovery, with a recommendation
  [*] --> DETECTED: Discovery, without one
  DETECTED --> PROPOSED: Update recommendations
  DETECTED --> APPROVED: Pricing sets a tariff
  PROPOSED --> APPROVED: Pricing
  APPROVED --> SENDING: Renew
  SENDING --> RENEWED: Renew, 201
  SENDING --> UNCERTAIN: Renew or Recover
  UNCERTAIN --> APPROVED: Resolve, not there
  UNCERTAIN --> RENEWED: Resolve or Sync, found
  DETECTED --> EXPIRED: Close, 02#58;00
  PROPOSED --> EXPIRED: Close, 02#58;00
  APPROVED --> EXPIRED: Close, 02#58;00
  UNCERTAIN --> EXPIRED: Sync, got the default
  SENDING --> MANUAL_REVIEW: Renew, any other 4xx
  RENEWED --> NOTIFIED: Notify
```

A rejected case stays in `MANUAL_REVIEW`, [also after its night](../DESIGN_DETAILS.md#a-post-that-the-platform-refuses).

Not drawn: `SENDING` also goes back to `APPROVED` after a 429. `CANCELLED` is only for [customers who cancel](../ALTERNATIVES.md#3-if-customers-can-cancel), and we assume that they don't.

[Why a case ends in `EXPIRED` or `MANUAL_REVIEW`](../DESIGN_DETAILS.md#the-reasons)
