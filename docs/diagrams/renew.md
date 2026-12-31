# Renew

## How a batch is shared

```mermaid
flowchart LR
  N[("Renewal night<br/>up to 4,000")] -- "next 100" --> Q["Renewal batch"]
  Q --> T1["Task 1"] & T2["Task 2"] & T3["Task 3"] & T4["Task 4"]
  T1 & T2 & T3 & T4 --> L["Shared limit<br/>2 calls per second"] --> P["Platform"]
```

No task waits for the others before taking its next contract.

## What a task does with each case

```mermaid
flowchart TD
  T["Take the next contract<br/>APPROVED"] --> H{"Before<br/>01:55?"}
  H -- no --> N["stays APPROVED<br/>not sent"]
  H -- yes --> S["save SENDING"] --> P{"POST"}
  P -- "201" --> R["RENEWED"]
  P -- "timeout or 5xx" --> U["UNCERTAIN<br/>left for Resolve"]
  P -- "4xx" --> M["MANUAL_REVIEW"]
  P -- "429" --> W["back to APPROVED<br/>try again in a minute"]
```

[How Renew works inside](../DESIGN_DETAILS.md#renew)
