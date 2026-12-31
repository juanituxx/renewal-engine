# If things change

The design depends on [a few assumptions](DESIGN_DETAILS.md#what-we-assume). This document says what would change, and what wouldn't, if one of them is wrong or the numbers change. None of it is in the code.

The times come from the simulation, with 4,000 contracts and 2 seconds per call unless it says otherwise. The variants of parts 1 and 4 come from temporary changes that are not included.

| What changes | Renew | Resolve | Sync, in the design |
|---|---|---|---|
| Nothing | Sends, and sends again what isn't there | Looks after 2 minutes | Finds which tariff each unconfirmed customer got |
| [A contract can be created later](#a-a-contract-can-be-created-up-to-x-minutes-later) | Same | Waits longer | Same |
| [It can be created at any time, or nobody knows](#b-it-can-be-created-at-any-time-or-nobody-knows) | Same, but looks before a retry | Gives each contract back once, at most | **Also looks for duplicates** |
| [Our share of the rate limit changes](#2-if-our-share-of-the-rate-limit-changes) | Other tasks and batch. Without a guarantee, a rate that adapts | Same | Looks less often, if the others can use our calls |
| [Customers can cancel](#3-if-customers-can-cancel) | Same, or looks before sending | Same | **Also looks for renewals that nobody wants** |
| [Somebody else can renew a customer](#4-if-renew-has-to-look-before-sending) | Looks before sending | Same | Same |
| [Calls are slower](#5-if-calls-are-slower) | More tasks | Same | Same |
| [The volume grows](#6-if-the-volume-grows) | Starts earlier, or gets more limit | Same | Same |

## 1. If the assumption about timeouts is wrong

The assumption: **a contract that isn't visible one minute after the timeout was never created.** It is how we read the brief: some of the POSTs that time out *were* created, and a new contract takes up to a minute to appear. We would ask the Platform to confirm it.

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
  P--xN: no answer, UNCERTAIN
  Note over N: goes on with other contracts
  Note over P: may create it up to 10 minutes later
  Note over R: after 12 minutes instead of 2
  R->>P: GET
  P-->>R: there or not, now it is certain
```

| 36 contracts created 10 minutes late | Last POST | Duplicates |
|---|---|---|
| Still waiting 2 minutes | 23:53 | **36** |
| Waiting 12 minutes | 23:58 | **0** |

Waiting costs almost nothing, because nobody stands still. **The price is paid at the end of the night.** From about X = 3, the 01:55 deadline would have to be earlier too, or a contract of ours could appear after the Platform's 02:00 job. With X = 10 it would be 01:45, and the last POST that can have a retry would leave at about 01:32 instead of 01:52.

Sync doesn't change. Once the wait is long enough, Resolve's answer is certain again, so there are no duplicates to look for.

### B. It can be created at any time, or nobody knows

Then no wait is long enough, and not finding a contract proves nothing. **Nobody can promise zero duplicates, not even by sending a single POST.** This can happen without any retry:

| Time | What happens |
|---|---|
| 23:00 | Our only POST gets no answer |
| 02:00 | The Platform sees no renewal, and adds the default |
| Later | The contract of our POST appears: the customer has two |

So never retrying wouldn't remove the risk, and it would leave on the default every customer whose POST was really lost. I would **retry once, and no more**:

```mermaid
flowchart LR
  U["UNCERTAIN"] -- "2 minutes later,<br/>Resolve looks" --> Q{"Is it there?"}
  Q -- "yes" --> R["RENEWED"]
  Q -- "no, after<br/>the first POST" --> A["APPROVED<br/>sent once more"]
  Q -- "no, after<br/>the second" --> K["stays UNCERTAIN"]
  K -- "from 02:00,<br/>in each pass" --> S["Sync looks until<br/>the source contract ends"]
```

The two minutes no longer prove anything, but they still avoid repeating what is already visible. In this variant Renew also looks before a retry, and only then: on a peak night a retry can wait for almost an hour, and the contract may have appeared since Resolve looked. That night 79 POSTs get no answer: 36 create their contract late, and 43 never do.

| The 36 contracts appear | Retries | Customers with two contracts | Lost POSTs left on the default |
|---|---|---|---|
| 4 hours later, after the 02:00 job | None | 36: ours and the default | 43 |
| | **One** | **36: both on the approved tariff** | **0** |
| 1 hour later, before the job | None | 0 | 43 |
| | **One** | **36** | **0** |

- **If they appear after 02:00, the retry adds no duplicates,** and those 43 customers get the approved tariff.
- **If they appear before, it does.** That is its cost. I accept it because a duplicate can be fixed: Sync finds it, and there is a month to cancel it. The default tariff stays.
- **Why not more than one.** Each POST could end as one more contract. This is the most that a customer could have:

| Retries | Contracts, at most |
|---|---|
| None | 2: our POST and the default |
| **One** | **3: our two POSTs and the default** |
| No limit | One for each POST, and the default |

Three needs both POSTs to get no answer and both contracts to appear after 02:00. Two or three are handled the same way: the case goes to `MANUAL_REVIEW` with the reason `DUPLICATE`, and a person asks to cancel the extra ones.

**This is the only case where Sync has to look for duplicates:**

| | As we assume | Here |
|---|---|---|
| A contract that Resolve or a 201 left as `RENEWED` | Finished | If any of its POSTs got no answer, Sync goes on looking until the source contract ends |
| Still `UNCERTAIN` at 01:55 | Sync looks until a contract appears | Sync looks until the source contract ends, because a second one may appear |
| Never sent, so on the default | Sync looks until the default appears | The same |
| Two or more contracts | Can't happen | `MANUAL_REVIEW`, with the reason `DUPLICATE` |

## 2. If our share of the rate limit changes

The brief says that the whole company shares 5 calls per second. It doesn't say how many are ours. We assume that 2 are reserved for us, day and night. [DESIGN_DETAILS.md](DESIGN_DETAILS.md#the-rate-limit) explains the gateway that reserves them, and shows what fits with more and with fewer.

### Three ways to share the limit

```mermaid
flowchart TD
  Q{"Of the 5 calls<br/>per second,<br/>what is ours?"}
  Q -- "2, reserved" --> A["WHAT WE ASSUME<br/>fixed rate<br/>Sync and Discovery in every pass"]
  Q -- "2, but the others can use<br/>what we leave" --> B["Same rate at night<br/>Sync and Discovery every hour"]
  Q -- "nothing: one limit<br/>for everybody" --> C["The rate adapts to the 429s<br/>Sync and Discovery every hour, or less"]
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class A built
```

| | At night: Renew and Resolve | By day: Sync and Discovery | Why |
|---|---|---|---|
| **Reserved** (what we assume) | 2 calls per second | A batch in every pass | What we don't use is lost, so saving calls gains nothing |
| **Lent** when we don't use it, or reserved only at night | The same | Every hour | About 1,900 calls a day in Discovery instead of 64,000. The others can use the rest |
| **Shared by everybody** | A rate that [adapts to the 429s](#without-a-guarantee-adapt-the-rate) | Every hour or less often, at that same rate | Nobody guarantees us anything, so we ask only for what we need |

**Every hour means something different in each step.** In Sync, the same customer isn't looked at again for an hour, with the `next_check_at` that Resolve already uses. In Discovery, a new sweep of the 15 dates starts an hour after the last one. In both the step still runs in every pass, and does nothing if nothing is due.

Looking less often doesn't break anything. It only delays what we learn:

| What arrives later | Who notices |
|---|---|
| A new contract appears for Pricing up to an hour later | Hardly anybody: Pricing has two weeks to approve it |
| We know the applied tariff up to an hour later | Hardly anybody: there are almost two days to tell the customer |
| A cancellation, if customers can cancel | The ones of the last hour before 23:00 are missed. One more sweep at 22:50 would see most of them |

What a shared limit does put at risk is a peak night, because Renew can't choose another moment.

### Another share: change one number

The tasks and the batch are worked out from our share, so there is only one number to change, `REQUESTS_PER_SECOND` in [settings.py](../renewals/settings.py). The formulas are [here](DESIGN_DETAILS.md#why-these-numbers). This is the same flow with twice the share:

```mermaid
flowchart LR
  B["Renewal batch<br/>200, not 100"] --> T["Renew<br/>8 tasks, not 4"]
  U["UNCERTAIN<br/>2 minutes later"] --> R["Resolve<br/>one at a time"]
  T & R --> L["Shared limit<br/>4 calls per second, not 2"] --> P["Platform"]
```

| Calls per second | Tasks | Batch | Last POST |
|---|---|---|---|
| 1 | 2 | 50 | 00:31 |
| **2** | **4** | **100** | **23:50** |
| 3 | 6 | 150 | 23:34 |
| 4 | 8 | 200 | 23:28 |

- **A timeout waits about the same with any share,** 196 to 218 seconds at most in this table, because a batch always lasts about 50 seconds.
- **Why the tasks have to follow.** With 4 calls per second and still 4 tasks, the night would end at 23:48 instead of 23:28: there is nobody to use the rest of the limit.
- **With 0.5 the formula gives a single task,** and each timeout stops everything: the last POST leaves at 01:54, with no room left. With two tasks it leaves at 01:30. So I would never go below two.
- **Resolve doesn't change.** It makes a few calls per pass, inside the same limit.
- **The cost of more tasks:** a Platform failure could leave 8 uncertain POSTs at once instead of 4. Resolve would check them two minutes later, as always.

### If the gateway holds requests

The gateway must answer 429 at once when a quota is used up. **It must never hold a POST to send it later, or repeat it on its own.** A POST that the gateway holds can create its contract after we have given up on it:

| Time | What happens |
|---|---|
| 23:10:00 | Renew sends the POST. The gateway holds it |
| 23:10:35 | Renew hangs up: `UNCERTAIN`. The gateway still holds the POST |
| 23:12:35 | Resolve looks, and there is nothing: `APPROVED` |
| 23:12:40 | Renew sends it again, and this one goes through: **first contract** |
| 23:13:00 | The gateway releases the first POST: **second contract** |

### Without a guarantee: adapt the rate

If the other applications can use the whole limit, there is no right number to write in the settings. Our limiter would look for it during the night, in the same way that TCP shares a network:

| What happens | What the limiter does |
|---|---|
| The night starts | 2 calls per second, which is also the most it will ever use |
| A 429 | Half the rate, but never less than 0.25 |
| A minute without any 429 | 0.25 more, up to 2 |

The half, the minute and the 0.25 are starting points, to be tuned with real traffic. The rest follows from the rate at each moment:

| Rate right now | Batch | Tasks |
|---|---|---|
| 2 calls per second | 100 | 4 |
| 1 | 50 | 4 |
| 0.5 | 25 | 4 |

- **There is a minimum.** Without it, several 429s in a row could leave Renew almost stopped.
- **The batch is dynamic.** It is worked out again in every pass, so that it still lasts about 50 seconds.
- **The tasks are not.** They stay at 4, worked out from the most we can use. With a lower rate some of them wait for their turn, and that costs nothing. With a single task, each timeout would stop everything.

It is not the same as [another guaranteed share](#another-share-change-one-number), where the rate is fixed all night and the tasks do change.

If a peak night still didn't fit, I would start before 23:00. What isn't sent in time gets the default, as today. **So the guarantee is needed to promise that a peak fits, and not to work on a normal night.** In theory a peak needs 4,000 POSTs in 175 minutes, about 0.4 calls per second. In the simulation, with its timeouts, 0.75 is enough: the last POST leaves at 00:51.

## 3. If customers can cancel

We assume that customers don't cancel: the brief doesn't mention it. I also assume that a cancelled contract stays on the Platform, with a mark that a GET shows. A customer can cancel, or change the end date, at any time. Who sees it depends on the day, counting back from the end of the source contract:

| When they cancel | Who sees it | What happens |
|---|---|---|
| D-45 to D-31, until Discovery's last sweep, at about 22:58 | Discovery, in each pass | `CANCELLED`: nothing was sent |
| After that sweep, until 01:55 on D-30, before or after their POST | Nobody until Sync, from 02:00 | They are renewed anyway: `MANUAL_REVIEW` |
| After that, until the contract ends | Sync, in each pass | It depends on the table below |

| Source contract | Renewal, ours or the default | What Sync does |
|---|---|---|
| Can be renewed | Exists | Nothing: this is the normal case |
| **Cancelled,** or with a new end date | **Exists, not cancelled** | **`MANUAL_REVIEW`, with the reason `CANCELLED_AFTER_RENEWAL`.** A person opens a ticket, because the API can't cancel it |
| Cancelled, or with a new end date | Cancelled too, or none | `CANCELLED` |

It doesn't ask customer by customer, which would be about 16,500 calls. It lists the contracts that end in the next 30 days, 100 per page. That is about 180 calls, a minute and a half with 4 tasks: two batches, one in each pass. If it is still running at 23:00 it is abandoned, like Discovery's. It then looks only at the customers whose contract is cancelled or no longer ends on that date.

**The schedule wouldn't change.** Discovery already looks at all those contracts in every pass, until just before Renew starts. It would only have to read the mark and leave the case as `CANCELLED`.

**What we would accept.** Without a GET before each POST, a customer who cancels between Discovery's last sweep and their own POST is renewed anyway. That is less than an hour, even on a peak night, unless Pricing approves late. If Discovery was down, it also happens to everyone who cancelled meanwhile. Sync finds them all, and there is a month to fix it. If the business didn't accept it, [Renew would have to look](#4-if-renew-has-to-look-before-sending).

## 4. If Renew has to look before sending

Renew sends without looking because, with our assumptions, there is nothing to see. It would have to look in two cases: if somebody else can renew our customers before 02:00, because we would create a duplicate and nothing would notice, or if the business wants no unwanted renewals. There are two ways:

| | **A list, at 23:00** | **Each customer, before its POST** |
|---|---|---|
| How | GET of the contracts that end on that date, 100 per page | GET of the customer's contracts |
| Calls on a peak night | 40 more | 4,000 more |
| Last POST | 23:52 | 00:26 |
| With one call per second | 00:33 | 01:44 |
| Who cancelled before 23:00 | Seen, even if Discovery didn't run | Seen |
| Who cancels during the night, before their POST | Not seen: the list is from 23:00. Asking for it again every 15 minutes helps, for 40 calls each time | Seen |
| A renewal made by somebody else | **Not seen:** it ends on another date, so it isn't in the list | Seen |
| Who cancels after their POST | Not seen. It is for Sync | The same |

- **If the problem is cancellations,** or that we don't trust Discovery to have run, I would take the list. It costs a minute.
- **If somebody else can renew the customer,** only the GET of each customer helps. The batch would be 50, because each contract takes two calls. If it finds a contract with another tariff, the case goes to `MANUAL_REVIEW` with the reason `UNKNOWN_FOLLOW_ON`.
- **Resolve still asks customer by customer in both.** It needs to see the renewal, which isn't in the list.

## 5. If calls are slower

This is a peak night with 4 tasks if calls take longer than I assume:

| Seconds per call, in reality | Last POST | Not sent in time |
|---|---|---|
| **2** | **23:50** | **0** |
| 4 | 00:25 | 0 |
| 6 | 01:00 | 0 |
| 8 | 01:36 | 0 |
| 9 | 01:53 | 0 |
| 10 | 01:54 | 360 |

So there is room for calls more than four times as slow, but not five. It has to be measured before going live, and then `SECONDS_PER_CALL` is the only number to correct. With 4 seconds there would be 8 tasks, and the night would end at 23:50 again.

## 6. If the volume grows

| Contracts in one night | Starts | Last POST | Time left until 01:55 |
|---|---|---|---|
| **4,000, today's peak** | 23:00 | 23:50 | 2 h 5 min |
| 8,000 | 23:00 | 00:40 | 1 h 15 min |
| 10,000 | 23:00 | 01:07 | 48 min |
| 13,000 | 23:00 | 01:42 | 13 min |
| 14,000 | 23:00 | 01:54 | None: about the maximum |
| 16,000 | 22:00 | 01:18 | 37 min |
| 16,000, with 4 calls per second | 23:00 | 00:53 | 1 h 2 min |

**I would act at about 10,000,** while there is still time to recover from an outage. In this order:

```mermaid
flowchart LR
  V{"More than about<br/>10,000 in a night?"}
  V -- "no" --> K["Nothing changes"]
  V -- "yes" --> A["Start at 22:00: 4,800 more<br/>Pricing can change its mind an hour less"]
  A -- "not enough" --> B["A larger share of the limit<br/>if the company agrees"]
  B -- "not enough" --> C["Two nights<br/>half of them, a day earlier"]
```

- **More workers don't help.** One already uses our whole share, and two could send the same contract.
- **Renew keeps its flow.** It makes more passes of the same 100 contracts.
- **Resolve doesn't notice.** There are more timeouts, but spread over more passes: still about two in each, checked in under four minutes at most, with 4,000 contracts or with 13,000.
- **What does get worse is the end of the night.** Retries go last, so on a night that is too full they are the first to be left out. It is the right order: every contract gets one chance before any gets two.
