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
| [Why these numbers](#why-these-numbers) and [the hours](#the-hours-2300-to-0155) | Where the 100, the 4, the 35 seconds and the 01:55 come from |
| [The rate limit](#the-rate-limit) | Our 2 calls per second, and how they are reserved |
| [Deployment](#deployment) | The projects, the environments and how the real renewals are opened |

## The problem

A timeout is a POST that got no answer. The contract may exist or not. If the POST were idempotent we would just send it again, but a second one creates a second contract.

So we can't repeat it blindly. And if we never repeated it, every customer whose POST was really lost would stay on the default tariff. What is left is to find out first, and repeat only what isn't there.

## What we assume

| We assume that… | So |
|---|---|
| The customer wants to go on | There are no cancellations to look for |
| Only we create renewals before 02:00 | Renew doesn't look before sending, and any renewal that Resolve finds is ours |
| A contract that isn't visible a minute after the timeout was never created | Every retry is safe |
| 2 of the 5 calls per second are reserved for us, day and night | A peak night fits, with time to spare. By day, Sync and Discovery can use them |
| A call takes up to 2 seconds, and the Platform gives up after 30 | 4 tasks, and a timeout of 35 seconds |

What can still go wrong is technical: a POST with no answer, a 429, a rejected POST or a crash. That is what the code and the tests cover.

### The assumption that makes retries safe

The brief says that a new contract can take up to a minute to appear, and that a POST can time out although its contract was created. We read it as: nothing is created after the timeout.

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
| Worker pool with a rate limit | 4 tasks share a batch, and all the calls go through one limiter | [renew.py](../renewals/steps/renew.py), [rate_limit.py](../renewals/platform/rate_limit.py) |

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
| 6. [Sync](../renewals/steps/sync.py) | From 02:00 to 23:00 | Not confirmed as renewed | Finds out which contract each customer really has | `RENEWED` or `EXPIRED` |
| 7. [Notify](../renewals/steps/notify.py) | Every pass | With a notice waiting | Tells the customer the tariff that was applied, ours or the default | `NOTIFIED`, or still `EXPIRED` if it was the default |
| 8. [Discovery](../renewals/steps/discovery.py) | From 02:00 to 23:00 | Contracts that end in 31 to 45 days | Opens a case for each one | `PROPOSED` or `DETECTED` |

The steps never call each other: they share the cases in the database. The five that aren't built have a file that says what they will do, and the worker already calls them in their place.

If Renew had a batch, the next pass starts at once. If not, the worker pauses for a minute: another pass at once would only ask the database the same again.

- **Why a single worker.** One process can already use our 2 calls per second. A second one would barely help, and could send the same contract. The price is that no other step runs while Renew sends a batch.
- **Why Sync and Discovery start at 02:00.** Renew has finished, so the whole share is free. We don't know when the Platform's job ends: if Sync looks too early and there is no contract yet, it looks again in a later pass.

**Why this order.** First clear up what has already happened, then send, and leave for the end what isn't urgent:

- Recover goes first. When a pass starts nothing is being sent, so a case still `SENDING` can only come from a crash.
- Resolve goes before Renew, so a contract that it gives back can be sent in the same pass.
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
| `MANUAL_REVIEW` | A person has to look | [Pricing or Sync](#a-post-that-the-platform-refuses) |
| `EXPIRED` | Our tariff was not applied | Nobody: it is the end |
| `NOTIFIED` | The customer has been told | Nobody: it is the end |

Two rules keep the cycle safe:

- **A POST only leaves from `APPROVED`,** and `SENDING` is saved first. So no crash can hide a POST.
- **A case only goes back to `APPROVED` when we know that nothing was created:** a 429 or another 4xx, or Resolve looked and it wasn't there.

The steps built here use five statuses, from `APPROVED` to `MANUAL_REVIEW`. `CANCELLED` is only for [customers who cancel](ALTERNATIVES.md#3-if-customers-can-cancel).

### The reasons

`EXPIRED` and `MANUAL_REVIEW` say what happened, but not why. The reason does. Renew sets `POST_REJECTED`. The rest belong to Close and Sync, which aren't built.

| Reason | With | When | Who sets it |
|---|---|---|---|
| `NO_TARIFF` | `EXPIRED` | The model recommended nothing, and Pricing didn't set a tariff | Close |
| `NOT_APPROVED` | `EXPIRED` | Pricing didn't approve it by 01:55 | Close |
| `NOT_SENT` | `EXPIRED` | It was approved, but there was no time to send it, or to send it again | Close |
| `DEFAULT_APPLIED` | `EXPIRED` | Our last POST got no answer, and the customer has the default | Sync |
| `POST_REJECTED` | `MANUAL_REVIEW`, and then `EXPIRED` | The Platform refused the POST | Renew |
| `NO_FOLLOW_ON` | `MANUAL_REVIEW` | There is no new contract by 08:00: the Platform's job failed. Sync goes on looking | Sync |

The other three can't happen if our assumptions are true. They are in the list because they would be needed if one is wrong:

| Reason | With | It would need that… |
|---|---|---|
| `DUPLICATE` | `MANUAL_REVIEW` | A contract is [created long after its timeout](ALTERNATIVES.md#b-it-can-be-created-at-any-time-or-nobody-knows), or somebody else renews the customer too |
| `UNKNOWN_FOLLOW_ON` | `MANUAL_REVIEW` | [Somebody else renews](ALTERNATIVES.md#4-if-renew-has-to-look-before-sending) the customer, on a tariff that is neither ours nor the default |
| `CANCELLED_AFTER_RENEWAL` | `MANUAL_REVIEW` | [The customer cancels](ALTERNATIVES.md#3-if-customers-can-cancel), and the renewal is still there |

### A POST that the Platform refuses

A 4xx other than 429 means that the Platform read the POST and said no: for example, because the tariff doesn't exist for that product. Nothing was created, so there is no risk of a duplicate. Sending the same again would get the same answer, so Renew doesn't repeat it: the case goes to `MANUAL_REVIEW` with the reason `POST_REJECTED`, and we alert.

From there it has two ways out. Neither is built:

| | What happens | How it ends |
|---|---|---|
| **Fixed before 01:55** | Pricing approves another tariff, and the case goes back to `APPROVED`. Renew sends it in its next pass | As any other: `RENEWED` |
| **Not fixed** | At 02:00 the Platform applies the default. Sync sees it, saves the applied tariff and a notice | `EXPIRED`, with the same reason. Notify tells the customer |

Close doesn't touch it at 02:00. It leaves it to Sync, because the customer may have another problem on the Platform and we want to see the default before saying that they have it.

A 401 or a 403 is different: the problem is our credentials, not that contract, so every POST of the night would fail in the same way. The HTTP client, which isn't built, has to tell them apart: stop, alert, and leave the case `APPROVED`.

## The queue: Renew takes, Resolve puts back

Diagram: [the queue](diagrams/queue.md).

- **[Renew](../renewals/steps/renew.py)** sends the POST and saves the result. If there is no answer, it saves `UNCERTAIN` and goes on with other contracts.
- **[Resolve](../renewals/steps/resolve.py)** looks at each `UNCERTAIN` contract two minutes later, and decides whether it is renewed or can be sent again.

A normal renewal takes one call, because Resolve only looks when there is a doubt. The queue is not a separate thing: it is the cases that are `APPROVED` and due tonight. This is contract 21 in the simulation:

| Time | Who | What happens |
|---|---|---|
| 23:00:13 | Renew | Saves `SENDING` and sends the POST |
| 23:00:43 | Renew | No answer after 30 seconds: `UNCERTAIN`. The task takes another contract |
| 23:03:07 | Resolve | Looks, and it isn't there: back to `APPROVED` |
| 23:03:09 | Renew | In the same pass, sends the second POST |
| 23:03:11 | Renew | 201: `RENEWED` |

On a peak night, 79 of 4,000 POSTs get no answer: each contract has a 2% chance, so it isn't exactly 80. Resolve finds 36 of them. The other 43 are sent again, when all the rest have been sent once.

### Why two steps and not one

They could be one. I keep them apart because they answer different questions: Renew, which contracts can be sent; Resolve, what happened to the ones we sent.

- Only one place sends, and its queue only has contracts that can be sent.
- What had worked is closed in about three minutes, and never goes back to the queue.
- If the Platform behaves differently, Resolve changes, and not the way Renew sends.

What matters more is that nobody stands waiting. If Renew waited two minutes and retried by itself, its task would stand still and keep the whole batch open. I tried it with a temporary change that isn't included: a peak night ended at 00:58 instead of 23:50. The wait would also be lost in a crash, while `UNCERTAIN` is saved.

As a single step it would look like this, with the same calls:

```mermaid
flowchart TD
  T["Next contract"] -- "UNCERTAIN, and due" --> G{"GET: is the<br/>renewal there?"}
  T -- "APPROVED" --> P
  G -- "yes" --> R["RENEWED"]
  G -- "no" --> P["POST"]
  P -- "201" --> R
  P -- "no answer" --> U["UNCERTAIN"]
```

But the step that sends would also have to know which contracts can't be sent yet, and a mistake there would create a duplicate.

## Renew

Diagrams: [how a batch is shared, and what a task does with each case](diagrams/renew.md).

| | What it is | Starts | Ends |
|---|---|---|---|
| **Renewal night** | Every contract due tonight, up to 4,000 | 23:00 | 01:55, the last moment to send |
| **Renewal batch** | The next 100 approved contracts, in memory | Once per pass | When its 4 tasks have finished |
| **Renewal task** | Takes contracts from the batch, one at a time | With the batch | When there are none left, or at 01:55 |

This is a batch in the simulation. Each character is half a second and each number a contract. The dots are a POST that gets no answer: only that task waits.

```
        0 s                 10 s                20 s                30 s                40 s                50 s                60 s
task 1  |1  |5  |8  |11 |14 |17 |20 |23 |25 |27 |29 |31 |33 |35 |37 |39 |42 |45 |48 |51 |54 |57 |61 |65 |69 |73 |77 |81 |85 |89 |93 |97       32 contracts
task 2   |2..........................................................|40 |43 |46 |49 |52 |55 |58 |62 |66 |70 |74 |78 |82 |86 |90 |94 |98      18 contracts
task 3    |3  |6  |9  |12 |15 |18 |21.........................................................|59 |63 |67 |71 |75 |79 |83 |87 |91 |95 |99     18 contracts
task 4     |4  |7  |10 |13 |16 |19 |22 |24 |26 |28 |30 |32 |34 |36 |38 |41 |44 |47 |50 |53 |56 |60 |64 |68 |72 |76 |80 |84 |88 |92 |96 |100   32 contracts
```

**After a 429, only that contract waits a minute.** The rest of the batch goes on, at the same 2 calls per second. The minute is a choice: a second later would probably get another 429, and ten minutes could cost the retry at the end of the night. If the gateway said how long to wait, we would use that.

At first a 429 stopped the whole batch, but the next pass began at once with other contracts, so it gave the gateway no rest. In a simulated peak night where 10% of the POSTs get a 429, stopping it gets as many of them, and the last POST leaves at 00:18 instead of 23:55. With a reserved share there should be hardly any. If there were many, the answer would be to [lower the rate](ALTERNATIVES.md#without-a-guarantee-adapt-the-rate).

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

It needs no batches or tasks: there are about two contracts per pass, and four at most on a normal peak night.

## If the worker goes down

Nothing is lost, because the status of each case is saved. What changes is how much time is left. Diagram: [an outage](diagrams/outage.md).

This is a peak night in which the worker stops at 23:21:34, in the middle of a batch. I tried it with a temporary change that isn't included in `simulate.py`:

| Status when it stops | Cases | Back before 01:55 | Back after 01:55 |
|---|---|---|---|
| `RENEWED` | 1,626 | Nothing to do | Nothing to do |
| `APPROVED`, not sent | 2,364 | Renew sends them | Close: `EXPIRED`, with the reason `NOT_SENT`. They get the default |
| `UNCERTAIN`, timeouts waiting for Resolve | 6 | Resolve looks | Sync looks |
| `SENDING`, POSTs in flight | 4 | Recover marks them `UNCERTAIN`, and Resolve looks | Recover marks them `UNCERTAIN`, and Sync looks |

- **Back before 01:55, the night goes on where it was.** All 4,000 are renewed if it is back by 01:20, with no duplicates.
- **If it was down from 23:00,** Renew just starts late. A peak night fits if it is back by 01:00.
- **Back after 01:55, no POST leaves,** whether it is 01:57 or the next morning.
- **Close only expires the 2,364 that were never sent or were safely given back.** The other 10 may exist: here, 7 did and 3 didn't. Closing them too would tell 7 customers that they have the default when they have our tariff.
- **Sync finds out about those 10,** from 02:00. If it sees our renewal, `RENEWED`. If it sees the default, `EXPIRED` with the reason `DEFAULT_APPLIED`.

A POST that leaves after about 01:52 and gets no answer ends the same way, without any crash: it is still `UNCERTAIN` at 01:55, and Sync finds out.

## If the Platform goes down

Renew and Resolve keep trying until 01:55. Nothing is sent twice: a POST with no answer leaves the case `UNCERTAIN`, and it only goes back to the queue when Resolve gets an answer and the contract isn't there.

```mermaid
flowchart LR
  A["RENEW<br/>POST, no answer"] --> B["UNCERTAIN"] --> C{"RESOLVE<br/>does the GET<br/>answer?"}
  C -- "no: 2 minutes more" --> B
  C -- "yes, it isn't there" --> D["APPROVED<br/>back to the queue"]
  C -- "yes, it is there" --> E["RENEWED"]
```

This is a peak night of 4,000 with the Platform down from 23:10, also with a temporary change. There are no duplicates in any of them:

| Down for | It doesn't answer | It answers an error at once |
|---|---|---|
| 20 minutes | All renewed, last POST at 00:14 | All renewed, 00:39 |
| 60 minutes | All renewed, 00:56 | All renewed, 01:37 |
| 90 minutes | All renewed, 01:27 | 2,448 renewed |
| Until after 01:55 | 764 renewed, before it went down | The same 764 |

- **An average night of 550 is much safer.** With no answer from 23:00 to 01:30, all of them are still renewed, by 01:47.
- **Immediate errors are worse than silence.** Renew goes through the queue quickly and leaves many cases in doubt, and Resolve has to look at them one by one.
- **A circuit breaker would fix that, and it isn't built.** It stops sending after several errors in a row, and tries one contract a minute until one works. With 5 errors, after the same 90 minutes there were 89 cases in doubt instead of 1,627, and all 4,000 were renewed by 01:23.
- **If the Platform is still down at 02:00,** its own job may not run either. Then there is no new contract by 08:00, and we alert.

## Batch, tasks, priority and cadence

| | Question | Here |
|---|---|---|
| **Batch** | How much does one pass do? | 100 calls: in Renew, 100 contracts |
| **Tasks** | How many at the same time? | 4 in Renew, 1 in Resolve. In the design, 4 in Sync and in Discovery |
| **Priority** | Which contracts go first? | In Renew, the ones sent fewer times |
| **Cadence** | When is the same contract due again? | 2 minutes in Resolve. In the design, the next pass in Sync and Discovery |

**The priority is what lets us retry without a limit.** I tried the worst case: 4,000 contracts, and the first 100 never get an answer. Each of their POSTs blocks a task for 30 seconds:

| Order | Never sent, not even once | Renewed |
|---|---|---|
| By arrival | 3,708 | 192 |
| The ones sent fewer times first | 0 | 3,900 |

Without the priority, those 100 come back every few minutes and take almost all the turns.

**The cadence belongs to each contract, not to the step.** The step runs in every pass and only takes the contracts that are due. One field is enough, `next_check_at`: leave this contract alone until then. It is cleared each time the status changes.

| Step | What it asks the database for | `next_check_at` |
|---|---|---|
| Renew | `APPROVED`, of tonight, and due | Empty, except a minute after a 429 |
| Resolve | `UNCERTAIN`, of tonight, and due | Two minutes after the timeout, or after a failed GET |

### Sync and Discovery also work by batches

Neither of them is built. A batch is 100 calls in the three steps, about 50 seconds. What changes is what a call gives:

| | Renew | Sync | Discovery |
|---|---|---|---|
| One call | The POST of a contract | The GET of a customer | A page, with up to 100 contracts that end on a date |
| A batch | 100 contracts | 100 customers | Up to 100 pages |
| Its list | Tonight's `APPROVED` cases | The customers not confirmed as renewed | The contracts that end in 31 to 45 days: 15 dates |
| Does it empty? | Yes: a renewed contract leaves it | Yes: a customer leaves it when their new contract appears | No: after the last date, it starts again |
| What goes first | The ones sent fewer times | The ones it looked at longest ago | The nearest date, D-31 |

**We don't know how many pages a date has, and we don't need to.** Discovery asks for page 1, then page 2, and so on. A page with fewer than 100 contracts is the last one of that date. It counts the pages it has asked for, and after 100 it stops and remembers the date and the page. The next pass goes on from there.

| The 15 dates have… | Pages | Passes for a whole sweep |
|---|---|---|
| 550 contracts each | About 90, in 47 seconds | 1 |
| One peak of 4,000, and the rest 550 | About 124 | 2 |
| 4,000 each | About 600 | 6 |

- **If the worker restarts,** the sweep starts again from the first date. Looking twice opens nothing twice: the database accepts a single case for each contract and end date.
- **If the list changes between two pages,** a contract could be missed. The next sweep finds it, and on an ordinary day that is about two minutes later.
- **Even if a whole peak night were lost,** Sync would have looked at the 4,000 customers by 03:44.
- **At 23:00 both stop,** even if they haven't finished. The time is checked before each call, so Renew starts on time. At 02:00 Discovery begins again with the first date, because the 15 dates have moved on by a day.
- **Why they don't wait between looks.** The 2 calls per second are reserved, so what we don't use is lost. If the other applications could use it, both would look [every hour](ALTERNATIVES.md#three-ways-to-share-the-limit).

I measured those times with the real rate limiter and 2 seconds per call.

## Why these numbers

The tasks and the batch are worked out from the rate limit. If our share changes, we change `REQUESTS_PER_SECOND` in [settings.py](../renewals/settings.py) and nothing else:

| | How it is worked out | Now |
|---|---|---|
| **Tasks** | Calls per second × seconds per call | 2 × 2 = **4** |
| **Batch** | Calls per second × seconds we want a batch to last ÷ calls per contract | 2 × 50 ÷ 1 = **100** |

The 2 calls per second and the 2 seconds per call are assumptions. The 50 seconds are my choice. There is room for calls [more than four times as slow](ALTERNATIVES.md#5-if-calls-are-slower).

**Batches of 100.** Timeouts are only checked between batches, so the size decides how long they wait. At least 120 seconds of that wait are deliberate:

| Batch size | Last POST | Longest wait from a timeout to its check |
|---|---|---|
| 20 | 00:09 | 160 s |
| **100** | **23:50** | **214 s** |
| 400 | 23:47 | 394 s |
| 4,000, all at once | 23:46 | 2,524 s, about 42 minutes |

Smaller batches are slower, because tasks stand idle until the last one finishes. Larger ones save a few minutes but leave doubts open for longer. Also, when a batch ends nothing is being sent, so a contract still marked `SENDING` can only have been left by a crash.

**4 tasks.** That is how many calls we can have in progress:

| Tasks | Last POST | Not sent in time |
|---|---|---|
| 1 | 01:54, no room left | 0 |
| 2 | 00:30 | 0 |
| **4** | **23:50** | **0** |
| 8 | 23:45 | 0 |

Eight finish a few minutes earlier, but a Platform failure could leave 8 uncertain POSTs at once instead of 4.

**A 35-second timeout.** I assume the Platform gives up after 30. We wait a little longer, to hear its answer.

## The hours: 23:00 to 01:55

Diagram: [the day, hour by hour](diagrams/night.md).

- **The time is checked just before every POST.** One can leave at 01:54:59, and none at 01:55:00.
- **A POST already in flight is not cut.** We wait for its answer, up to 35 seconds. Hanging up wouldn't cancel it, and we would know less.

### Why these hours

**23:00 is as late as we can start comfortably.** Pricing has the whole day to decide, and a peak night ends at 23:50. The two hours left are for an outage, for calls slower than I assume, or for a smaller share of the rate limit. Starting at midnight would also fit, ending at 00:50, but with half the room.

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
| 23:00 to 01:55 | Approve what was still pending, or another tariff for a rejected case | It is sent if there is time. Allow a minute and a half: a batch may be in progress, or the worker in its pause |
| From 01:55 | Nothing | At 02:00 Close moves the case to `EXPIRED`, with the reason `NOT_APPROVED` |

- **From 23:00 an approved tariff can't change.** Renew may already have that case in its batch. The old tariff would not be sent, because every save checks that nobody else has changed the case. But that check would stop the pass halfway, so the API has to refuse the change first.
- **It is for a few late approvals.** The simulation sends about 80 contracts per minute, so 1,000 approved at 01:45 would not fit.

### The business date changes at 02:00

A renewal night crosses midnight, but it is a single date for us: the business date goes from 02:00 to 02:00. It is one function, `business_date`, in [business_time.py](../renewals/business_time.py). When the clocks change, there are still five minutes between the last POST and the job.

## The rate limit

The brief gives 5 calls per second, shared with the rest of the company. That 2 of them are reserved for us is my assumption. One limiter in [rate_limit.py](../renewals/platform/rate_limit.py) spaces out all our calls, whichever step or task makes them. This is when the last POST of a peak night leaves:

| Calls per second | **POST only (chosen)** | List of contracts ending, then POSTs | GET of each customer, then its POST |
|---|---|---|---|
| 4 | 23:28 | 23:30 | 23:48 |
| 3 | 23:34 | 23:36 | 00:01 |
| **2 (assumed)** | **23:50** | 23:52 | 00:26 |
| 1 | 00:31 | 00:33 | 01:44 |
| 0.5 | 01:54, no room left | 17 not sent | 1,752 not sent |

With one call per second a peak night still ends over an hour before the deadline, because we don't look before sending. An average night has 550 contracts, and even with one call per second it ends at 23:16.

What gives the guarantee is a gateway: one entry point that every application of the company uses to call the Platform, with a quota for each. Diagram: [the rate limit](diagrams/rate_limit.md).

- **Our 2 are guaranteed because the others are capped at 3.** I assume that it is so all day. If it were only at night, Renew and Resolve wouldn't change.
- **Over the quota, the gateway answers 429 immediately.** The POST never reached the Platform, so nothing was created and we can send it again.
- **It must never hold a POST to send it later, or repeat it on its own.** [ALTERNATIVES.md](ALTERNATIVES.md#if-the-gateway-holds-requests) shows the duplicate that this would create, and [other ways to share the 5](ALTERNATIVES.md#three-ways-to-share-the-limit).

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
