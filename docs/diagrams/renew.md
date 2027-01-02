# Renew

## How a batch is shared

```mermaid
flowchart LR
  N[("Renewal night<br/>up to 4,000")] -- "next 100" --> Q["Renewal batch"]
  Q --> T1["Contract 1<br/>its own task"] & T2["Contract 2<br/>its own task"] & T3["…"] & T4["Contract 100<br/>its own task"]
  T1 & T2 & T3 & T4 --> L["Our limit<br/>a POST every half second"] --> W["Gateway"] --> P["Platform"]
```

No contract waits for the answer of another. The limit decides when each one leaves. After the batch, the worker stops to look at what is in doubt: [why 100](../DESIGN_DETAILS.md#why-batches-of-100).

## What a task does with its contract

```mermaid
flowchart TD
  T["One contract, APPROVED<br/>waits for its turn"] --> H{"Before<br/>01:55?"}
  H -- no --> N["stays APPROVED<br/>not sent"]
  H -- yes --> S["save SENDING"] --> P{"POST"}
  P -- "201" --> R["RENEWED"]
  P -- "no clear answer:<br/>408, any 5xx<br/>or nothing in 35 s" --> U["UNCERTAIN<br/>left for Resolve"]
  P -- "any other<br/>4xx" --> M["MANUAL_REVIEW"]
  P -- "429, from<br/>the gateway" --> W["back to APPROVED<br/>for a later batch"]
```

[How Renew works inside](../DESIGN_DETAILS.md#renew)
