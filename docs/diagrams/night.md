# The day, hour by hour

```mermaid
flowchart LR
  A["Until 23:00<br/>Pricing approves<br/>and can change its mind"] --> B["23:00 to 01:55<br/>RENEW and RESOLVE<br/>Pricing can still approve"] --> C["02:00<br/>Platform's default<br/>Close: EXPIRED"] --> D["02:00 to 23:00<br/>Sync and Discovery<br/>a batch in each pass"] --> E["08:00<br/>alert if a customer<br/>has no contract"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class B built
```

- **Every contract has one renewal night,** the one that ends 30 days before its last day.
- **Pricing can approve until 01:55 too.** Renew finds the case in its next pass.
- **From 02:00 to 23:00, Sync and Discovery use the Platform.** They do a batch in each pass, like Renew. At 23:00 they stop, even if unfinished.

[Why these hours](../DESIGN_DETAILS.md#the-hours-2300-to-0155)
