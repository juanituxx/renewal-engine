# Contract Renewal: Renew and Resolve

Part of a contract renewal engine. It creates each approved contract **once** on the billing Platform, although sending the same POST twice creates two contracts and about 2% of the POSTs time out.

This repository has:

- **The design** of the whole engine, in [two pages](DESIGN.md).
- **The code of its riskiest piece:** Renew and Resolve, the two steps that create each contract once.
- **Its tests, and a simulation** of a renewal night against a fake Platform.

**Contents:** [Quick start](#quick-start) · [How it works](#how-it-works) · [What is in the repository](#what-is-in-the-repository) · [The documents](#the-documents) · [The commands](#the-commands) · [How the simulation is made](#how-the-simulation-is-made) · [The tests](#the-tests) · [The settings](#the-settings) · [What it covers](#what-it-covers-and-what-it-doesnt) · [What I'd do next](#what-id-do-next) · [How I used AI](#how-i-used-ai)

## Quick start

You need Python 3.11 or later. On macOS or Linux:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
python simulate.py --one-batch
```

On Windows PowerShell, create the environment with `python -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1`. The rest is the same.

It needs no database, account or network: the data is in SQLite, in memory, and the Platform is a fake.

## Why this piece

It is the one that can hurt a customer. The same POST sent twice gives them two contracts, and cancelling one takes a support ticket and about three days. A timeout doesn't say if the contract was created, so we can neither repeat it blindly nor give it up.

## How it works

**It is a state machine saved in the database that also works as a priority queue, with safe retries.** Renew sends the approved contracts, and never repeats a POST that got no clear answer: a timeout or a 5xx. Resolve looks two minutes later, and puts the contract back in the queue only if nothing was created.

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

One worker repeats the same pass. Of its eight steps, three are built: Recover, Resolve and Renew, in that order. They only share the status of each case, so after a crash the worker reads it and goes on.

| Hour, in Madrid | What happens |
|---|---|
| **23:00** | Renew and Resolve start |
| **01:55** | From here on, no POST leaves |
| **02:00** | The Platform applies its default tariff to tonight's contracts that have no renewal |
| **02:00 to 23:00** | Not built: Sync and Discovery, [once an hour](docs/DESIGN_DETAILS.md#sync-and-discovery-look-once-an-hour) |

## What is in the repository

| Path | What it has |
|---|---|
| [renewals/worker.py](renewals/worker.py) | **Start here.** One pass of the worker: the eight steps, in order |
| [renewals/steps/](renewals/steps) | One file per step. Built: [renew.py](renewals/steps/renew.py), [resolve.py](renewals/steps/resolve.py) and [recover.py](renewals/steps/recover.py). The other five only say what they will do |
| [renewals/decisions.py](renewals/decisions.py) | The rule that Resolve applies to what it sees |
| [renewals/models/](renewals/models) | The two tables, `RenewalCase` and `SendAttempt`, and the rules of a case |
| [renewals/enums/](renewals/enums) | The lists of statuses, reasons and outcomes |
| [renewals/repositories/](renewals/repositories) | The only code that uses the database. [base.py](renewals/repositories/base.py) connects to it, once for all the repositories, and the priority queue is one of the queries in [renewal_case.py](renewals/repositories/renewal_case.py) |
| [renewals/platform/](renewals/platform) | The calls to the Platform, their errors, the timeout and the rate limit |
| [renewals/settings.py](renewals/settings.py) | Every number: calls per second, batch and waits |
| [renewals/business_time.py](renewals/business_time.py) | The dates and hours of a renewal, in Madrid time |
| [renewals/clock.py](renewals/clock.py) | The only place that reads the system clock |
| [simulation/](simulation) and [simulate.py](simulate.py) | The fake Platform, a clock that skips the waiting, and the simulated night |
| [tests/](tests) | The tests |

## The documents

| Document | What it explains |
|---|---|
| [DESIGN.md](DESIGN.md), also as [PDF](DESIGN.pdf) | The whole design in two pages: worker, steps, states, solution, failures, rollout and open questions |
| [docs/DESIGN_DETAILS.md](docs/DESIGN_DETAILS.md) | Renew and Resolve in depth, and where each number comes from |
| [docs/ALTERNATIVES.md](docs/ALTERNATIVES.md) | What changes if an assumption is false, the rate limit is shared in another way or the volume grows |
| [docs/diagrams/](docs/diagrams) | The [worker](docs/diagrams/worker.md), the [states](docs/diagrams/states.md), the [queue](docs/diagrams/queue.md), the [day hour by hour](docs/diagrams/night.md), [Renew](docs/diagrams/renew.md), [Resolve](docs/diagrams/resolve.md), [an outage](docs/diagrams/outage.md), the [rate limit](docs/diagrams/rate_limit.md) and the [deployment](docs/diagrams/deployment.md) |
| [docs/api/](docs/api) | The reference of the code: every public class and function, with its source and a search box |
| [docs/test_report.html](docs/test_report.html) | The result of the last run of the tests |

**The last two are web pages.** GitHub shows them as code, so download the repository and open `docs/api/index.html` or `docs/test_report.html` in a browser. The reference is made from the docstrings, with this command:

```
python -m pdoc renewals renewals.models.base simulation simulate -o docs/api
```

## The commands

Run them from the folder of the repository, with the environment active.

| Command | What it is for | Takes |
|---|---|---|
| `pytest` | **Checks** that everything works, with 29 tests | A minute |
| `python simulate.py --one-batch` | **Shows** one batch from the inside, and what happens to its timeouts and its 429 | A second |
| `python simulate.py` | **Shows** a peak night of 4,000 contracts, pass by pass | About 10 seconds |
| `python simulate.py --down 60` | **Shows** the same night when something goes wrong: 429s, timeouts, 500s or an outage, [alone or together](#make-things-go-wrong) | About 10 seconds |
| `python simulate.py --compare` | **Shows** 19 nights in a table, with more and more things going wrong. Also with [other volumes](#python-simulatepy---compare) | About a minute |
| `python simulate.py --volumes` | **Shows** when the night ends with 550, 4,000, 8,000 and 12,000 contracts | About two minutes |

The simulation runs the real worker from 23:00 to 02:00. It never says if something is right or wrong: that is what the tests are for.

### `python simulate.py --one-batch`

**A timeout holds up no other contract, and Resolve treats the two kinds of timeout differently.** It draws the first contracts of the batch, one under another, and then follows four. These are three of them:

```
C-2: timeout, but it was created
  23:00:00             saved as APPROVED
  23:00:00             saved as SENDING
  23:00:00  Renew      POST, 30 s: timeout
  23:00:30             saved as UNCERTAIN
  23:02:53  Resolve    GET, 2 s: contracts: K-2, K-9002
  23:02:55             saved as RENEWED

C-5: 429, so nothing was created
  23:00:00             saved as APPROVED
  23:00:02             saved as SENDING
  23:00:02  Renew      POST, 0 s: 429
  23:00:02             saved as APPROVED
  23:00:51             saved as SENDING
  23:00:51  Renew      POST, 2 s: 201, K-9099 created
  23:00:53             saved as RENEWED

C-21: timeout, and it was not created
  23:00:00             saved as APPROVED
  23:00:10             saved as SENDING
  23:00:10  Renew      POST, 30 s: timeout
  23:00:40             saved as UNCERTAIN
  23:02:55  Resolve    GET, 2 s: contracts: K-21
  23:02:57             saved as APPROVED
  23:02:57             saved as SENDING
  23:02:57  Renew      POST, 2 s: 201, K-9100 created
  23:02:59             saved as RENEWED
```

- **C-2** had been created and only the answer was lost. Resolve finds it, and it isn't sent again.
- **C-5** got a 429 from the gateway. Nothing was created, so it goes straight back to the queue and leaves in the next batch.
- **C-21** was never created. Resolve only sees the old contract, `K-21`, so Renew sends it again.

### `python simulate.py`

**A peak night fits, and leaves no duplicates.** One line for each pass, and the result at the end:

```
                          Resolve                     Renew
  Pass  Starts    Lasts   checks  found  to retry     batch  renewed  in doubt  429
     1  23:00:00   76 s        0      0         0       100       96         4    0
     2  23:01:15   52 s        0      0         0       100       96         4    0
     3  23:02:07   59 s        0      0         0       100       99         1    0
     4  23:03:06   76 s        2      1         1       100       99         1    0
     5  23:04:22   77 s        6      4         2       100       97         3    0
     …
Last POST at 23:46:56. At 02:00:
  RENEWED        4000

Contracts that were resolved (uncertain): 80
   40 not sent again
   40 sent again, after Resolve had looked and not found them
    0 duplicates
Longest wait until Resolve looked at one: 198 s
```

**Why 80 timeouts.** They are 2% of 4,000, as the brief says, and we assume that half of them create the contract. `--seed` decides which renewals they are: always the same ones with the same number.

### `python simulate.py --compare`

**How much can go wrong before some contracts get the default.** Each row is a whole night:

```
4000 contracts, 2 s per call

What goes wrong                      What happens
                                                    Not    Not                                             To
  429  timeout   500   422     down  Last POST  renewed  known  Resolved  Rejected  POSTs  Requests  Platform
    -       80     -     -        -   23:46:56        0      0        80         0   4040      4120      4120
  400       80     -     -        -   23:51:09        0      0        80         0   4440      4520      4120
 1000       80     -     -        -   23:56:30        0      0        80         0   5040      5120      4120
 4000       80     -     -        -   00:20:16        0      0        80         0   8040      8120      4120
12000       80     -     -        -   01:26:56        0      0        80         0  16040     16120      4120
16000       80     -     -        -   01:54:59      237      7        69         0  19800     19869      3869
    -      400     -     -        -   23:58:05        0      0       400         0   4200      4600      4600
    -      800     -     -        -   00:03:53        0      0       800         0   4400      5200      5200
    -     2000     -     -        -   00:19:58        0      0      2000         0   5000      7000      7000
    -       80   400     -        -   23:50:40        0      0       480         0   4240      4720      4720
    -       80     -    40        -   23:46:56        0      0        80        40   4040      4120      4120
    -       80     -     -   60 min   00:48:48        0      0       272         0   4240      4559      4559
    -       80     -     -  120 min   01:48:48        0      0       272         0   4240      4599      4599
    -       80     -     -  150 min   01:54:48     2016      3       232         0   2200      2531      2531

  400      400     -     -        -   00:05:17        0      0       400         0   4600      5000      4600
 1000      400   200     -        -   00:15:51        0      0       600         0   5300      5900      4900
 4000      800   400     -        -   00:42:16        0      0      1200         0   8600      9800      5800
 1000      400     -     -   60 min   01:15:08        0      0       572         0   5400      6039      5039
 1000      400   200    40   60 min   01:18:03        0      0       762        40   5500      6339      5339

Duplicates, in the 19 nights together: 0
```

**What goes wrong and what happens.** On the left, how many of the 4,000 renewals have each problem. They are [the options](#make-things-go-wrong), so any row can be repeated alone. On the right, how the night ends:

| Column | What it counts at 02:00 |
|---|---|
| Not renewed | Not sent in time. They get the default |
| Not known | Still in doubt: the last POST got no clear answer, and there was no time to look |
| Rejected | The Platform rejected them, and they wait for a person |
| Resolved | They were in doubt and no longer are. Most of them end up renewed |
| Requests | All the ones we make, POST and GET |
| To Platform | The ones that get past the gateway. A 429 never does |

A contract that isn't in the first three is renewed.

- **A 429 only takes one of our turns.** With one for each renewal we make 8,120 requests and the Platform still gets 4,120, as on a normal night. The peak ends at 00:20. It fits with up to about three for each, and [the calculation](docs/DESIGN_DETAILS.md#after-a-429) says why.
- **A POST in doubt costs more:** a GET, and another POST if the contract isn't there. But no other contract waits for it, so even 2,000 timeouts fit.
- **With the Platform down, what matters is when it is back.** A peak fits if it is by 01:00.
- **A rejected contract isn't sent again.** Those 40 wait for a person.
- **Several things at once add up.** Even 4,000 429s, 800 timeouts and 400 errors fit, by 00:42.

**With any other volume:** `python simulate.py --compare --contracts 550`. Each row keeps its share of the contracts: 1,000 of 4,000 are a quarter, so with 550 they are 138. The minutes down don't change.

### `python simulate.py --volumes`

**An average night of 550, the peak of 4,000, and two and three times the peak.** The same problems with each of them. Here they are percentages, because each night has a different number of contracts:

```
The last POST of each night and, in brackets, how many contracts are not renewed or
not known at 02:00

What goes wrong                          550              4000              8000             12000
Only the usual 2% of timeouts       23:07:33          23:46:56          00:30:20          01:14:24
25% get a 429                       23:08:16          23:56:30          00:47:29          01:43:03
All of them get a 429               23:12:21          00:20:16          01:37:00          01:54:59 (5093)
10% time out                        23:10:19          23:58:05          00:54:50          01:51:19
Down for one hour                   00:11:21          00:48:48          01:33:12          01:54:59 (1924)
Down for two hours                  01:11:21          01:48:48          01:54:59 (3261)   01:54:59 (7170)
25% a 429, 10% time out, 5% a 500   23:12:31          00:15:51          01:26:24          01:54:56 (2927)
The same, and down for one hour     00:15:15          01:18:00          01:54:24 (2270)   01:54:59 (6298)

Duplicates, in the 32 nights together: 0
```

- **An average night fits with any of these problems,** even with the Platform down for two hours.
- **The peak is the limit for two hours down.** With twice as many contracts, one hour fits and two don't.
- **Three times the peak doesn't fit after an outage,** or if all of them get a 429. That is why, [if the volume grows](docs/ALTERNATIVES.md#6-if-the-volume-grows), we would start earlier from about 10,000.

For any other volume, `--contracts` goes with `--compare` and with a single night: `python simulate.py --contracts 10000 --down 50`.

### Other numbers

| Option | What it changes | Example |
|---|---|---|
| `--calls-per-second 4` | Our limit. The batch follows it: 200 | Last POST at 23:27 |
| `--contracts 8000` | The volume | Last POST at 00:30 |
| `--response-time 4` | How long each call takes, in seconds | Last POST at 23:49 |
| `--batch-size 20` | The batch, by hand. [Why it is 100](docs/DESIGN_DETAILS.md#why-batches-of-100) | Last POST at 00:10 |
| `--seed 2` | Which contracts time out | Last POST at 23:45 |

### Make things go wrong

| Option | What it does | Example |
|---|---|---|
| `--throttled 1000` | 1,000 renewals get a 429 the first time. If there are more than contracts, some get several | Last POST at 23:57 |
| `--timeouts 400` | 400 renewals time out the first time, instead of 2% of them. Half create the contract | Last POST at 23:58 |
| `--errors 400` | 400 renewals get a 500 the first time. Half create the contract | Last POST at 23:51 |
| `--rejected 40` | 40 renewals get a 422 | 40 contracts in `MANUAL_REVIEW` |
| `--down 60` | No call gets an answer for 60 minutes, from 23:00 | Last POST at 00:49 |

They can go together: `python simulate.py --throttled 1000 --timeouts 400 --errors 200` ends at 00:16. They don't change `--one-batch`.

## How the simulation is made

**The worker, the steps, the client and the rate limiter are the real ones.** Only two things from outside are replaced, the Platform and the clock. Both are plain Python: no library simulates the API.

```mermaid
flowchart LR
  W["Worker, Renew and Resolve<br/>real code"] --> C["PlatformClient and RateLimiter<br/>real code"] --> F["FakePlatform<br/>in memory"]
  K["FakeClock"] -. "what time is it" .-> W
  K -.-> C
  K -.-> F
  classDef built fill:#0a6b5e,color:#fff,stroke:#0a6b5e
  class W,C built
```

- **The fake Platform,** in [fake_platform.py](simulation/fake_platform.py). A class with the two calls that we need, GET and POST, and no HTTP. It does what the brief says: two POSTs create two contracts, a new one takes a minute to appear, and a POST can time out with or without creating it. A test chooses what goes wrong: `fail_next_post_requests("C-1", Fault.TIMEOUT_CREATED)`. The simulation is told how many, and draws which ones at random, always the same with the same `--seed`.
- **The fake clock,** in [fake_clock.py](simulation/fake_clock.py). The code asks for the time in a single place, `clock.now()`, and the simulation replaces it while the night runs. When every task is waiting, asyncio would sleep until the next timer. Here, the clock jumps straight to that moment instead. So three hours take seconds, and the result is always the same.
- **The repository is the real one, with SQLite.** The simulation saves the cases already approved, because the steps before Renew aren't built.
- **The rate limit is not simulated.** [rate_limit.py](renewals/platform/rate_limit.py) is the code that would run in production. It is our own limit, and the gateway of the company has another one for everybody. It gives out one turn every half second, and each call waits for its own.

## The tests

`pytest` runs 29 tests in about a minute. They use the real worker and database code, with the fake Platform and the fake clock.

| File | Tests | What it checks |
|---|---|---|
| [test_renew.py](tests/test_renew.py) | 13 | What each answer to a POST means, the batch, the rate limit and the hours |
| [test_resolve.py](tests/test_resolve.py) | 11 | After a POST with no clear answer, or a crash: wait, look, and send again only what isn't there |
| [test_rules.py](tests/test_rules.py) | 5 | The rules that are easier to see alone: status changes, priority, the batch size and dates |

**When something goes wrong,** these are the ones to read first:

- `test_the_contract_was_created_so_it_is_not_sent_again`
- `test_nothing_was_created_so_it_is_sent_again`
- `test_without_a_clear_answer_nothing_else_is_looked_at_or_sent`
- `test_a_crash_with_posts_in_flight_does_not_create_a_duplicate`

To run fewer, or to see more:

```
pytest -v                          # all of them, one line for each
pytest tests/test_resolve.py       # one file
pytest -k crash                    # the ones with that word in their name
pytest -x                          # stop at the first one that fails
pytest tests/test_resolve.py::test_nothing_was_created_so_it_is_sent_again    # only one
```

**The report of the last run** is in [docs/test_report.html](docs/test_report.html). To make it again:

```
pytest --html=docs/test_report.html --self-contained-html
```

## The settings

They are constants in [settings.py](renewals/settings.py), each with its reason. The hours are in [business_time.py](renewals/business_time.py).

| Setting | Value | What it is |
|---|---|---|
| `REQUESTS_PER_SECOND` | 2 | Our own limit. The Platform's 5 are shared with the whole company |
| `BATCH_SECONDS` | 50 | How long Renew sends before the worker stops to look at what is in doubt: [why](docs/DESIGN_DETAILS.md#why-batches-of-100) |
| `RENEWAL_BATCH_SIZE` | 100 | Worked out: 2 calls per second × 50 seconds |
| `ANSWER_TIMEOUT` | 35 s | When we hang up. We assume that the Platform gives up after 30, with a 408 or a 504 |
| `WAIT_BEFORE_CHECKING` | 2 min | From a POST with no clear answer until Resolve looks |
| `RENEWAL_STARTS`, `SUBMISSION_DEADLINE` | 23:00, 01:55 | When Renew and Resolve work |

## What it covers, and what it doesn't

**The code and the tests assume that:**

- The customer wants to go on, and only we renew them before 02:00.
- A contract that isn't visible a minute after a timeout or a 5xx was never created.
- The Platform's 5 calls per second are shared through a gateway, and nobody guarantees us any. We stop at 2.

What they cover is a POST with no clear answer (a 408, any 5xx, or nothing in 35 seconds), a 429, a rejected POST and a crash.

**Not built or tested:**

- **Discovery, Update recommendations, Close, Sync and Notify.** They are designed, and each file says what the step would do. Without Close and Sync, a contract that isn't sent by 01:55 stays `APPROVED`, and one still in doubt stays `UNCERTAIN`. [A rejected one](docs/DESIGN_DETAILS.md#a-post-that-the-platform-refuses) stays in `MANUAL_REVIEW` in any case.
- **The HTTP calls to the real Platform.** [api.py](renewals/platform/api.py) says which two calls we need and how they can fail. Only the fake Platform implements them.
- **Pricing's API and UI,** to approve the tariffs. Contracts start already approved.
- **Protections for when an assumption is false,** such as cancellations or contracts that appear hours later. [ALTERNATIVES.md](docs/ALTERNATIVES.md) explains them.
- **What production needs:** Postgres, the lock that prevents two workers, the nightly cap and the kill switch.

## What I'd do next

1. **Confirm the assumptions before going forward.** With the Platform: whether it can still create the contract after a POST times out. With the business: whether a customer can cancel, or be renewed by somebody else, before our night.
2. **Ask for 2 calls per second reserved for us in the gateway.** Today nobody guarantees them, so we can't promise that a peak fits. If that isn't possible and there are many 429s, [Renew would adapt its rate](docs/ALTERNATIVES.md#if-there-are-many-429s-adapt-the-rate).
3. **Write the HTTP client for the real Platform, and its configuration,** with the two calls in [api.py](renewals/platform/api.py). It has to turn each status code into one of its errors, and tell a rejected contract from a 401 or a 403: bad credentials would send the whole night to `MANUAL_REVIEW`.
4. **Build the rest of the steps,** starting with Sync, so that every customer's tariff is known.
5. **Connect Postgres, when the application starts.** Its address would come from an environment variable, because it has a password. It also needs the driver, the migrations and a test with it.
6. **Add the worker lock, the nightly cap and the kill switch,** and measure real response times.
7. **Prepare the application to be deployed:** its start-up, its configuration, the build and the packaging. It has to start again by itself if an error that we don't expect stops it. Nothing is lost, but nobody renews until it is back.

## How I used AI

I read the brief several times, and I had a lot of questions. But the first thing was to be clear about what the system is for, and only then how to build it. Otherwise it is easy to end up with more architecture than the problem needs.

Then I compared opinions from different sources, including Gemini, ChatGPT and Claude. They gave me many options, but none that really fitted this business. Several were much more complex, with separate services and a message queue, and those need a lot more coordination to stay consistent.

So I wrote down what I assumed for the questions I couldn't answer, and chose the design myself: a single worker, with several steps that each have one responsibility. It reminded me of my Operating Systems classes at university. A process can be interrupted and go on later, because its state is saved. That is what this needed: a state machine, with each step adapted to our time windows and to the rate limit.

With the design clear, I used Claude to write almost everything: the code, the tests, the diagrams and the documents. I made the design decisions and guided how the project is organized: one file per step, the rules of a case in its model, and short comments in the code, with an API reference that pdoc generates from them. I also decided which diagrams were needed to see the design and understand it. I also decided the rollout and how the work is shared out in the team, which documents the project needed (the design, its details and the alternatives), and what to change in the code. It took several iterations until the project was easy to follow just by looking at its files.

**Something I rejected:** Claude suggested sending contracts as soon as they were approved, up to two weeks early, so that one bad night wouldn't affect every contract due. I chose to send only on the last night. This product is built around Pricing, who need to be able to change their mind until the renewal night starts, and the API can't change a contract once it exists. The cost is that an outage lasting the whole window leaves that night's contracts on the default. I would confirm this decision with the business.

**What I changed:**

- **The wait after a timeout.** Claude's first version waited five minutes before checking again. I cut it to two: the brief says a new contract can take up to a minute to appear, and one more minute is enough margin.
- **What a 429 does.** First it stopped the whole batch, and then that contract waited a minute. But the gateway would have refused any other contract at that moment, so the wait gained nothing. Now it goes straight back to the queue, and the rest go on.
- **The tasks of a batch.** Four tasks shared it, so slow calls kept all of them busy and part of our limit was lost. Now each contract has its own task, and the rate limit spaces them out.
- **Fixed numbers.** The batch size was written by hand. Now it is worked out from our calls per second, so there is only one number to change.
- **Test needs in production code.** The steps received the clock as a parameter, only so that the tests could use a fake one. Now they ask for the time in one place, and the simulation replaces it from outside.
- **The database connection.** Each repository opened its own. The real application will have more than one repository, so now they share it.
- **When the steps run.** For a while, Sync and Discovery looked in every pass, because I assumed that 2 calls per second were reserved for us. But the limit belongs to the whole company, so now they look once an hour and leave the rest to the others.
- **Project organization.** The data models were all together, and the statuses were mixed with them. Now each model has its own file, the statuses and reasons have their own folder, and each thing has the same name everywhere. The renewal case also shows all the columns of the design, even the ones that only the steps not built would fill.

**How I reviewed it:** I read all the code line by line, ran it and tested it. Most of the changes above came from that.
