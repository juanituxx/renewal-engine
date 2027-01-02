# Renew and Resolve in depth

[DESIGN.md](../DESIGN.md) has the whole design in two pages. This document explains the steps that are built, Renew, Resolve and Recover, and where each number comes from. [ALTERNATIVES.md](ALTERNATIVES.md) says what would change if an assumption is wrong. The figures come from the simulation, `python simulate.py`, and the diagrams are in [docs/diagrams](diagrams).

| Part | What it answers |
|---|---|
| [The problem](#the-problem) and [what we assume](#what-we-assume) | What makes it hard, and what the solution depends on |
| [The engineering solution](#the-engineering-solution) | Which patterns it uses, and why |
| [The worker and its eight steps](#the-worker-and-its-eight-steps) | Who does what, when and in which order |
| [The life of a renewal case](#the-life-of-a-renewal-case) | The statuses, the reasons, and what happens to a rejected POST |
| [The queue](#the-queue-renew-takes-resolve-puts-back), [Renew](#renew) and [Resolve](#resolve) | How each one works inside |
| [If the worker goes down](#if-the-worker-goes-down) and [if the Platform goes down](#if-the-platform-goes-down) | What is lost, and how much time we have |
| [Batch, tasks, priority and cadence](#batch-tasks-priority-and-cadence) | What is done, and when |
| [Why these numbers](#why-these-numbers) and [the hours](#the-hours-2300-to-0155) | Where the 100, the 35 seconds and the 01:55 come from |
| [The rate limit](#the-rate-limit) | Our 2 calls per second, and the gateway that the whole company shares |
| [Deployment](#deployment) | The projects, the environments and how the real renewals are opened |

## The problem

A POST can end without a clear answer: a 408, any 5xx, or nothing in 35 seconds, when we hang up. In all three the contract may exist or not. This is what each answer means:

| What arrives | What it means | The case |
|---|---|---|
| 201 | Yes: the contract was created | `RENEWED` |
| **408, any 5xx, or nothing in 35 seconds** | **No clear answer: we don't know** | **`UNCERTAIN`** |
| 429 | The gateway refused it. It never reached the Platform | `APPROVED` |
| Any other 4xx | No: the Platform refused it, and created nothing | `MANUAL_REVIEW` |

In the code, each kind of failure is an exception in [api.py](../renewals/platform/api.py), and the second row is `NoClearAnswer`. The brief only mentions timeouts, but a Platform that breaks with a 500 may also have created the contract first.

If the POST were idempotent we would just send it again, but a second one creates a second contract.

So we can't repeat it blindly. And if we never repeated it, every customer whose POST was really lost would stay on the default tariff. What is left is to find out first, and repeat only what isn't there.

## What we assume

| We assume that… | So |
|---|---|
| The customer wants to go on | There are no cancellations to look for |
| Only we create renewals before 02:00 | Renew doesn't look before sending, and any renewal that Resolve finds is ours |
| A contract that isn't visible a minute after a timeout or a 5xx was never created | Every retry is safe |
| The 5 calls per second go through a gateway of the company, and nobody guarantees us any | We stop at 2, and after a 429 we try again |
| The Platform gives up after 30 seconds | A timeout of 35 |
| A call takes about 2 seconds | The times in this document. Slower calls [hardly change them](ALTERNATIVES.md#5-if-calls-are-slower) |

What can still go wrong is technical: a POST with no clear answer, a 429, a rejected POST or a crash. That is what the code and the tests cover.

### The assumption that makes retries safe

The brief says that a new contract can take up to a minute to appear, and that a POST can time out although its contract was created. We read it as: nothing is created after the timeout. We assume the same after a 5xx.

| Time | What happens |
|---|---|
| 23:00:00 | The POST leaves |
| 23:00:30 | The Platform gives up. If it was going to create the contract, it already has |
| 23:01:30 | If the contract exists, it is visible |
| 23:02:30 or later | Resolve looks. Two minutes: that one, plus one of margin |

If this is true, what Resolve sees is final, and the tenth retry is as safe as the first. That is why the only limit is 01:55. It is the first thing I would confirm with the Platform team.

## The engineering solution

It is a state machine saved in the database, that also works as a priority queue, with safe retries: Resolve puts a case back in the queue only when it knows that nothing was created.

| Pattern | What it is here | Where |
|---|---|---|
| Persisted state machine | Each case has a status, and a POST can only leave from `APPROVED`. After a crash the worker reads the status and goes on | [renewal_case.py](../renewals/models/renewal_case.py) |
| Work queue in the database | The queue is tonight's `APPROVED` cases. Each pass takes the next 100 | [the repository](../renewals/repositories/renewal_case.py) |
| Priority queue | The contracts sent fewer times go first, so a retry never takes the place of a first POST | The order of that same query |
| Safe retries | Resolve waits, looks, and returns the case to `APPROVED` only if the contract isn't there | [resolve.py](../renewals/steps/resolve.py), [decisions.py](../renewals/decisions.py) |
| Write the intention first | `SENDING` is saved before the POST leaves. After a crash, we know that there is something to check | [renew.py](../renewals/steps/renew.py), [recover.py](../renewals/steps/recover.py) |
| Tasks with a rate limit | Each contract has its own task, in Renew and in Resolve, and all the calls go through one limiter | [renew.py](../renewals/steps/renew.py), [resolve.py](../renewals/steps/resolve.py), [rate_limit.py](../renewals/platform/rate_limit.py) |

This is not "exactly once": no client can promise that alone. A POST may be sent more than once, but only one creates a contract, as long as [the assumption](#the-assumption-that-makes-retries-safe) is true.

**Why not a message queue.** Many of them can deliver a message twice, or retry on their own, and this POST can't take that. We would still need the status in the database.

## The words used here

| Word | In the code | What it is |
|---|---|---|
| Source contract | `source_contract_…` | The contract that ends. It is on the Platform before we do anything |
| Renewal case | `renewal_case` | Our work of renewing one source contract: a row in our database, with its tariff, its status and its POSTs |
| Renewal contract | `renewal_contract_…` | The new contract that we create on the Platform. It starts the day after the source contract ends |
| Customer contracts | `customer_contracts` | Every contract that the Platform shows for the customer: the answer to a GET |
| Send attempt | `SendAttempt` | One POST for a case, saved before it leaves |
| Follow-on contract | | The brief's word for any contract after the source one: ours or the default |

A case is for one source contract and its end date. It has its own `id`, the `source_contract_id` of the Platform, and a `renewal_contract_id` that is empty until the 201, or until Resolve finds the contract.

## The worker and its eight steps

A single worker runs all day and repeats the same pass. Diagrams: [the pass, and what each step reads and writes](diagrams/worker.md).

| Step | When it acts | Which cases it takes | What it does | How it leaves them |
|---|---|---|---|---|
| 1. [Recover](../renewals/steps/recover.py) **(built)** | Every pass | `SENDING`: a crash interrupted their POST | Marks them, so that Resolve looks before anything is sent again | `UNCERTAIN` |
| 2. [Close](../renewals/steps/close.py) | Every pass | Not approved or not sent when their night ends, at 02:00 | Gives them up, with [the reason](#the-reasons) | `EXPIRED` |
| 3. [Update recommendations](../renewals/steps/update_recommendations.py) | Every pass | Those that Pricing can still decide on | Reads the CSV of the day and saves the recommended tariff. Never touches the approved one | `PROPOSED`, or `DETECTED` if there is no recommendation |
| 4. [Resolve](../renewals/steps/resolve.py) **(built)** | From 23:00 to 01:55 | `UNCERTAIN`, two minutes later | Looks if the contract was created. Never sends | `RENEWED` or `APPROVED` |
| 5. [Renew](../renewals/steps/renew.py) **(built)** | From 23:00 to 01:55 | `APPROVED`, due tonight | Sends the POST. The only step that does | `RENEWED`, `UNCERTAIN` or `MANUAL_REVIEW`. Still `APPROVED` after a 429 |
| 6. [Sync](../renewals/steps/sync.py) | Once an hour, from 02:00 to 23:00 | Not confirmed as renewed | Finds out which contract each customer really has | `RENEWED` or `EXPIRED`. A rejected one stays in `MANUAL_REVIEW` |
| 7. [Notify](../renewals/steps/notify.py) | Every pass | With a notice waiting | Tells the customer the tariff that was applied, ours or the default | `NOTIFIED`. If it was the default, as it was |
| 8. [Discovery](../renewals/steps/discovery.py) | Once an hour, from 02:00 to 23:00 | Contracts that end in 31 to 45 days | Opens a case for each one | `PROPOSED` or `DETECTED` |

The steps never call each other: they share the cases in the database. The five that aren't built have a file that says what they will do, and the worker already calls them in their place.

If Renew had a batch, the next pass starts at once. If not, the worker pauses for a minute: another pass at once would only ask the database the same again. It also pauses when [Resolve gets no clear answer](#resolve), because then Renew doesn't send.

- **Why a single worker.** One process can already use our 2 calls per second. A second one would barely help, and could send the same contract. The price is that no other step runs while Renew sends a batch.
- **Why Sync and Discovery start at 02:00.** Renew has finished, so our 2 calls per second are free. We don't know when the Platform's job ends: if Sync looks too early and there is no contract yet, it looks again an hour later.

**Why this order.** First clear up what has already happened, then send, and leave for the end what isn't urgent:

- Recover goes first. When a pass starts nothing is being sent, so a case still `SENDING` can only come from a crash.
- Resolve goes before Renew, so a contract that it gives back can be sent in the same pass. And if the Platform isn't answering, we know it before sending more.
- Sync goes before Notify, so a customer can be told in the same pass. Whoever learns the applied tariff saves a notice with it, and Notify sends the ones waiting.

The order only makes things happen sooner. What prevents duplicates is the saved status: Renew only takes `APPROVED` cases, wherever it is in the pass.

**What Sync does.** Resolve asks what happened to a POST, to decide about a retry. Sync asks which contract the customer has in the end. It looks at the customers not confirmed as renewed: still `UNCERTAIN` at 01:55, rejected, or never sent. If there is no contract by 08:00, a person is alerted.

## The life of a renewal case

Diagrams: [the states built here, and the ones of the whole design](diagrams/states.md).

| Status | What we know | Who moves it on |
|---|---|---|
| `DETECTED` | It has no tariff yet | Update recommendations, or Pricing |
| `PROPOSED` | It has a recommended tariff | Pricing |
| `APPROVED` | It can be sent: no POST of ours has created a contract | Renew |
| `SENDING` | A POST is about to leave or in flight. If we crash now, the contract may exist | Renew, or Recover after a crash |
| `UNCERTAIN` | A POST left and we don't know if it created the contract | Resolve, two minutes later. After 01:55, Sync |
| `RENEWED` | The renewal contract exists, and we have its ID | Notify |
| `MANUAL_REVIEW` | A person has to look | Nobody: [it stays there](#a-post-that-the-platform-refuses) |
| `EXPIRED` | Our tariff was not applied | Nobody: it is the end |
| `NOTIFIED` | The customer has been told | Nobody: it is the end |

Two rules keep the cycle safe:

- **A POST only leaves from `APPROVED`,** and `SENDING` is saved first. So no crash can hide a POST.
- **A case only goes back to `APPROVED` when we know that nothing was created:** after a 429, or when Resolve looked and it wasn't there.

The steps built here use five statuses, from `APPROVED` to `MANUAL_REVIEW`. `CANCELLED` is only for [customers who cancel](ALTERNATIVES.md#3-if-customers-can-cancel).

### The reasons

`EXPIRED` and `MANUAL_REVIEW` say what happened, but not why. The reason does. Renew sets `POST_REJECTED`. The rest belong to Close and Sync, which aren't built.

| Reason | With | When | Who sets it |
|---|---|---|---|
| `NO_TARIFF` | `EXPIRED` | The model recommended nothing, and Pricing didn't set a tariff | Close |
| `NOT_APPROVED` | `EXPIRED` | Pricing didn't approve it by 01:55 | Close |
| `NOT_SENT` | `EXPIRED` | It was approved, but there was no time to send it, or to send it again | Close |
| `DEFAULT_APPLIED` | `EXPIRED` | Our last POST got no clear answer, and the customer has the default | Sync |
| `POST_REJECTED` | `MANUAL_REVIEW` | The Platform refused the POST | Renew |
| `NO_FOLLOW_ON` | `MANUAL_REVIEW` | There is no new contract by 08:00: the Platform's job failed. Sync goes on looking | Sync |

The other three can't happen if our assumptions are true. They are in the list because they would be needed if one is wrong:

| Reason | With | It would need that… |
|---|---|---|
| `DUPLICATE` | `MANUAL_REVIEW` | A contract is [created long after its timeout](ALTERNATIVES.md#b-it-can-be-created-at-any-time-or-nobody-knows), or somebody else renews the customer too |
| `UNKNOWN_FOLLOW_ON` | `MANUAL_REVIEW` | [Somebody else renews](ALTERNATIVES.md#4-if-renew-has-to-look-before-sending) the customer, on a tariff that is neither ours nor the default |
| `CANCELLED_AFTER_RENEWAL` | `MANUAL_REVIEW` | [The customer cancels](ALTERNATIVES.md#3-if-customers-can-cancel), and the renewal is still there |

### A POST that the Platform refuses

A 4xx other than 408 and 429 means that the Platform read the POST and said no: for example, because the tariff doesn't exist for that product. Nothing was created, so there is no risk of a duplicate. Sending the same again would get the same answer, so Renew doesn't repeat it: the case goes to `MANUAL_REVIEW` with the reason `POST_REJECTED`, and we alert.

**The case stays there, even after its night.** No step moves it: it doesn't go back to the queue, and it doesn't end as `EXPIRED`. So whoever reviews it always finds it in the same place, with its reason.

At 02:00 that customer gets the default, like any other without a renewal. Sync saves which tariff was applied, and Notify tells the customer. The status doesn't change. Sync waits until it sees the default, because that customer may have another problem on the Platform. Neither step is built.

A 401 or a 403 is different: the problem is our credentials, not that contract, so every POST of the night would fail in the same way. The HTTP client, which isn't built, has to tell them apart: stop, alert, and leave the case `APPROVED`.

## The queue: Renew takes, Resolve puts back

Diagram: [the queue](diagrams/queue.md).

- **[Renew](../renewals/steps/renew.py)** sends the POST and saves the result. Without a clear answer it saves `UNCERTAIN`, and no other contract waits for it.
- **[Resolve](../renewals/steps/resolve.py)** looks at each `UNCERTAIN` contract two minutes later, and decides whether it is renewed or can be sent again.

A normal renewal takes one call, because Resolve only looks when there is a doubt. The queue is not a separate thing: it is the cases that are `APPROVED` and due tonight. This is contract 21 in the simulation:

| Time | Who | What happens |
|---|---|---|
| 23:00:10 | Renew | Saves `SENDING` and sends the POST |
| 23:00:40 | Renew | The Platform gives up after 30 seconds: `UNCERTAIN` |
| 23:02:55 | Resolve | Looks, and it isn't there: back to `APPROVED` |
| 23:02:57 | Renew | In the same pass, sends the second POST |
| 23:02:59 | Renew | 201: `RENEWED` |

On a peak night, 80 of the first 4,000 POSTs time out, the 2% of the brief. Resolve finds 40 of them, because we assume that half create the contract. The other 40 are sent again, when all the rest have been sent once.

### Why two steps and not one

They could be one. I keep them apart because they answer different questions: Renew, which contracts can be sent; Resolve, what happened to the ones we sent.

- Only one place sends, and its queue only has contracts that can be sent.
- What had worked is closed in about three minutes, and never goes back to the queue.
- If the Platform behaves differently, Resolve changes, and not the way Renew sends.

What matters more is that nobody stands waiting. If Renew waited two minutes and retried by itself, its task would keep the whole batch open. I tried it with a temporary change that isn't included: a peak night ended at 00:55 instead of 23:47. The wait would also be lost in a crash, while `UNCERTAIN` is saved.

As a single step it would look like this, with the same calls:

```mermaid
flowchart TD
  T["Next contract"] -- "UNCERTAIN, and due" --> G{"GET: is the<br/>renewal there?"}
  T -- "APPROVED" --> P
  G -- "yes" --> R["RENEWED"]
  G -- "no" --> P["POST"]
  P -- "201" --> R
  P -- "no clear answer" --> U["UNCERTAIN"]
```

But the step that sends would also have to know which contracts can't be sent yet, and a mistake there would create a duplicate.

## Renew

Diagrams: [how a batch is shared, and what a task does with its contract](diagrams/renew.md).

| | What it is | Starts | Ends |
|---|---|---|---|
| **Renewal night** | Every contract due tonight, up to 4,000 | 23:00 | 01:55, the last moment to send |
| **Renewal batch** | The next 100 approved contracts, in memory: [why 100](#why-batches-of-100) | Once per pass | When all its tasks have finished |
| **Renewal task** | Sends one contract of the batch | With the batch. Then it waits for its turn in the rate limit | With its answer, or after 35 seconds without one |

This is how a batch starts, in the simulation. Each character is half a second, so a new POST leaves in each one. The dots are a POST that times out, and the x is a 429. Nobody waits for them, and the rest go on.

```
        0 s       5 s       10 s      15 s      20 s      25 s      30 s
C-1     ====
C-2      ............................................................
C-3       ====
C-4        ====
C-5         x
C-6          ====
C-7           ====
C-8            ====
C-9             ====
C-10             ====
C-11              ====
C-12               ====
```

### After a 429

**The contract goes straight back to the queue.** The 429 comes from the company's gateway, so the POST never reached the Platform and nothing was created. It isn't about that contract either: the gateway would have refused any other at that moment. So it doesn't wait, and it goes behind the ones sent fewer times. `send_attempts` keeps the 429 as `THROTTLED`.

**We keep trying, always at 2 calls per second.** A refused POST creates nothing, and trying again is how we get the turns that are free. It only takes one of our turns, so the time to send a night can be calculated:

**(contracts + 429s) ÷ 2** seconds

| 429s | Calculated, only sending | Simulated, the whole night | Last POST |
|---|---|---|---|
| None | 33 minutes | 47 minutes | 23:47 |
| 400 | 37 minutes | 51 minutes | 23:51 |
| 1,000 | 42 minutes | 57 minutes | 23:57 |
| 4,000 | 67 minutes | 80 minutes | 00:20 |
| 12,000 | 133 minutes | 147 minutes | 01:27 |
| 16,000 | 167 minutes | Doesn't fit | 237 not sent |

The simulated night goes from 23:00 to the last POST. The difference is what the batches add: each one waits for its last contract, and then Resolve looks. `python simulate.py --throttled 1000` shows one of them. The night is 175 minutes long, so a peak fits with up to about three 429s for each contract.

In real life they wouldn't come evenly. These are peak nights with temporary changes that aren't included:

| The gateway | 429s | Last POST |
|---|---|---|
| Has room | 0 | 23:47 |
| The other applications use 4.5 to 4.8 of the 5 calls, all night | Up to 3,526 | By 00:19 |
| Refuses everything for an hour, from 23:10 | 7,106 | 00:47 |
| Refuses everything for two hours | 14,211 | 01:47 |

All 4,000 are renewed in every one, and there are no duplicates. The cost is for the others: when the gateway is almost full, some of the turns that we get would have been theirs. That is why we stop at 2.

**Why there is no circuit breaker.** I tried one: after five 429s in a row it stopped the batch, and then sent one contract a minute until one got through. It saved refused calls, but the night ended at about the same time. If there were many 429s, the next step would be to [adapt the rate](ALTERNATIVES.md#if-there-are-many-429s-adapt-the-rate).

### Why it doesn't look before sending

With our assumptions there is nothing to see, and a GET before each POST would double the calls. It wouldn't prevent the duplicates of a timeout either: that is what Resolve is for. [ALTERNATIVES.md](ALTERNATIVES.md#4-if-renew-has-to-look-before-sending) says when it would have to.

## Resolve

Diagram: [what Resolve does with each case](diagrams/resolve.md).

At the start of each pass, before Renew sends the next batch, it takes tonight's uncertain contracts that have waited two minutes and does a GET for each one:

| What the GET shows | What Resolve does |
|---|---|
| The renewal contract | `RENEWED` |
| No renewal contract | `APPROVED`: back to the queue, after the ones that were never sent |
| Nothing: the GET failed | Stays `UNCERTAIN`, and looks again in two minutes |

**It looks at one first, the one that has waited longest.** What happens next depends on that GET:

| The first GET | The rest of the pass |
|---|---|
| Shows the customer's contracts | Resolve looks at the rest, with one task for each, like Renew. Then Renew sends its batch |
| No clear answer: 408, any 5xx, or nothing in 35 seconds | Nothing else is looked at or sent. The worker waits a minute, and the next pass asks again |
| 429, or any other 4xx | The same as the first row. Somebody answered, so the Platform may be working |

- **Why together.** On a normal peak night there are about two in each pass, and it makes no difference. When the Platform comes back after an outage there can be 200, and the night may be about to end.
- **Why one first.** Without it, Renew would go on sending while nothing works, and every POST would be one more doubt. I tried it with the Platform down for an hour from 23:10, on a peak night: 1,263 POSTs timed out, instead of 172.
- **It isn't a circuit breaker.** Nothing is counted or saved: each pass asks again, with a call that we had to make anyway.

What it doesn't see:

- **An outage before there is anything to look at.** Renew sends two batches first, or three if the answers are 500s that come at once. Resolve clears them up later.
- **An outage of the POSTs alone.** If the GETs work, Renew goes on sending. With the POSTs failing from 23:00 to 01:00, 5,580 of them timed out, but all 4,000 contracts were renewed by 01:48.
- **A single customer whose GET always fails.** Each time it goes first, that pass sends nothing. A peak night ended at 00:06 instead of 23:47.

## If the worker goes down

Nothing is lost, because the status of each case is saved. What changes is how much time is left. Diagram: [an outage](diagrams/outage.md).

This is a peak night in which the worker stops at 23:20:13, in the middle of a batch. I tried it with a temporary change that isn't included in `simulate.py`:

| Status when it stops | Cases | Back before 01:55 | Back after 01:55 |
|---|---|---|---|
| `RENEWED` | 1,823 | Nothing to do | Nothing to do |
| `APPROVED`, not sent | 2,167 | Renew sends them | Close: `EXPIRED`, with the reason `NOT_SENT`. They get the default |
| `UNCERTAIN`, timeouts waiting for Resolve | 4 | Resolve looks | Sync looks |
| `SENDING`, POSTs in flight | 6 | Recover marks them `UNCERTAIN`, and Resolve looks | Recover marks them `UNCERTAIN`, and Sync looks |

- **Back before 01:55, the night goes on where it was.** All 4,000 are renewed if it is back by 01:25, with no duplicates.
- **If it was down from 23:00,** Renew just starts late. A peak night fits if it is back by 01:05.
- **Back after 01:55, no POST leaves,** whether it is 01:57 or the next morning.
- **Close only expires the 2,167 that were never sent or were safely given back.** The other 10 may exist: here, 9 did and 1 didn't. Closing them too would tell 9 customers that they have the default when they have our tariff.
- **Sync finds out about those 10,** from 02:00. If it sees our renewal, `RENEWED`. If it sees the default, `EXPIRED` with the reason `DEFAULT_APPLIED`.

A POST that leaves after about 01:52 and times out ends the same way, without any crash: it is still `UNCERTAIN` at 01:55, and Sync finds out.

## If the Platform goes down

Renew and Resolve keep trying until 01:55. Nothing is sent twice: a POST with no clear answer leaves the case `UNCERTAIN`, and it only goes back to the queue when Resolve gets an answer and the contract isn't there.

```mermaid
flowchart LR
  A["RENEW<br/>POST, no clear answer"] --> B["UNCERTAIN"] --> C{"RESOLVE<br/>is the GET<br/>clear?"}
  C -- "no: nothing is sent<br/>in this pass" --> B
  C -- "yes, it isn't there" --> D["APPROVED<br/>back to the queue"]
  C -- "yes, it is there" --> E["RENEWED"]
```

This is a peak night of 4,000 in which no call gets an answer from 23:00. There are no duplicates in any of them, and `python simulate.py --down 60` shows the second one:

| Down for | Renewed | Last POST |
|---|---|---|
| 30 minutes | 4,000 | 00:19 |
| 60 minutes | 4,000 | 00:49 |
| 90 minutes | 4,000 | 01:19 |
| 120 minutes | 4,000 | 01:49 |
| 150 minutes | 1,983 | 01:54 |

- **We stop sending by ourselves.** Resolve [looks at one contract first](#resolve), and without a clear answer Renew doesn't send. So each pass is a single GET, every minute and a half. Only 200 POSTs time out because of the outage, however long it is: the two batches that leave before there is anything to look at. If it starts later there are usually doubts already, and it is only the batch that was leaving: 92 POSTs, from 23:10.
- **We notice that it is back in about a minute and a half,** the time between two passes. Then Resolve looks at all the doubts together, and Renew goes on.
- **How late it can come back.** If it is down from 23:00, a peak fits if it is back by 01:00, with the last POST at 01:49. An average night of 550 fits if it is back by 01:40, by 01:50.
- **The weak point is an outage that ends later than that.** What there is no time to send, or to look at, gets the default.
- **If the Platform is still down at 02:00,** its own job may not run either. Then there is no new contract by 08:00, and we alert.

## Batch, tasks, priority and cadence

| | Question | Here |
|---|---|---|
| **Batch** | How much do we send before stopping to look? | In Renew, up to 100 contracts: about 50 seconds |
| **Tasks** | How many at the same time? | One for each contract, in Renew and in Resolve, spaced out by the rate limit. Resolve [looks at one first](#resolve) |
| **Priority** | Which contracts go first? | In Renew, the ones sent fewer times |
| **Cadence** | When is the same contract due again? | 2 minutes in Resolve. In the design, an hour in Sync and Discovery |

**The priority and the batch do different things.** The priority decides who goes first. The batch decides how often the worker stops to look at what happened, because its steps run one after another: while Renew sends, Resolve can't look. [Why 100](#why-batches-of-100).

**The priority is what lets us retry without a limit.** I tried a bad night: 4,000 contracts, and the first 200 always time out:

| Order | Never sent, not even once | Renewed |
|---|---|---|
| By arrival | 3,719 | 80 |
| The ones sent fewer times first | 0 | 3,800 |

Without the priority, those 200 come back every few minutes and go ahead of the contracts that are still waiting for their first POST.

**The cadence belongs to each contract, not to the step.** The step runs in every pass and only takes the contracts that are due. One field is enough, `next_check_at`: leave this contract alone until then. It is cleared each time the status changes.

| Step | What it asks the database for | `next_check_at` |
|---|---|---|
| Renew | `APPROVED`, of tonight | Not used: what is in the queue can always be sent |
| Resolve | `UNCERTAIN`, of tonight, and due | Two minutes after a POST with no clear answer, or after a failed GET |

### Sync and Discovery look once an hour

Neither of them is built. They use the same limit as Renew, and also work by batches of up to 100 calls, about 50 seconds. What changes is what a call gives:

| | Renew | Sync | Discovery |
|---|---|---|---|
| One call | The POST of a contract | The GET of a customer | A page, with up to 100 contracts that end on a date |
| A batch | 100 contracts | 100 customers | Up to 100 pages |
| Its tasks | One for each contract | One for each customer | One for each date: 15. Within a date, page by page |
| Its list | Tonight's `APPROVED` cases | The customers not confirmed as renewed | The contracts that end in 31 to 45 days |
| When it looks again | After a 429, or if Resolve gives it back | An hour later, until a new contract appears | A new sweep starts an hour after the last one |

**Why once an hour.** The limit belongs to the whole company, so we don't use what we don't need. A sweep of Discovery takes about 90 calls: 1,900 a day, instead of 64,000 if it looked in every pass. Both steps still run in every pass, and do nothing if nothing is due.

**It breaks nothing. It only delays what we learn:**

| What arrives up to an hour later | Who notices |
|---|---|
| A new contract appears for Pricing | Hardly anybody: Pricing has two weeks to approve it |
| We know the applied tariff | Hardly anybody: there are almost two days to tell the customer |

**We don't know how many pages a date has, and we don't need to.** Discovery asks for page 1 of each date, then page 2, and so on. A page with fewer than 100 contracts is the last one of that date. After 100 pages it stops and remembers where each date was. The next pass goes on from there.

| The 15 dates have… | Pages | Passes for a whole sweep |
|---|---|---|
| 550 contracts each | About 90, in 46 seconds | 1 |
| One peak of 4,000, and the rest 550 | About 124 | 2 |
| 4,000 each | About 600 | 6 |

- **If the worker restarts,** the sweep starts again. Looking twice opens nothing twice: the database accepts a single case for each contract and end date.
- **If the list changes between two pages,** a contract could be missed. The next sweep finds it, an hour later.
- **Even if a whole peak night were lost,** Sync would have looked at the 4,000 customers by about 03:15.
- **At 23:00 both stop,** even if they haven't finished. The time is checked before each call, so Renew starts on time. At 02:00 Discovery begins a new sweep, because the 15 dates have moved on by a day.

I measured those times with the real rate limiter and 2 seconds per call.

## Why these numbers

We choose two numbers: 2 calls per second, which is [our own limit](#the-rate-limit), and batches that last about 50 seconds. The batch size is worked out from them: calls per second × seconds ÷ calls per contract, so 2 × 50 ÷ 1 = **100**. If our limit changes, we change `REQUESTS_PER_SECOND` in [settings.py](../renewals/settings.py), and a batch still lasts about 50 seconds.

### Why batches of 100

**The batch decides how often the worker stops to look at what is in doubt.** With all 4,000 contracts in a single batch, Resolve couldn't look at any of them for 33 minutes.

On a normal night that wouldn't matter: it would even end 11 minutes earlier. **The batch is for the nights when the Platform goes down.** This is a peak night with each size, first a normal one, and then with the Platform down from 23:00 to 01:00. "Renewed" are the contracts that exist at 02:00:

| Batch size | Last POST | Longest wait from a timeout to its check | Platform down: renewed | Platform down: timeouts |
|---|---|---|---|---|
| 20 | 00:10 | 160 s | 3,185 | 144 |
| 50 | 23:55 | 170 s | 3,985 | 230 |
| **100** | **23:47** | **198 s** | **4,000, by 01:49** | **280** |
| 200 | 23:42 | 240 s | 4,000, by 01:45 | 480 |
| 400 | 23:39 | 351 s | 4,000, by 01:43 | 480 |
| 4,000, all at once | 23:36 | 1,980 s, about 33 minutes | 2,471 | 4,049 |

- **Large batches leave too many doubts.** Resolve only notices that nothing works when the batch ends. With all of them at once, Renew sends the 4,000 for nothing, every one is a contract that Resolve has to look at, and the night ends before it finishes.
- **Small batches lose time.** Each one waits for its last contract before the next one starts.
- **From 100 to 400, they all fit.** I chose 100, the smallest of them, because the timeouts wait less and an outage leaves fewer in doubt. Two minutes of that wait are deliberate, and the rest is waiting for the batch to end.

Two more things depend on the batch:

- **When it ends, nothing is being sent.** So a contract still marked `SENDING` can only have been left by a crash.
- **It is the most POSTs that can be open at once.** There are 8 on a normal peak night, and about 60 with the Platform down.

To see one of these nights: `python simulate.py --batch-size 20`, and with the Platform down, `python simulate.py --batch-size 20 --down 120`.

### Why one task for each contract

The rate limit decides when each POST leaves, so nobody has to choose a number of tasks. With a fixed number, slow calls keep them all busy, and part of our limit is lost. I had 4 at first:

| Seconds per call | 4 tasks, last POST | One per contract, last POST |
|---|---|---|
| 2 | 23:52 | **23:47** |
| 4 | 00:25 | **23:49** |
| 8 | 01:34 | **23:55** |
| 10 | 01:55, and 277 not sent | **23:56** |

What we pay is more POSTs open at once. If the Platform goes down, more contracts are left in doubt, and Resolve has to look at them.

### Why a timeout of 35 seconds

I assume that the Platform gives up after 30, with a 408 or a 504. We wait a little longer, to hear it. If there is still no answer, we hang up.

**Hanging up doesn't cancel the POST.** The Platform may have created the contract and gone down before answering. So our own timeout also leaves the contract `UNCERTAIN`. I tried sending it back to the queue at once, as after a 429, on a peak night in which the 40 contracts created without an answer end in this way: **40 duplicates**.

## The hours: 23:00 to 01:55

Diagram: [the day, hour by hour](diagrams/night.md).

- **The time is checked just before every POST.** One can leave at 01:54:59, and none at 01:55:00.
- **A POST already in flight is not cut.** We wait for its answer, up to 35 seconds. Hanging up wouldn't cancel it, and we would know less.

### Why these hours

**23:00 is as late as we can start comfortably.** Pricing has the whole day to decide, and a peak night ends at 23:47. The two hours left are for an outage, or for a gateway with no room. Starting at midnight would also fit, ending at 00:47, but with half the room.

**01:55 is a calculation plus a margin.** The Platform applies its default at 02:00 to every customer without a renewal. If ours exists but its job can't see it yet, the customer gets both, and only a ticket can undo it. This is the worst case for the last POST:

| Time | What happens | Where it comes from |
|---|---|---|
| 01:55:00 | The POST leaves | |
| 01:55:30 | The Platform gives up, but may have created the contract | My assumption: 30 seconds, and nothing is created later |
| Until 01:56:30 | The contract may not be visible yet | The brief: up to a minute |
| 02:00:00 | The job looks, three and a half minutes later | The brief |

By those figures 01:58:30 would just be enough. The three and a half minutes are for what we don't know: if the two clocks match, or if a call takes longer. Stopping too early costs a few customers the default, as today. Stopping too late creates duplicates. The deadline is one constant in [business_time.py](../renewals/business_time.py).

### Pricing can approve until 01:55

Every pass asks again for tonight's `APPROVED` cases, so nobody has to tell the worker. Pricing's API saves the status, and Renew finds it in its next pass.

| When | What Pricing can do | What happens |
|---|---|---|
| Until 23:00 | Approve, and change what it approved | It has the whole night ahead |
| 23:00 to 01:55 | Approve what was still pending | It is sent if there is time. Allow a minute and a half: a batch may be in progress, or the worker in its pause |
| From 01:55 | Nothing | At 02:00 Close moves the case to `EXPIRED`, with the reason `NOT_APPROVED` |

- **From 23:00 an approved tariff can't change.** Renew may already have that case in its batch. The old tariff would not be sent, because every save checks that nobody else has changed the case. But that check would stop the pass halfway, so the API has to refuse the change first.
- **It is for a few late approvals.** The simulation sends about 85 contracts per minute, so 1,000 approved at 01:45 would not fit.

### The business date changes at 02:00

A renewal night crosses midnight, but it is a single date for us: the business date goes from 02:00 to 02:00. It is one function, `business_date`, in [business_time.py](../renewals/business_time.py). When the clocks change, there are still five minutes between the last POST and the job.

## The rate limit

The brief gives 5 calls per second, shared with the rest of the company. I assume that all the calls to the Platform go through a gateway of the company, which answers 429 when the 5 are used up. We don't know how many the others use, so we set our own limit: 2 per second, always the same. Diagram: [the rate limit](diagrams/rate_limit.md).

- **Why not the 5.** A peak night would end about 20 minutes earlier, but we would take the turns of the other applications. With 2 it still ends two hours before the deadline.
- **Why we need a limiter, if the gateway already has one.** Without ours, the 100 POSTs of a batch would leave at the same time. A few would get through, and the rest would get a 429 again and again.
- **Nobody guarantees us those 2.** If the others are using the 5, we get a 429 and [the contract goes back to the queue](#after-a-429). To promise that a peak always fits, we would ask for [a quota reserved for us](ALTERNATIVES.md#three-ways-to-share-the-limit).
- **The gateway must never hold a POST to send it later, or repeat it on its own.** [ALTERNATIVES.md](ALTERNATIVES.md#if-the-gateway-holds-requests) shows the duplicate that this would create.

One limiter in [rate_limit.py](../renewals/platform/rate_limit.py) spaces out all our calls, whichever step or task makes them. This is when the last POST of a peak night leaves, with other limits:

| Calls per second | **POST only (chosen)** | List of contracts ending, then POSTs | GET of each customer, then its POST |
|---|---|---|---|
| 4 | 23:27 | 23:28 | 23:51 |
| 3 | 23:34 | 23:35 | 00:04 |
| **2 (chosen)** | **23:47** | 23:48 | 00:29 |
| 1 | 00:21 | 00:23 | 01:38 |
| 0.5 | 01:27 | 01:29 | 1,604 not sent |

With one call per second a peak night still ends an hour and a half before the deadline, because we don't look before sending. An average night has 550 contracts, and even with one call per second it ends at 23:12.

## Deployment

Nothing here is built. Diagram: [what runs in each environment](diagrams/deployment.md).

There are three projects. Each has its own tests, pipeline and releases:

| Project | What it is | Who builds it |
|---|---|---|
| **The engine** | The worker with its eight steps, and the tables in Postgres | Me: Renew, Resolve and Recover. Engineer 2: the other five steps, the alerts and the pipeline |
| **Pricing's API** | Shows the cases, and saves what Pricing decides | Engineer 3 |
| **Pricing's UI** | See the cases, change a tariff and approve in bulk. It only talks to the API | Engineer 3 |

The API and the engine meet in the database. The tables belong to the engine, and the API only writes the approved tariff and the status. So a change in those tables has to be agreed by the two projects.

And three environments:

| | Development | Staging | Production |
|---|---|---|---|
| **What for** | Each part alone, and its tests | Everything together, deployed as in production | Real renewals |
| **From** | Week 1 | Week 2 | Week 6 |
| **Platform** | The fake one, in memory, as in this repository | The fake one, over HTTP, with timeouts, 429s and contracts that take a minute to appear | The real one |
| **Data** | Invented | Invented contracts and CSV | Real |
| **Notices** | None | To ourselves | To the customers, from the pilot |

Every version goes through staging before production. In week 5 I test the whole system there, and its deployment. If the Platform had a test environment, we would connect staging to it.

**The real renewals are opened little by little:**

| Week | Where | POSTs per night | What it proves |
|---|---|---|---|
| 5 | Staging | A whole night, with failures and outages | The eight steps, the API and the UI work together |
| 6, shadow mode | Production | None. Renew only writes down what it would send | Discovery, the CSV, the approvals and Sync work with real data |
| 7, pilot | Production | 20 | Renew, Resolve and Notify work with the real Platform |
| 8 | Production | 100, then an average night of 550 | It also works with volume |
| After week 8 | Production | Up to 4,000 | A peak night |

- **How fast we go up depends on what we have seen.** If staging finds problems late, or a night of the pilot goes wrong, we stay where we are.
- **We start with 20 even if staging goes well.** The fake Platform only does what we think that the real one does. That is also why there is a week of shadow mode.
- **One week of shadow mode is enough for the pilot.** On its first day Discovery already finds every contract that ends in 31 to 45 days, and Pricing has that week to approve the ones of the pilot.
- **Notify is built in week 5.** The first real notice is in week 7, and Engineer 2 has the weeks before full.
- **We never deploy from 23:00 to 01:55.** The old worker stops before the new one starts, and a lock in Postgres prevents two at once.
- **The nightly cap is a setting,** so opening more renewals doesn't need a new version. What is over the cap gets the default, as today.
- **The kill switch stops Renew before its next POST.** Resolve goes on looking at the ones already sent.
- **Going back to the previous version doesn't undo a contract.** That takes a support ticket and about three days, so we start with 20.
