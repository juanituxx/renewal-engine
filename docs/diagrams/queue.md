# The queue

```mermaid
flowchart LR
  Q[("THE QUEUE: APPROVED<br/>sent fewer times first")] -- "next 100" --> N["RENEW<br/>4 tasks, POST"]
  N -- "201" --> R["RENEWED"]
  N -- "no answer" --> U["UNCERTAIN<br/>waits 2 minutes"]
  U --> S["RESOLVE<br/>looks, GET"]
  S -- "it is there" --> R
  S -- "it isn't: back" --> Q
  classDef renew fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  classDef resolve fill:#8a4b08,color:#fff,stroke:#8a4b08
  class N renew
  class S resolve
```

- **Renew takes from the queue:** the contracts that were never sent go first, and then the ones sent fewer times.
- **Resolve puts back in the queue** only what it has looked for and not found. So everything in it can be sent safely.
- **A POST with no answer is not in the queue.** It waits as `UNCERTAIN` until Resolve looks.

Only one case returns without Resolve: after a 429 Renew puts the contract back itself, because the Platform didn't process the POST.

[Why it works this way](../DESIGN_DETAILS.md#the-queue-renew-takes-resolve-puts-back)
