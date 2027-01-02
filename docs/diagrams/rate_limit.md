# The rate limit

The Platform accepts 5 calls per second from the whole company. They go through a gateway, and nobody guarantees us any of them. So we set our own limit, 2 per second:

```mermaid
flowchart LR
  A["Renewals<br/>our own limit: 2"] --> G["Gateway<br/>5 calls per second<br/>for the whole company"]
  G -- "429 if the 5<br/>are used up" --> A
  O["All the other<br/>applications"] --> G
  G --> P["Platform"]
```

After a 429, the contract goes straight back to the queue. The gateway never holds a request to send it later.

## If the limit is shared in another way

```mermaid
flowchart TD
  Q{"Of the 5 calls<br/>per second,<br/>what is ours?"}
  Q -- "nothing: one limit<br/>for everybody" --> A["WHAT WE ASSUME<br/>fixed rate: 2, our own limit<br/>429: back to the queue"]
  Q -- "nothing, and there are<br/>many 429s" --> C["The rate adapts<br/>to the 429s"]
  Q -- "2, reserved for us" --> B["The same code<br/>and a promise: a peak fits"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class A built
```

[What changes in each one](../ALTERNATIVES.md#three-ways-to-share-the-limit)

[Why 2, and why we need our own limit](../DESIGN_DETAILS.md#the-rate-limit)
