# If the worker goes down

```mermaid
flowchart LR
  A["The worker stops<br/>at 23:21"] --> B{"When is<br/>it back?"}
  B -- "before 01:55" --> C["RECOVER<br/>SENDING to UNCERTAIN"] --> D["RESOLVE<br/>looks 2 minutes later"] --> E["RENEW<br/>goes on until 01:55"]
  B -- "after 01:55" --> F["RECOVER<br/>SENDING to UNCERTAIN"] --> G["CLOSE<br/>APPROVED to EXPIRED"] --> H["SYNC, from 02:00<br/>UNCERTAIN to RENEWED<br/>or EXPIRED"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class C,D,E,F built
```

- **In green, what is built.** Close and Sync are only designed.
- **Close never touches an `UNCERTAIN` case:** its contract may exist. Only Sync can tell.
- **Back after 01:55, no POST leaves.**

[An example with figures](../DESIGN_DETAILS.md#if-the-worker-goes-down)
