# The worker

One worker repeats this pass all day, always in the same order. Green: built. Grey: only in the design, with a file that says what it will do.

## One pass

```mermaid
flowchart TD
  S(["A pass starts"]) --> A
  A["1. Recover<br/>every pass"] --> B["2. Close<br/>every pass"]
  B --> C["3. Update recommendations<br/>every pass"]
  C --> D["4. Resolve<br/>23:00 to 01:55"]
  D --> E["5. Renew<br/>23:00 to 01:55"]
  E --> F["6. Sync<br/>once an hour<br/>02:00 to 23:00"]
  F --> G["7. Notify<br/>every pass"]
  G --> H["8. Discovery<br/>once an hour<br/>02:00 to 23:00"]
  H --> Q{"Did Renew<br/>have a batch?"}
  Q -- "yes: at once" --> S
  Q -- "no: wait a minute" --> S
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  classDef design fill:#eceff1,color:#222,stroke:#90a4ae
  class A,D,E built
  class B,C,F,G,H design
```

If it isn't its hour, a step does nothing and the pass goes on. Renew, Sync and Discovery work by batches of up to 100 calls, about 50 seconds, so none of them holds up the others for long. After each batch of Renew, Resolve can look at what is in doubt: [why 100](../DESIGN_DETAILS.md#why-batches-of-100). If Resolve gets no clear answer from the Platform, Renew doesn't send in that pass, and the worker waits a minute.

## What each step reads and writes

The steps never call each other. They share the cases in the database, and only four of them use the Platform.

```mermaid
flowchart LR
  CSV[/"Daily CSV"/] --> C["3. Update<br/>recommendations"] --> DB
  A["1. Recover"] <--> DB[("Cases and<br/>send attempts")]
  B["2. Close"] <--> DB
  PR["Pricing"] -- "approves" --> DB
  DB <--> D["4. Resolve"] -- "GET" --> PL["Platform"]
  DB <--> E["5. Renew"] -- "POST" --> PL
  DB <--> F["6. Sync"] -- "GET" --> PL
  DB <--> H["8. Discovery"] -- "GET" --> PL
  DB <--> G["7. Notify"] --> CU["Customers"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  classDef design fill:#eceff1,color:#222,stroke:#90a4ae
  class A,D,E built
  class B,C,F,G,H design
```

[What each step does, and why in this order](../DESIGN_DETAILS.md#the-worker-and-its-eight-steps)
