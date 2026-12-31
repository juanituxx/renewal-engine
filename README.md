# Contract Renewal: Renew and Resolve

Part of a contract renewal engine for an energy supplier. It creates each approved contract **once** on the billing Platform, although sending the same POST twice creates two contracts and about 2% of the POSTs get no answer.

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

**It is a state machine saved in the database that also works as a priority queue, with safe retries.** Renew sends the approved contracts and never repeats a POST with no answer. Resolve looks two minutes later, and puts the contract back in the queue only if nothing was created.

```mermaid
flowchart LR
  Q[("THE QUEUE: APPROVED<br/>sent fewer times first")] -- "next 100" --> N["RENEW<br/>4 tasks, POST"]
  N -- "201" --> R["RENEWED"]
  N -- "no answer" --> U["UNCERTAIN<br/>waits 2 minutes"]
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
| **02:00 to 23:00** | Not built: Sync and Discovery, with [a batch in each pass](docs/DESIGN_DETAILS.md#sync-and-discovery-also-work-by-batches) |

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
| [renewals/settings.py](renewals/settings.py) | Every number: calls per second, tasks, batch and waits |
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
| `pytest` | **Checks** that everything works, with 27 tests | A minute |
| `python simulate.py --one-batch` | **Shows** one batch from the inside, and what happens to its timeouts | A second |
| `python simulate.py` | **Shows** a peak night of 4,000 contracts, pass by pass | About 10 seconds |
| `python simulate.py --compare` | **Shows** why there are 4 tasks and batches of 100 | A minute |

The simulation runs the real worker from 23:00 to 02:00. It never says if something is right or wrong: that is what the tests are for.

### `python simulate.py --one-batch`

**A timeout only stops its own task, and Resolve treats the two kinds of timeout differently.** It draws the 4 tasks side by side, and then follows three contracts. These are two of them:

```
C-2: timeout, but it was created
  23:00:00             saved as APPROVED
  23:00:00             saved as SENDING
  23:00:00  Renew      POST, 30 s: no answer
  23:00:30             saved as UNCERTAIN
  23:03:05  Resolve    GET, 2 s: contracts: K-2, K-9002
  23:03:07             saved as RENEWED

C-21: timeout, and it was not created
  23:00:00             saved as APPROVED
  23:00:13             saved as SENDING
  23:00:13  Renew      POST, 30 s: no answer
  23:00:43             saved as UNCERTAIN
  23:03:07  Resolve    GET, 2 s: contracts: K-21
  23:03:09             saved as APPROVED
  23:03:09             saved as SENDING
  23:03:09  Renew      POST, 2 s: 201, K-9100 created
  23:03:11             saved as RENEWED
```

- **C-2** had been created and only the answer was lost. Resolve finds it, and it isn't sent again.
- **C-21** was never created. Resolve only sees the old contract, `K-21`, so Renew sends it again.

### `python simulate.py`

**A peak night fits, and leaves no duplicates.** One line for each pass, and the result at the end:

```
                          Resolve                     Renew
  Pass  Starts    Lasts   checks  found  to retry     batch  renewed  timeouts
     1  23:00:00   90 s        0      0         0       100       96         4
     2  23:01:30   84 s        0      0         0       100       97         3
     3  23:02:54   73 s        2      0         2       100       98         2
     4  23:04:07   78 s        2      2         0       100       98         2
     5  23:05:25   90 s        3      2         1       100       97         3
     …
Last POST at 23:50:14. At 02:00:
  RENEWED        4000

Contracts whose first POST got no answer: 79
   36 sent once
   43 sent again, after Resolve had looked and not found them
    0 duplicates
Longest wait from a timeout to its check: 214 s
```

**Why 79 timeouts, and not 80.** Each contract has a 2% chance of a timeout, so 80 is the average and not a fixed number. With `--seed 1`, the default, it is 79 and always the same ones. Other seeds give more or fewer.

### `python simulate.py --compare`

**Where the 100 and the 4 come from.** The same night, changing one thing at a time:

```
The same night, 4000 contracts, 2 s per call
First with 4 tasks, then with batches of 100

  Batch size  Last POST  Not sent  Longest wait from a timeout to its check
          20   00:08:46         0       160 s
         100   23:50:14         0       214 s
         400   23:46:33         0       394 s
        4000   23:45:36         0      2524 s

       Tasks  Last POST  Not sent
           1   01:54:12         0
           2   00:29:48         0
           4   23:50:14         0
           8   23:45:15         0
```

Small batches finish later, and large ones leave the doubts open for longer. One task leaves no time to spare. Eight save five minutes, but put more POSTs at risk at once.

### Other numbers

| Option | What it changes | Example |
|---|---|---|
| `--calls-per-second 4` | Our share of the rate limit. The tasks and the batch follow it: 8 and 200 | Last POST at 23:28 |
| `--contracts 8000` | The volume | Last POST at 00:40 |
| `--response-time 4` | How long each call takes, in seconds | Last POST at 00:25 |
| `--renewal-tasks`, `--batch-size` | The tasks and the batch, by hand | |
| `--seed 2` | Which contracts get no answer | 93 timeouts |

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

- **The fake Platform,** in [fake_platform.py](simulation/fake_platform.py). A class with the two calls that we need, GET and POST, and no HTTP. It does what the brief says: two POSTs create two contracts, a new one takes a minute to appear, and a POST can time out with or without creating it. A test chooses what goes wrong: `fail_next_posts("C-1", Fault.TIMEOUT_CREATED)`.
- **The fake clock,** in [fake_clock.py](simulation/fake_clock.py). The code asks for the time in a single place, `clock.now()`, and the simulation replaces it while the night runs. When every task is waiting, asyncio would sleep until the next timer. Here, the clock jumps straight to that moment instead. So three hours take seconds, and the result is always the same.
- **The repository is the real one, with SQLite.** The simulation saves the cases already approved, because the steps before Renew aren't built.
- **The rate limit is not simulated.** [rate_limit.py](renewals/platform/rate_limit.py) is the code that would run in production, although the company would probably have a gateway for all its calls to the Platform. It gives out one turn every half second, and each call waits for its own.

## The tests

`pytest` runs 27 tests in about a minute. They use the real worker and database code, with the fake Platform and the fake clock.

| File | Tests | What it checks |
|---|---|---|
| [test_renew.py](tests/test_renew.py) | 13 | What each answer to a POST means, the batch, the 4 tasks, the rate limit and the hours |
| [test_resolve.py](tests/test_resolve.py) | 9 | After a timeout or a crash: wait, look, and send again only what isn't there |
| [test_rules.py](tests/test_rules.py) | 5 | The rules that are easier to see alone: status changes, priority, sizes and dates |

**When something goes wrong,** these are the ones to read first:

- `test_the_contract_was_created_so_it_is_not_sent_again`
- `test_nothing_was_created_so_it_is_sent_again`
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
| `REQUESTS_PER_SECOND` | 2 | Our share of the Platform's rate limit. An assumption |
| `SECONDS_PER_CALL` | 2 | How long a call takes. An assumption, to be measured |
| `BATCH_SECONDS` | 50 | How long we want a batch to last |
| `RENEWAL_TASKS` | 4 | Worked out: 2 calls per second × 2 seconds |
| `RENEWAL_BATCH_SIZE` | 100 | Worked out: 2 calls per second × 50 seconds |
| `ANSWER_TIMEOUT` | 35 s | When we hang up. The Platform gives up after 30, we assume |
| `WAIT_BEFORE_CHECKING` | 2 min | From a timeout until Resolve looks |
| `WAIT_AFTER_429` | 1 min | From a 429 until that contract can be sent again |
| `RENEWAL_STARTS`, `SUBMISSION_DEADLINE` | 23:00, 01:55 | When Renew and Resolve work |

## What it covers, and what it doesn't

**The code and the tests assume that:**

- The customer wants to go on, and only we renew them before 02:00.
- A contract that isn't visible a minute after the timeout was never created.
- 2 of the Platform's 5 calls per second are reserved for us.

What they cover is a POST with no answer, a 429, a rejected POST and a crash.

**Not built or tested:**

- **Discovery, Update recommendations, Close, Sync and Notify.** They are designed, and each file says what the step would do. Without Close and Sync, a contract that isn't sent by 01:55 stays `APPROVED`, one still in doubt stays `UNCERTAIN`, and [a rejected one](docs/DESIGN_DETAILS.md#a-post-that-the-platform-refuses) stays in `MANUAL_REVIEW`.
- **The HTTP calls to the real Platform.** [api.py](renewals/platform/api.py) says which two calls we need and how they can fail. Only the fake Platform implements them.
- **Pricing's API and UI,** to approve the tariffs. Contracts start already approved.
- **Protections for when an assumption is false,** such as cancellations or contracts that appear hours later. [ALTERNATIVES.md](docs/ALTERNATIVES.md) explains them.
- **What production needs:** Postgres, the lock that prevents two workers, the nightly cap and the kill switch.

## What I'd do next

1. **Confirm the assumptions before going forward.** With the Platform: whether it can still create the contract after a POST times out. With the business: whether a customer can cancel, or be renewed by somebody else, before our night.
2. **Agree with the other teams how our 2 calls per second are reserved.** [Two other ways of sharing them](docs/ALTERNATIVES.md#three-ways-to-share-the-limit) would also work: by day we would look less often, and with no guarantee at all Renew would adapt its rate.
3. **Write the HTTP client for the real Platform, and its configuration,** with the two calls in [api.py](renewals/platform/api.py). It has to tell a rejected contract from a 401 or a 403, which would affect the whole night.
4. **Build the rest of the steps,** starting with Sync, so that every customer's tariff is known.
5. **Connect Postgres, when the application starts.** Its address would come from an environment variable, because it has a password. It also needs the driver, the migrations and a test with it.
6. **Add the worker lock, the nightly cap and the kill switch,** and measure real response times.
7. **Prepare the application to be deployed:** its start-up, its configuration, the build and the packaging.

## How I used AI

I read the brief several times, and I had a lot of questions. But the first thing was to be clear about what the system is for, and only then how to build it. Otherwise it is easy to end up with more architecture than the problem needs.

Then I compared opinions from different sources, including Gemini, ChatGPT and Claude. They gave me many options, but none that really fitted this business. Several were much more complex, with separate services and a message queue, and those need a lot more coordination to stay consistent.

So I wrote down what I assumed for the questions I couldn't answer, and chose the design myself: a single worker, with several steps that each have one responsibility. It reminded me of my Operating Systems classes at university. A process can be interrupted and go on later, because its state is saved. That is what this needed: a state machine, with each step adapted to our time windows and to the rate limit.

With the design clear, I used Claude to write almost everything: the code, the tests, the diagrams and the documents. I made the design decisions and guided how the project is organized: one file per step, the rules of a case in its model, and short comments in the code, with an API reference that pdoc generates from them. I also decided which diagrams were needed to see the design and understand it. I also decided the rollout and how the work is shared out in the team, which documents the project needed (the design, its details and the alternatives), and what to change in the code. It took several iterations until the project was easy to follow just by looking at its files.

**Something I rejected:** Claude suggested sending contracts as soon as they were approved, up to two weeks early, so that one bad night wouldn't affect every contract due. I chose to send only on the last night. This product is built around Pricing, who need to be able to change their mind until the renewal night starts, and the API can't change a contract once it exists. The cost is that an outage lasting the whole window leaves that night's contracts on the default. I would confirm this decision with the business.

**What I changed:**

- **The wait after a timeout.** Claude's first version waited five minutes before checking again. I cut it to two: the brief says a new contract can take up to a minute to appear, and one more minute is enough margin.
- **What a 429 does.** It stopped the whole batch, but the next one started at once, so it only lost time. Now only that contract waits a minute, and the rest go on.
- **Fixed numbers.** The batch size and the number of tasks were written by hand. Now they are worked out from our calls per second, so if our share of the limit changes, we only change one number.
- **Test needs in production code.** The steps received the clock as a parameter, only so that the tests could use a fake one. Now they ask for the time in one place, and the simulation replaces it from outside.
- **The database connection.** Each repository opened its own. The real application will have more than one repository, so now they share it.
- **When the steps run.** In the design, Sync and Discovery looked only once an hour. But 2 calls per second are reserved for us, and Renew and Resolve have the night to themselves, so a more complex schedule made no sense. Now they work in every pass, from 02:00 to 23:00, in batches like Renew's.
- **Project organization.** The data models were all together, and the statuses were mixed with them. Now each model has its own file, the statuses and reasons have their own folder, and each thing has the same name everywhere. The renewal case also shows all the columns of the design, even the ones that only the steps not built would fill.

**How I reviewed it:** I read all the code line by line, ran it and tested it. Most of the changes above came from that.
