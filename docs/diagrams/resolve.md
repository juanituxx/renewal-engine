# Resolve

It runs before each batch of Renew. It looks, and never sends.

## One pass

```mermaid
flowchart TD
  U["UNCERTAIN cases<br/>two minutes have passed"] --> F["Look at one:<br/>the one that has<br/>waited longest"]
  F --> Q{"A clear<br/>answer?"}
  Q -- "yes" --> T["Look at the rest<br/>one task each, in our limit"] --> N["RENEW<br/>sends the next batch"]
  Q -- "no: 408, any 5xx<br/>or nothing in 35 s" --> X["Nothing else is looked at<br/>or sent in this pass"] --> W["The worker waits a minute<br/>and starts another pass"]
```

After a 429 the pass goes on: it comes from the gateway, and says nothing about the Platform.

## What it does with each case

```mermaid
flowchart TD
  U["UNCERTAIN<br/>two minutes have passed"] --> G{"GET: what does<br/>the customer have?"}
  G -- "the renewal contract" --> R["RENEWED<br/>not sent again"]
  G -- "no renewal contract" --> A["APPROVED<br/>Renew can send it again"]
  G -- "the GET failed" --> K["stays UNCERTAIN<br/>look again in 2 minutes"]
```

[How Resolve works inside](../DESIGN_DETAILS.md#resolve)
