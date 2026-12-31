# The rate limit

The Platform accepts 5 calls per second from the whole company. A gateway reserves 2 for us, day and night, because the others are capped at 3:

```mermaid
flowchart LR
  A["Renewals"] -- "up to 2" --> G["Gateway<br/>5 calls per second"]
  O["All the other<br/>applications"] -- "up to 3 together" --> G
  G --> P["Platform"]
```

Over its quota, an application gets a 429 at once. The gateway never holds a request to send it later.

## If the limit is shared in another way

```mermaid
flowchart TD
  Q{"Of the 5 calls<br/>per second,<br/>what is ours?"}
  Q -- "2, reserved" --> A["WHAT WE ASSUME<br/>fixed rate<br/>Sync and Discovery in every pass"]
  Q -- "2, but the others can use<br/>what we leave" --> B["Same rate at night<br/>Sync and Discovery every hour"]
  Q -- "nothing: one limit<br/>for everybody" --> C["The rate adapts to the 429s<br/>Sync and Discovery every hour, or less"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class A built
```

Looking less often breaks nothing: it only delays what we learn. [What changes in each one](../ALTERNATIVES.md#three-ways-to-share-the-limit)

[Why it has to be so](../DESIGN_DETAILS.md#the-rate-limit)
