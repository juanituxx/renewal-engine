# Resolve

It runs before each batch of Renew. It looks, and never sends.

```mermaid
flowchart TD
  U["UNCERTAIN<br/>two minutes have passed"] --> G{"GET: what does<br/>the customer have?"}
  G -- "the renewal contract" --> R["RENEWED<br/>not sent again"]
  G -- "no renewal contract" --> A["APPROVED<br/>Renew can send it again"]
  G -- "the check failed" --> K["stays UNCERTAIN<br/>look again in 2 minutes"]
```

[How Resolve works inside](../DESIGN_DETAILS.md#resolve)
