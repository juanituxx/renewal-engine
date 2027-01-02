# Deployment

What would run in staging and in production. In green, the worker. The engine, Pricing's API and its UI are three projects, each with its own releases.

```mermaid
flowchart LR
  PR["Pricing"] --> UI["Pricing UI"] --> API["Pricing's API"]
  API --> DB[("Postgres")]
  CSV["Daily CSV"] --> W["WORKER<br/>one, always on"]
  W <--> DB
  W --> GW["Gateway<br/>5 calls per second<br/>for the whole company"] --> P["Platform"]
  W --> N["Notification service"]
  C["External check"] -- "heartbeat?" --> W
  style W fill:#0a6b5e,color:#fff
```

In development each part runs alone, with the fake Platform in memory. In staging everything runs together, with a fake Platform over HTTP. Production starts in week 6 without POSTs. Then 20 real renewals a night, 100, and an average night of 550.

[How it is deployed](../DESIGN_DETAILS.md#deployment)
