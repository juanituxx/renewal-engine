# Contract Renewal Engine: design

**Goal.** Renew each contract **once**, on the approved tariff, before the Platform's default at 02:00, 30 days before it ends (D-30).

**The hard part is "once".** The same POST sent twice creates two contracts. About 2% of the POSTs time out, some 80 on a peak night, and some of those create the contract anyway. So we never repeat a POST without finding out first what happened to it.

**What we assume.** The customer wants to go on, only we renew them before 02:00, and a contract not visible a minute after a timeout or a 5xx was never created. We use at most 2 of the company's 5 calls per second. Section 3 and [docs/ALTERNATIVES.md](docs/ALTERNATIVES.md) say what changes if one of these is false. More in [docs/DESIGN_DETAILS.md](docs/DESIGN_DETAILS.md) and [docs/diagrams](docs/diagrams).

## 1. How it works

**One worker** repeats the same pass all day: eight steps, in this order. They never call each other: each takes from Postgres the cases in its status and leaves them in another. Renew sends up to 100 contracts in each pass, and then Resolve can look at what is in doubt. If it sends none, the worker pauses for a minute. Sync and Discovery look every hour. Pricing approves in its own UI, until 01:55. In green, what is built.

```mermaid
flowchart LR
  A["1. Recover"] --> B["2. Close"] --> C["3. Update<br/>recommendations"] --> D["4. Resolve<br/>23:00–01:55"] --> E["5. Renew<br/>23:00–01:55"] --> F["6. Sync<br/>02:00–23:00"] --> G["7. Notify"] --> H["8. Discovery<br/>02:00–23:00"]
  H -- "next pass: at once, or in a minute" --> A
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class A,D,E built
```

| Step | Time | What it does | Leaves the case |
|---|---|---|---|
| 1. **Recover** | Every pass | Finds the POSTs that a crash interrupted | `UNCERTAIN` |
| 2. Close | Every pass | At 02:00, gives up what was not approved or not sent | `EXPIRED` |
| 3.&nbsp;Update&nbsp;recommendations | Every pass | Reads the CSV; never changes an approved tariff | `PROPOSED` |
| 4. **Resolve** | 23:00–01:55 | Looks if a POST with no clear answer created the contract | `RENEWED`, `APPROVED` |
| 5. **Renew** | 23:00–01:55 | Sends the approved contracts. The only step that POSTs | `RENEWED`, `UNCERTAIN` |
| 6. Sync | Hourly, by day | Finds which tariff the customers not confirmed as renewed got | `RENEWED`, `EXPIRED` |
| 7. Notify | Every pass | Tells customers the tariff applied, ours or the default | `NOTIFIED` |
| 8. Discovery | Hourly, by day | Opens a case for each contract ending in 31 to 45 days | `PROPOSED`, `DETECTED` |

```mermaid
flowchart LR
  D[DETECTED] --> P[PROPOSED] --> A[APPROVED] --> S[SENDING] --> R[RENEWED] --> N[NOTIFIED]
  D -- Pricing sets a tariff --> A
  S -- no clear answer --> U[UNCERTAIN]
  U -- it is there --> R
  U -- it isn't, send again --> A
  A -- "02:00, not sent" --> E[EXPIRED + reason]
  S -- rejected --> M[MANUAL_REVIEW]
```

**The engineering solution: a state machine saved in the database, that is also a priority queue, with safe retries.**

- **State machine.** Only an `APPROVED` case can be sent, and `SENDING` is saved before the POST leaves. A crash can't hide one.
- **Priority queue.** It is a query: tonight's `APPROVED` cases, those sent fewer times first, so that a few contracts that always time out can't take the whole night. No message broker: it could deliver twice, and the steps only need to share a status.
- **Safe retries.** Renew never repeats a POST without a clear answer. Resolve puts it back in the queue only if nothing was created.

**Data.** `renewal_cases` (contract IDs, dates, status and reason, recommended, approved and applied tariff, next check), `send_attempts` (one per POST, saved before it), `notices` (saved with the applied tariff), `pricing_files`, `recommendations`.

## 2. Renew takes from the queue, Resolve puts back in it

```mermaid
flowchart LR
  Q[("THE QUEUE: APPROVED<br/>sent fewer times first")] -- "next 100" --> N["RENEW<br/>POST, one task each"]
  N -- "429: back" --> Q
  N -- "201" --> R["RENEWED"]
  N -- "no clear answer" --> U["UNCERTAIN<br/>waits 2 minutes"]
  U --> S["RESOLVE<br/>looks, GET"]
  S -- "it is there" --> R
  S -- "it isn't: back" --> Q
  classDef renew fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  classDef resolve fill:#8a4b08,color:#fff,stroke:#8a4b08
  class N renew
  class S resolve
```

Each contract has its own task. It waits for its turn in our rate limit, checks the time, saves `SENDING` and only then sends the POST. It doesn't look before: that would double the calls, and with these assumptions there is nothing to see.

| | What happens | What we do | The case |
|---|---|---|---|
| **Renew** sends | 201 | Save the ID of the new contract | `RENEWED` |
| | No clear answer: 408, 5xx or over 35 s | Resolve will look. No other contract waits | `UNCERTAIN` |
| | 429: nothing was created | Straight back to Renew's queue | `APPROVED` |
| | Any other 4xx: nothing was created | Not sent again. It stays there, for a person | `MANUAL_REVIEW` |
| **Resolve** looks | After 2 minutes, it is there | It isn't sent again | `RENEWED` |
| | After 2 minutes, it isn't | Back to Renew's queue, as many times as needed until 01:55 | `APPROVED` |
| | No clear answer either | If it is the first GET, nothing is sent in this pass | `UNCERTAIN` |

**We chose the 2 minutes:** one for the contract to appear and one of margin. After a 429 there is no wait.

**A simulated peak night:** 4,000 contracts, the last POST at 23:45. 79 time out: 36 are found and 43 sent again. No duplicates.

| Number | Value | Where it comes from |
|---|---|---|
| Rate&nbsp;limit | 2&nbsp;per&nbsp;second | Our own limit: it leaves 3 for the others. Over the 5, the company's gateway answers 429 |
| Tasks | 1&nbsp;per&nbsp;contract | The rate limit spaces them out: a POST every half second, however long each one takes |
| Batch | 100&nbsp;contracts | 2 calls per second × 50 seconds. Then we stop to look at what is in doubt ([why 100](docs/DESIGN_DETAILS.md#why-batches-of-100)) |
| Window | 23:00–01:55 | We stop 5 minutes before the 02:00 job: up to 90 seconds until it can see a contract, and a margin |

## 3. If an assumption changes

| If… | What changes |
|---|---|
| We take another limit | One number. With 1 call per second: batches of 50, and a peak ends at 00:19. With 0.5, at 01:29 |
| The others are busy | We keep trying. If they use 4.5 of the 5, a peak ends by 00:10. Only a reserved quota can promise it ([more](docs/ALTERNATIVES.md#three-ways-to-share-the-limit)) |
| Calls are slower | Almost nothing, because no contract waits for another: with 15 seconds per call, a peak ends at 00:00 |
| Volume grows | About 15,000 fit. At 10,000 we start at 22:00, and then ask for a higher limit |
| Customers can cancel | Discovery sees it, until its last look. Later, a ticket. Or a GET before each POST: 00:26 |
| Somebody&nbsp;else&nbsp;renews | The same GET before each POST: twice the calls, in batches of 50 |

## 4. What we'd leave out of the first version, and why

| What | Why |
|---|---|
| Peak nights of 4,000 | We open the renewals little by little. What is over the nightly cap gets the default, as today |
| A rate that adapts to the 429s | A peak fits without it, even if the others are busy. It is the next step if there are many |
| A Pricing UI with more than the basics | To approve on time, Pricing only has to see the cases, change a tariff and approve in bulk |

The eight steps, Pricing's API and a basic UI are all in it: without them the system doesn't work.

### What this delivery doesn't include, and why

Close, Update recommendations, Sync, Notify and Discovery, and Pricing's API and UI, are in the design but not programmed or tested. I built the riskiest part first: Renew, Resolve and Recover.

## 5. What could go wrong

Duplicates can't happen if we are right about the timeouts: that is why it is the first question in section 7.

| Failure | How we notice | What happens next |
|---|---|---|
| Down&nbsp;at&nbsp;23:00,&nbsp;back&nbsp;before&nbsp;01:55 | No&nbsp;heartbeat&nbsp;in&nbsp;10&nbsp;minutes | Renew starts late. A peak fits if we are back by 01:05 |
| Down&nbsp;halfway,&nbsp;back&nbsp;before&nbsp;01:55 | The same | Recover marks what was in flight, Resolve looks, Renew goes on |
| Down, and back after 01:55 | The same | No more POSTs. What was not sent expires, and gets the default |
| Still in doubt at 01:55 | Cases in `UNCERTAIN` | Not sent again. From 02:00 Sync finds which tariff they got |
| The Platform refuses a POST | Case in `MANUAL_REVIEW` | It stays there, for a person. The customer gets the default |
| Platform down, or gateway full | No clear answers, or 429s | We keep trying until 01:55. A peak fits if it is back by 01:00 |
| The Platform's 02:00 job fails | No new contract by 08:00 | Alert; Sync keeps looking, and nobody creates it by hand |
| Customer notified too late | Not sent on D‑30 | Very unlikely: we would have to be down for almost two days |
| Pricing is late to approve | Reminders,&nbsp;D‑35&nbsp;and&nbsp;D‑32 | It can still approve until 01:55. We never approve automatically |
| CSV missing or corrupt | No valid file for today | Keep using the last valid file, and alert |

## 6. Rollout: three engineers, 8 weeks, the first real renewals

<table>
<tr><th>Weeks</th><th>Me, leading</th><th style="white-space:nowrap">Engineer 2: engine</th><th style="white-space:nowrap">Engineer 3: Pricing</th><th>Move on when</th></tr>
<tr><td><b>1. Agree</b></td><td>Questions, design, planning</td><td>Tables and pipeline</td><td>API model</td><td style="white-space:nowrap">We know if a retry is safe</td></tr>
<tr><td><b style="white-space:nowrap">2–4. Build</b></td><td>Renew, Resolve, Recover, staging</td><td>Discovery, CSV, Close, Sync</td><td>Its API and its UI</td><td style="white-space:nowrap">Each part works in staging</td></tr>
<tr><td><b>5. Test</b></td><td>The whole system, deployed in staging</td><td>Notify</td><td>Pricing tries the UI</td><td style="white-space:nowrap">A night with failures passes</td></tr>
<tr><td><b style="white-space:nowrap">6. Shadow</b></td><td colspan="3">In production with real data, but no POSTs or notices. Pricing approves the pilot</td><td>Same list as the Platform</td></tr>
<tr><td><b>7. Pilot</b></td><td colspan="3">20 real renewals a night, with an engineer watching</td><td style="white-space:nowrap">No duplicates or late notices</td></tr>
<tr><td><b>8. Grow</b></td><td colspan="3">100 a night, then an average night of 550. If something fails, we don't go up</td><td>The same</td></tr>
</table>

**Three projects,** each with its own tests, pipeline and releases: the engine, Pricing's API and its UI. **Three environments:** development, staging with a fake Platform (from week 2) and production (from week 6, with a nightly cap and a kill switch) ([more](docs/DESIGN_DETAILS.md#deployment)).

## 7. Open questions

| Question | Who | Assumed meanwhile |
|---|---|---|
| If a contract isn't visible a minute after a timeout or a 5xx, was it never created? | Platform | Yes: it is how we read the brief |
| Does the Platform have a test environment? How long is a call? | Platform | No, we fake it; 2 seconds |
| Is the 02:00 job on Madrid time? When does it finish? | Platform | Yes; unknown, so Sync keeps looking |
| Does the Platform tell customers about a default renewal? | Platform | No, so we do |
| Can 2 of the 5 calls per second be reserved for us, at night? | Other&nbsp;teams | No: we stop at 2 by ourselves |
| Can a customer cancel, or be renewed by others, before our night? | Business | No, so Renew sends without looking |
| Does "told" mean that the notice was sent, or received? | Legal | Sent |
| Does Pricing approve in bulk? Can it change a tariff? Until when? | Pricing | Yes; until 23:00; approve, until 01:55 |
