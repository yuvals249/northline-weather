# Northline hub weather risk assistant

Northline Freight's analysts ask plain-English questions about weather risk at the company's
12 hubs ("Which Midwest hubs get hit worst in winter?", "ok, and without heat?") and get an
answer that is the same every time, with every number traced to public NOAA data.

```mermaid
flowchart LR
    analysts["Analysts<br/>analyst page"] -->|HTTPS + token| api
    portal["Planning portal<br/>later"] -.->|same API| api

    subgraph service["FastAPI service"]
        api["API<br/>sign-in, limits, audit log"]
        assistant["Assistant<br/>tool loop and checks"]
        engine["Engine<br/>rankings, figures, damage"]
    end

    api -->|structured endpoints| engine
    api -->|POST /v1/ask| assistant
    assistant <-->|question, tool calls| llm["xAI grok-4.7"]
    assistant -->|read-only tools| engine
    config["config/*.toml"] --> engine
    engine -->|read-only| snapshot[("Snapshot<br/>SQLite")]
    noaa["NOAA GHCN-Daily,<br/>Storm Events, HURDAT2"] --> refresh["Refresh<br/>only network code"]
    refresh -->|publishes a new snapshot| snapshot
```

The architecture in detail: [design document, section 4](docs/design.md#4-architecture).

![A winter ranking answer with its summary, checked text and table](docs/images/ranking-answer.png)

*A winter ranking answer with its summary, checked text and table.*

![Not-ranked hubs, parameters, sources and method under every answer](docs/images/ranking-sources.png)

*Not-ranked hubs, parameters, sources and method under every answer.*

- **Deterministic engine:** every count, score and ranking is computed by Python code from a
  stored data snapshot.
- **The language model's role:** xAI Grok picks read-only lookups and writes a few sentences
  around their results. A guard replaces its text with a fixed template if it contains a number
  no lookup returned.
- **Data:** NOAA station data (GHCN-Daily), NOAA Storm Events and NHC hurricane tracks
  (HURDAT2) for 1996-2026. They are downloaded ahead of time into a snapshot committed to this
  repository, so no question depends on NOAA being up.
- **Interfaces:** an HTTP API (for Northline's planning portal later); the analyst page, a web page that
  uses only that API (sign-in, answers with ranking, comparison and figure cards, sources and
  coverage notes, suggested follow-ups and the CSV export); and a command line that ranks hubs
  without the language model.

Reviewers: start with the summary at the top of docs/design.md; it covers the brief's six items
in order and links to each section. The design document, [docs/design.md](docs/design.md),
explains what was built and why, the key assumptions and decisions, the architecture and the known limitations. Every decision
(D1-D65) is listed in [docs/decisions.md](docs/decisions.md), and the evaluation in detail is
in [evals/README.md](evals/README.md).

## Run it in a few minutes

Pick Docker or uv. Neither needs a key to start: without one, everything works except the
assistant, which shows as unavailable. The commands below are the whole procedure, and both
paths use the sign-in token `demo-token-1`.

**With Docker** (Docker with Compose v2):

```bash
cp .env.example .env
sed -i.bak 's|^NORTHLINE_TOKENS=.*|NORTHLINE_TOKENS=analyst1:demo-token-1|' .env && rm .env.bak
docker compose up --build
```

Open http://127.0.0.1:8000 (or the port in `NORTHLINE_PORT`) and enter `demo-token-1` in the
sign-in bar at the top. The first build takes a few minutes.

**With uv** (Python 3.12 or later and [uv](https://docs.astral.sh/uv/)):

```bash
uv sync
NORTHLINE_TOKENS="analyst1:demo-token-1" uv run northline serve
```

Open http://127.0.0.1:8000 and enter `demo-token-1`. No `.env` file is needed.

**Without a key,** the analyst page, every structured endpoint (rankings, figures,
explanations, comparisons, damage, changes), the CSV export and the command line all work. The
question box and `POST /v1/ask` reply that the assistant is unavailable.

**With a temporary key.** To evaluate the assistant itself (`/v1/ask`) with a live model,
contact me at yuvals249@gmail.com and I will provide a temporary xAI key for the review period,
which I will revoke afterwards. Put it in `.env` and restart:
- Docker: in `.env`, change the line `# XAI_API_KEY=<your-xai-api-key>` to
  `XAI_API_KEY=` followed by the key, then run `docker compose up --build` again.
- uv: create `.env` the same way (`cp .env.example .env`, replace the `NORTHLINE_TOKENS` line,
  add the `XAI_API_KEY=` line), then run `uv run --env-file .env northline serve`.

Then ask "Which Midwest hubs get hit worst in winter?" and "ok, and without heat?". Every other
line in `.env` is optional ([Environment variables](#environment-variables)).

- **What runs:** the image holds only the code and its locked dependencies and runs as a
  non-root user (D50). The snapshot and config are mounted read-only from this checkout, the
  audit log is kept on the named volume `audit`, and the port is published on 127.0.0.1 only
  (D51). `.env` is never copied into the image.
- **Useful commands:** `docker compose logs app` (the startup lines show the settings in
  effect, without secrets); `docker compose exec app ls /app/var/audit` (the audit log);
  `docker compose down` (stop; add `--volumes` to delete the audit log too).

## Setup without Docker

You need Python 3.12 or later and [uv](https://docs.astral.sh/uv/). The repository pins Python
3.13 in `.python-version`.

```bash
uv sync
```

No NOAA access is needed: the data snapshot is in `data/snapshots/`.

Settings come from environment variables (D48). Copy `.env.example` to `.env` at the
repository root and replace the `NORTHLINE_TOKENS` placeholder; `.env` is gitignored. Only plain-English questions
(`POST /v1/ask` and the analyst page's question box) need a language model, so `XAI_API_KEY` is
optional: everything else works without a key, every test included.

## Run

The API needs at least one sign-in token, given as `user:token` pairs in `NORTHLINE_TOKENS`
(in `.env`, or exported); without one, `serve` stops with an error (D49).

```bash
uv run --env-file .env northline serve        # API and analyst page on http://127.0.0.1:8000
```

- **Analyst page:** open http://127.0.0.1:8000 and enter a token (for example `demo-token-1`) in
  the sign-in bar at the top. The page checks it with the server before showing "Signed in.",
  and again when the page reloads; it is kept for the browser session. A wrong token gets
  "Invalid sign-in token. Please enter it again.", and "Change token" switches to another (D52).
- **Using the page (D55):** each question gets one card: the answer, then its table, then the
  parameters, sources and method. Example questions on the empty page and follow-up chips under
  a ranking (from the answer's `follow_ups`, D59) fill the box without sending. Each answer has
  one badge saying why it is this text and what it was built from (`narrative_reason` and
  `narrative_basis`, D59). One question runs at a
  time; after 15 s the card says
  "Taking longer than usual...", and the page stops waiting after 75 s, since the server gives
  the model at most 60 s per question (D57). On a phone (under 640 px) the tables become one card
  per hub or measure, and New conversation is the "+" next to Ask.
- **API documentation:** the OpenAPI pages are at http://127.0.0.1:8000/docs.
- **Without a key:** `serve` starts with a warning that the assistant is disabled. The question
  box then replies that the assistant is unavailable and points to the structured endpoints,
  which keep working.

The committee ranking without the API or the language model:

```bash
uv run northline rank winter --region midwest   # Dana's first question
uv run northline rank all --exclude heat        # all hazards, without heat
uv run northline rank hurricane                 # one hazard alone
uv run northline rank winter --json             # the full result, with every source
```

### Main API endpoints

Every `/v1` endpoint takes `Authorization: Bearer <token>`; `GET /healthz` and the analyst page
(`GET /`) do not. The full contract is in
[contracts/api.md](specs/001-hub-weather-risk/contracts/api.md).

| Endpoint | What it returns |
|---|---|
| `POST /v1/ask` | A plain-English answer, with the structured results it came from |
| `GET /v1/rankings/{group}` | A ranking (`winter`, `all` or a single hazard), with figures, coverage and sources |
| `GET /v1/rankings/{group}.csv` | The same ranking as a CSV file |
| `GET /v1/explain` | Why a hub is where it is, or why one hub is above another |
| `GET /v1/hubs/{hub_id}/figures` | One hub's figures for a time window |
| `GET /v1/compare` | Hubs side by side on chosen hazards |
| `GET /v1/damage` | Damage reported in NOAA Storm Events, shown separately from every ranking |
| `GET /v1/changes` | What changed between two data snapshots |
| `GET /v1/meta` | Hubs, regions, hazards and the current snapshot |
| `GET /healthz` | Liveness: status, the snapshot served, its data-as-of date and the config version (no token) |

### See a change report

The repository ships one snapshot, so `GET /v1/changes` has nothing to compare and answers 404.
The change-report test builds a second fixture snapshot with two known edits (Alpha has one more
snow day in winter 2022-23; Charlie's snowfall is blank for two winters, so Charlie leaves the
winter and all-hazards rankings) and checks the report. To keep its two snapshots and look at the
report yourself:

```bash
uv run pytest tests/unit/test_changes.py -v --basetemp=var/changes   # 9 tests; keeps the snapshots
NORTHLINE_CONFIG=tests/fixtures/config NORTHLINE_SNAPSHOTS=var/changes/two0 \
  NORTHLINE_TOKENS="analyst1:demo-token" uv run northline serve
curl -H "Authorization: Bearer demo-token" http://127.0.0.1:8000/v1/changes
```

The report lists the changed figures and positions from `20261130T000000Z` to
`20261207T000000Z`. On the analyst page (with the xAI key in `.env` and `--env-file .env`), ask
"What changed for Charlie?" to see it as a table. `var/` is gitignored, and pytest replaces
`var/changes` on each run.

## Test

```bash
uv run pytest            # or: uv run northline eval
```

The offline suite has 924 tests and runs in about 30 seconds on a first run (about 17 s once
Python's caches are warm). The analyst page's tests run its JavaScript in Node.js, so Node must be
on the `PATH` (we used v26); without it those 56 tests are skipped, not run. A fixture blocks every network
connection except to localhost, and a scripted fake replaces the language model. The suite
covers:
- the engine;
- determinism;
- sources (provenance);
- the guardrails;
- follow-up questions;
- the API, and the analyst page in Node;
- the three failures Northline described from last spring's pilot;
- the environment variables and the Docker files, without starting Docker.

The Docker Compose smoke test (6 tests) is skipped by default. `uv run pytest -m docker` builds
the image, starts the stack with a throwaway env file (never your `.env`) and checks it answers.

## Live evaluation (calls xAI, costs money)

```bash
uv run --env-file .env northline eval --live --repeat 3                                    # 35 fixed cases
uv run --env-file .env northline eval --live --repeat 3 --questions evals/live/holdout.toml   # held-out set
uv run --env-file .env northline eval --live --model grok-4.3 --repeat 3                   # another model
```

- **What it does:** each case asks the configured model real questions and checks the tool and
  parameters chosen, refusals, the number guard and the other narrative checks.
- **Where results go:** every run is saved in full to `evals/results/` (a readable `.md` and a
  `.jsonl`). The saved files include the questions, tool calls, answers, checks, latency and
  cost.
- **The held-out set:** `evals/live/holdout.toml` must not be used to tune the prompt (D42).
- **More:** [evals/README.md](evals/README.md) explains each set, the results so far and how to
  read a results file.

## Refresh the data (operator only, needs internet)

```bash
uv run northline refresh   # builds a new snapshot; if anything fails, the current one stays in use
uv run pytest              # show it still works
```

- **How long it takes:** downloads are cached in `var/cache/`. A refresh takes about 30 minutes
  with an empty cache and about 12 seconds with a full one.
- **What it does:** a new snapshot is published only when every source loaded. Conversations
  already open keep the snapshot they started with and are told a newer one exists.
- **Committing a snapshot:** each snapshot adds about 33 MB to the repository. Commit one only
  when the data or the configuration really changed.

## Configuration

All configuration is in two files:
- **`config/hubs.toml`:** hubs, stations, counties and forecast zones, regions, and which
  hazards can affect each hub.
- **`config/settings.toml`:** thresholds, weights, time windows, the completeness rule, limits,
  the language model and source URLs.

Adding a hub or changing a threshold is a configuration change, followed by a refresh. Every
answer shows the configuration version: a hash of what affects the data and the scores, so the
model and server settings (`[llm]`, `[limits]`) are not in it and changing one needs no refresh
(D60). The model limits are `[llm].timeout_seconds` (30 s per request) and
`[llm].question_budget_seconds` (60 s per question); a higher value is rejected at start (D57).
An `.env` that still sets `NORTHLINE_LLM_TIMEOUT_SECONDS` above 30 (the old value was silently
ignored) now stops every command with a configuration error naming the variable: lower it to
30 or less, or remove it.

### Environment variables

Whatever changes from one environment to the next is an environment variable (D48), listed with
a comment in [.env.example](.env.example). Only `NORTHLINE_TOKENS` is active there; uncomment a
line and replace its placeholder to set another. A command-line flag beats its variable, and a variable
beats the default. The four `LLM` and limit variables override the TOML for one environment
without editing it, so the configuration version does not change; the model actually used is in
every audit line.

| Variable | What it does | Default when unset |
|---|---|---|
| `XAI_API_KEY` | xAI API key for the assistant | none: the assistant is disabled, everything else works |
| `NORTHLINE_TOKENS` | sign-in tokens, `user:token` pairs separated by commas; each token visible ASCII with no spaces (D52) | none: `serve` stops |
| `NORTHLINE_HOST` | address the server listens on | `127.0.0.1` |
| `NORTHLINE_PORT` | port the server listens on (Docker: the port published on 127.0.0.1) | `8000` |
| `NORTHLINE_CONFIG` | configuration folder | `config` |
| `NORTHLINE_SNAPSHOTS` | snapshots folder | `data/snapshots` |
| `NORTHLINE_SNAPSHOT` | snapshot ID to pin | the newest snapshot |
| `NORTHLINE_AUDIT_DIR` | audit log folder | `var/audit` |
| `NORTHLINE_CACHE_DIR` | download cache for `refresh` | `var/cache` |
| `NORTHLINE_LLM_MODEL` | xAI model | `[llm].model` (`grok-4.7`) |
| `NORTHLINE_LLM_BASE_URL` | provider API address | `[llm].base_url` (`https://api.x.ai/v1`) |
| `NORTHLINE_LLM_TIMEOUT_SECONDS` | seconds one model request may take: at most 30 s per request, and never more than [llm].question_budget_seconds, the limit for all of a question's requests (at most 60 s per question, set only in config) (D57); a higher value stops the command with a configuration error; overrides [llm].timeout_seconds | `[llm].timeout_seconds` (`30`) |
| `NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY` | questions per user per day | `[limits].max_questions_per_user_per_day` (`100`) |

An invalid value, or a placeholder left from `.env.example`, stops the command with an error that
names the variable and never shows its value (D49). `serve` prints the settings in effect at
startup, without secrets.

## Documents

- [docs/design.md](docs/design.md): the design document.
- [docs/decisions.md](docs/decisions.md): every decision (D1-D65), one line each, and the follow-ups.
- [evals/README.md](evals/README.md): the evaluation in detail.
- [specs/001-hub-weather-risk/spec.md](specs/001-hub-weather-risk/spec.md): the requirements,
  Northline's answers and the full text of decisions D1-D65.
- [specs/001-hub-weather-risk/plan.md](specs/001-hub-weather-risk/plan.md): the implementation
  plan.
- [specs/001-hub-weather-risk/research.md](specs/001-hub-weather-risk/research.md): the research
  notes (R1-R21).
- [specs/001-hub-weather-risk/data-model.md](specs/001-hub-weather-risk/data-model.md): the data
  model.
- [specs/001-hub-weather-risk/contracts/](specs/001-hub-weather-risk/contracts/): the API and
  tool contracts.
- [specs/001-hub-weather-risk/quickstart.md](specs/001-hub-weather-risk/quickstart.md): the
  validation checklist.
- [specs/001-hub-weather-risk/tasks.md](specs/001-hub-weather-risk/tasks.md): the task list.
