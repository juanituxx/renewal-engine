# If things change

The design depends on [a few assumptions](DESIGN_DETAILS.md#what-we-assume). This document says what would change, and what wouldn't, if one of them is wrong or the numbers change. None of it is in the code.

The times come from the simulation, with 4,000 contracts and 2 seconds per call unless it says otherwise. The variants of parts 1 and 4 come from temporary changes that are not included.

| What changes | Renew | Resolve | Sync, in the design |
|---|---|---|---|
| Nothing | Sends, and sends again what isn't there | Looks after 2 minutes | Finds which tariff each unconfirmed customer got |
| [A contract can be created later](#a-a-contract-can-be-created-up-to-x-minutes-later) | Same | Waits longer | Same |
| [It can be created at any time, or nobody knows](#b-it-can-be-created-at-any-time-or-nobody-knows) | Same, but looks before a retry | Gives each contract back once, at most | **Also looks for duplicates** |
| [The rate limit changes](#2-if-the-rate-limit-changes) | Another batch. If there are many 429s, a rate that adapts | Same | Same |
| [Customers can cancel](#3-if-customers-can-cancel) | Same, or looks before sending | Same | **Also looks for renewals that nobody wants** |
| [Somebody else can renew a customer](#4-if-renew-has-to-look-before-sending) | Looks before sending | Same | Same |
| [Calls are slower](#5-if-calls-are-slower) | Same: it ends a few minutes later | Same | Same |
| [The volume grows](#6-if-the-volume-grows) | Starts earlier, or gets more limit | Same | Same |

## 1. If the assumption about timeouts is wrong

The assumption: **a contract that isn't visible one minute after the timeout was never created.** It is how we read the brief: some of the POSTs that time out *were* created, and a new contract takes up to a minute to appear. We assume the same after a 5xx, the other case [without a clear answer](DESIGN_DETAILS.md#the-problem). We would ask the Platform to confirm it.

```mermaid
flowchart TD
  Q{"Can a contract be<br/>created after<br/>the timeout?"}
  Q -- "no" --> N["What we assume<br/>wait 2 minutes, then retry"]
  Q -- "yes, up to X minutes later" --> A["A. Wait X + 2 minutes,<br/>then retry"]
  Q -- "yes, at any time,<br/>or nobody knows" --> B["B. One retry at most,<br/>Sync keeps looking"]
```

### A. A contract can be created up to X minutes later

Resolve waits X minutes more. It is one constant, `WAIT_BEFORE_CHECKING` in [settings.py](../renewals/settings.py). This is X = 10:

```mermaid
sequenceDiagram
  participant N as Renew
  participant R as Resolve
  participant P as Platform
  N->>P: POST
  P--xN: timeout, UNCERTAIN
  Note over N: goes on with other contracts
  Note over P: may create it up to 10 minutes later
  Note over R: after 12 minutes instead of 2
  R->>P: GET
  P-->>R: there or not, now it is certain
```

| 40 contracts created 10 minutes late | Last POST | Duplicates |
|---|---|---|
| Still waiting 2 minutes | 23:47 | **40** |
| Waiting 12 minutes | 23:56 | **0** |

Waiting costs almost nothing, because nobody stands still. **The price is paid at the end of the night.** From about X = 3, the 01:55 deadline would have to be earlier too, or a contract of ours could appear after the Platform's 02:00 job. With X = 10 it would be 01:45, and the last POST that can have a retry would leave at about 01:32 instead of 01:52.

Sync doesn't change. Once the wait is long enough, Resolve's answer is certain again, so there are no duplicates to look for.

### B. It can be created at any time, or nobody knows

Then no wait is long enough, and not finding a contract proves nothing. **Nobody can promise zero duplicates, not even by sending a single POST.** This can happen without any retry:

| Time | What happens |
|---|---|
| 23:00 | Our only POST times out |
| 02:00 | The Platform sees no renewal, and adds the default |
| Later | The contract of our POST appears: the customer has two |

So never retrying wouldn't remove the risk, and it would leave on the default every customer whose POST was really lost. I would **retry once, and no more**:

```mermaid
flowchart LR
  U["UNCERTAIN"] -- "2 minutes later,<br/>Resolve looks" --> Q{"Is it there?"}
  Q -- "yes" --> R["RENEWED"]
  Q -- "no, after<br/>the first POST" --> A["APPROVED<br/>sent once more"]
  Q -- "no, after<br/>the second" --> K["stays UNCERTAIN"]
  K -- "from 02:00,<br/>every hour" --> S["Sync looks until<br/>the source contract ends"]
```

The two minutes no longer prove anything, but they still avoid repeating what is already visible. In this variant Renew also looks before a retry, and only then: on a peak night a retry can wait for more than half an hour, and the contract may have appeared since Resolve looked. That night 80 POSTs time out: 40 create their contract late, and 40 never do.

| The 40 contracts appear | Retries | Customers with two contracts | Lost POSTs left on the default |
|---|---|---|---|
| 4 hours later, after the 02:00 job | None | 40: ours and the default | 40 |
| | **One** | **40: both on the approved tariff** | **0** |
| 1 hour later, before the job | None | 0 | 40 |
| | **One** | **40** | **0** |

- **If they appear after 02:00, the retry adds no duplicates,** and the 40 whose contract never appears get the approved tariff.
- **If they appear before, it does.** That is its cost. I accept it because a duplicate can be fixed: Sync finds it, and there is a month to cancel it. The default tariff stays.
- **Why not more than one.** Each POST could end as one more contract. This is the most that a customer could have:

| Retries | Contracts, at most |
|---|---|
| None | 2: our POST and the default |
| **One** | **3: our two POSTs and the default** |
| No limit | One for each POST, and the default |

Three needs both POSTs to time out and both contracts to appear after 02:00. Two or three are handled the same way: the case goes to `MANUAL_REVIEW` with the reason `DUPLICATE`, and a person asks to cancel the extra ones.

**This is the only case where Sync has to look for duplicates:**

| | As we assume | Here |
|---|---|---|
| A contract that Resolve or a 201 left as `RENEWED` | Finished | If any of its POSTs got no clear answer, Sync goes on looking until the source contract ends |
| Still `UNCERTAIN` at 01:55 | Sync looks until a contract appears | Sync looks until the source contract ends, because a second one may appear |
| Never sent, so on the default | Sync looks until the default appears | The same |
| Two or more contracts | Can't happen | `MANUAL_REVIEW`, with the reason `DUPLICATE` |

## 2. If the rate limit changes

The brief says that the whole company shares 5 calls per second. It doesn't say how many are ours. We assume that nobody guarantees us any, and we stop at 2. [DESIGN_DETAILS.md](DESIGN_DETAILS.md#the-rate-limit) explains why, and shows what fits with other limits.

### Three ways to share the limit

```mermaid
flowchart TD
  Q{"Of the 5 calls<br/>per second,<br/>what is ours?"}
  Q -- "nothing: one limit<br/>for everybody" --> A["WHAT WE ASSUME<br/>fixed rate: 2, our own limit<br/>429: back to the queue"]
  Q -- "nothing, and there are<br/>many 429s" --> C["The rate adapts<br/>to the 429s"]
  Q -- "2, reserved for us" --> B["The same code<br/>and a promise: a peak fits"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class A built
```

| | What we do | What we can promise |
|---|---|---|
| **Shared by everybody** (what we assume) | 2 calls per second, and we try again after a 429 | That we never use more than 2. A peak fits unless the gateway refuses almost everything all night |
| **Shared, with many 429s** | The rate [goes down with the 429s](#if-there-are-many-429s-adapt-the-rate), and up again without them | The same, but we leave more room for the others |
| **Reserved for us** in the gateway | The same as now | That a peak night fits |

I would ask the company for the third one. The code is ready for it: nothing changes.

### Another limit: change one number

The batch is worked out from our limit, so there is only one number to change, `REQUESTS_PER_SECOND` in [settings.py](../renewals/settings.py). The formula is [here](DESIGN_DETAILS.md#why-these-numbers).

| Calls per second | Batch | Last POST |
|---|---|---|
| 0.5 | 25 | 01:27 |
| 1 | 50 | 00:21 |
| **2** | **100** | **23:47** |
| 3 | 150 | 23:34 |
| 4 | 200 | 23:27 |

- **A timeout waits about the same with any limit,** 186 to 203 seconds at most in this table, because a batch always lasts [about 50 seconds](DESIGN_DETAILS.md#why-batches-of-100).
- **Resolve doesn't change.** It makes a few calls per pass, inside the same limit.
- **The cost of going faster** is for the others: with 4, we would leave them 1.

### If the gateway holds requests

The gateway must answer 429 at once when a quota is used up. **It must never hold a POST to send it later, or repeat it on its own.** A POST that the gateway holds can create its contract after we have given up on it:

| Time | What happens |
|---|---|
| 23:10:00 | Renew sends the POST. The gateway holds it |
| 23:10:35 | Renew hangs up: `UNCERTAIN`. The gateway still holds the POST |
| 23:12:35 | Resolve looks, and there is nothing: `APPROVED` |
| 23:12:40 | Renew sends it again, and this one goes through: **first contract** |
| 23:13:00 | The gateway releases the first POST: **second contract** |

### If there are many 429s: adapt the rate

With a fixed rate a peak night fits, [even if the others use almost everything](DESIGN_DETAILS.md#after-a-429). But we would take turns that they also need. If we saw many 429s, our limiter could look for the right rate during the night, in the same way that TCP shares a network:

| What happens | What the limiter does |
|---|---|
| The night starts | 2 calls per second, which is also the most it will ever use |
| A 429 | Half the rate, but never less than 0.25 |
| A minute without any 429 | 0.25 more, up to 2 |

The half, the minute and the 0.25 are starting points, to be tuned with real traffic.

- **There is a minimum.** Without it, several 429s in a row could leave Renew almost stopped.
- **The batch follows the rate.** It is worked out again in every pass, so that it still lasts about 50 seconds: 50 contracts with 1 call per second, and 25 with 0.5.
- **The tasks don't change.** There is still one for each contract, and the limiter decides when each one leaves.

If a peak night still didn't fit, I would start before 23:00. What isn't sent in time gets the default, as today. In theory a peak needs 4,000 POSTs in 175 minutes, about 0.4 calls per second. In the simulation, with its timeouts, 0.5 is enough: the last POST leaves at 01:27.

## 3. If customers can cancel

We assume that customers don't cancel: the brief doesn't mention it. I also assume that a cancelled contract stays on the Platform, with a mark that a GET shows. A customer can cancel, or change the end date, at any time. Who sees it depends on the day, counting back from the end of the source contract:

| When they cancel | Who sees it | What happens |
|---|---|---|
| D-45 to D-31, until Discovery's last sweep, between 22:00 and 23:00 | Discovery, every hour | `CANCELLED`: nothing was sent |
| After that sweep, until 01:55 on D-30, before or after their POST | Nobody until Sync, from 02:00 | They are renewed anyway: `MANUAL_REVIEW` |
| After that, until the contract ends | Sync, every hour | It depends on the table below |

| Source contract | Renewal, ours or the default | What Sync does |
|---|---|---|
| Can be renewed | Exists | Nothing: this is the normal case |
| **Cancelled,** or with a new end date | **Exists, not cancelled** | **`MANUAL_REVIEW`, with the reason `CANCELLED_AFTER_RENEWAL`.** A person opens a ticket, because the API can't cancel it |
| Cancelled, or with a new end date | Cancelled too, or none | `CANCELLED` |

It doesn't ask customer by customer, which would be about 16,500 calls. It lists the contracts that end in the next 30 days, 100 per page. That is about 180 calls, a minute and a half: two batches, one in each pass. If it is still running at 23:00 it is abandoned, like Discovery's. It then looks only at the customers whose contract is cancelled or no longer ends on that date.

**The schedule would hardly change.** Discovery already looks at all those contracts every hour. It would only have to read the mark and leave the case as `CANCELLED`. One more sweep at 22:50 would see most of the cancellations of the last hour.

**What we would accept.** Without a GET before each POST, a customer who cancels between Discovery's last sweep and their own POST is renewed anyway. That is less than two hours, even on a peak night, unless Pricing approves late. If Discovery was down, it also happens to everyone who cancelled meanwhile. Sync finds them all, and there is a month to fix it. If the business didn't accept it, [Renew would have to look](#4-if-renew-has-to-look-before-sending).

## 4. If Renew has to look before sending

Renew sends without looking because, with our assumptions, there is nothing to see. It would have to look in two cases: if somebody else can renew our customers before 02:00, because we would create a duplicate and nothing would notice, or if the business wants no unwanted renewals. There are two ways:

| | **A list, at 23:00** | **Each customer, before its POST** |
|---|---|---|
| How | GET of the contracts that end on that date, 100 per page | GET of the customer's contracts |
| Calls on a peak night | 40 more | 4,000 more |
| Last POST | 23:48 | 00:29 |
| With one call per second | 00:23 | 01:38 |
| Who cancelled before 23:00 | Seen, even if Discovery didn't run | Seen |
| Who cancels during the night, before their POST | Not seen: the list is from 23:00. Asking for it again every 15 minutes helps, for 40 calls each time | Seen |
| A renewal made by somebody else | **Not seen:** it ends on another date, so it isn't in the list | Seen |
| Who cancels after their POST | Not seen. It is for Sync | The same |

- **If the problem is cancellations,** or that we don't trust Discovery to have run, I would take the list. It costs a minute.
- **If somebody else can renew the customer,** only the GET of each customer helps. The batch would be 50, because each contract takes two calls. If it finds a contract with another tariff, the case goes to `MANUAL_REVIEW` with the reason `UNKNOWN_FOLLOW_ON`.
- **Resolve still asks customer by customer in both.** It needs to see the renewal, which isn't in the list.

## 5. If calls are slower

Hardly anything changes. Each contract has its own task, so a slow call delays no other, and a new POST still leaves every half second. This is a peak night if calls take longer than I assume:

| Seconds per call, in reality | Last POST |
|---|---|
| **2** | **23:47** |
| 4 | 23:49 |
| 8 | 23:55 |
| 15 | 00:03 |
| 28 | 00:21 |

All 4,000 are renewed in every one. Slower than that they would be timeouts, because we assume that the Platform gives up after 30 seconds. What grows is the number of POSTs open at once: with 15 seconds per call, about 30.

## 6. If the volume grows

| Contracts in one night | Starts | Last POST | Time left until 01:55 |
|---|---|---|---|
| 550, an average night | 23:00 | 23:08 | 2 h 47 min |
| **4,000, today's peak** | 23:00 | 23:47 | 2 h 8 min |
| 8,000 | 23:00 | 00:30 | 1 h 25 min |
| 10,000 | 23:00 | 00:53 | 1 h 2 min |
| 13,000 | 23:00 | 01:25 | 30 min |
| 15,000 | 23:00 | 01:48 | 7 min: about the maximum |
| 16,000 | 22:00 | 01:00 | 55 min |
| 16,000, with 4 calls per second | 23:00 | 00:41 | 1 h 14 min |

What matters is how much room is left when something goes wrong. This is the last POST, or how many contracts are not renewed or not known at 02:00, with `python simulate.py --volumes`:

| What goes wrong | 550 | 4,000 | 8,000 | 12,000 |
|---|---|---|---|---|
| Nothing else | 23:08 | 23:47 | 00:30 | 01:14 |
| One in four gets a 429 | 23:08 | 23:57 | 00:47 | 01:43 |
| All of them get a 429 | 23:12 | 00:20 | 01:37 | 5,093 left |
| One in ten times out | 23:10 | 23:58 | 00:55 | 01:51 |
| The Platform down for an hour, from 23:00 | 00:11 | 00:49 | 01:33 | 1,924 left |
| The Platform down for two hours | 01:11 | 01:49 | 3,261 left | 7,170 left |
| One in four a 429, one in ten times out and one in twenty a 500 | 23:13 | 00:16 | 01:26 | 2,927 left |

**I would act at about 10,000,** while there is still time to recover from an outage: with 10,000, one of 50 minutes fits, and after one of an hour 2 contracts are still in doubt at 02:00. In this order:

```mermaid
flowchart LR
  V{"More than about<br/>10,000 in a night?"}
  V -- "no" --> K["Nothing changes"]
  V -- "yes" --> A["Start at 22:00: 5,000 more<br/>Pricing can change its mind an hour less"]
  A -- "not enough" --> B["A higher limit<br/>if the company agrees"]
  B -- "not enough" --> C["Two nights<br/>half of them, a day earlier"]
```

- **More workers don't help.** One already uses our whole limit, and two could send the same contract.
- **Renew keeps its flow.** It makes more passes of the same 100 contracts.
- **Resolve doesn't notice.** There are more timeouts, but spread over more passes: still about two in each, checked in under four minutes at most, with 4,000 contracts or with 13,000.
- **What does get worse is the end of the night.** Retries go last, so on a night that is too full they are the first to be left out. It is the right order: every contract gets one chance before any gets two.
