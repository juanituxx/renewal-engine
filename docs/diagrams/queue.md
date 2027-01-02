# The queue

```mermaid
flowchart LR
  Q[("THE QUEUE: APPROVED<br/>sent fewer times first")] -- "next 100" --> N["RENEW<br/>POST, one task each"]
  N -- "429: back" --> Q
  N -- "201" --> R["RENEWED"]
  N -- "no clear answer" --> U["UNCERTAIN<br/>waits 2 minutes"]
  U --> S["RESOLVE<br/>looks, GET"]
  S -- "it is there" --> R
  S -- "it isn't: back" --> Q
  classDef renew fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  classDef resolve fill:#8a4b08,color:#fff,stroke:#8a4b08
  class N renew
  class S resolve
```

- **Renew takes from the queue:** the contracts that were never sent go first, and then the ones sent fewer times. It takes 100, and then stops so that Resolve can look at what is in doubt: [why 100](../DESIGN_DETAILS.md#why-batches-of-100).
- **Resolve puts back in the queue** only what it has looked for and not found. So everything in it can be sent safely.
- **A POST that got no clear answer is not in the queue.** It waits as `UNCERTAIN` until Resolve looks.

Only one case returns without Resolve. After a 429 Renew puts the contract back itself, at once: the gateway refused the POST, so nothing was created.

[Why it works this way](../DESIGN_DETAILS.md#the-queue-renew-takes-resolve-puts-back)
