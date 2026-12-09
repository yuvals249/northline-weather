# Quickstart and Validation Guide

How to run the assistant locally and check that it meets the spec. Endpoint and field details
are in [contracts/api.md](contracts/api.md) and [data-model.md](data-model.md).

## Prerequisites

- Python 3.12+ and `uv`, or Docker with Compose v2.
- Settings come from environment variables (D48), listed in `.env.example`: copy it to `.env`
  (gitignored) and replace the `NORTHLINE_TOKENS` placeholder, its only active line; every other
  line is commented out and optional. For
  natural-language questions only: an xAI API key as `XAI_API_KEY`. Everything else works
  without it (D49).
- No NOAA access is needed: the data snapshot is in the repo.

## Setup

```bash
cp .env.example .env    # then replace the NORTHLINE_TOKENS placeholder; uncomment XAI_API_KEY if you have a key
uv sync                 # not needed for Docker
```

## Run

```bash
uv run --env-file .env northline serve   # API + analyst page on http://127.0.0.1:8000
docker compose up --build                # or: the same in a container (D50, D51)
uv run northline rank winter --region midwest   # committee list without the LLM
```

## Validate

| Check | Command or action | Expected |
|-------|-------------------|----------|
| Offline suite (engine, API, determinism, provenance, guardrails, FR-037 regressions) | `uv run pytest` | all pass, no network calls |
| Works with NOAA unreachable (SC-003) | `uv run pytest` (a fixture blocks all non-localhost network access); optionally run the server with networking off | all pass; the server answers structured requests |
| Winter ranking is identical (SC-001) | call `GET /v1/rankings/winter` 20 times with two tokens | identical JSON |
| Midwest example (US1) | ask "Which Midwest hubs get hit worst in winter?" in the UI | Chicago, Minneapolis, Kansas City, Columbus ranked, with figures, coverage, sources, data as of |
| Explain (US2) | follow up "why is Chicago above Kansas City?" | measure-by-measure comparison with weights |
| Lookup (US3) | ask "How many snow days did Denver have last year?" | calendar 2025 count, threshold, station, coverage, offer of winter 2025-26 |
| Hazards (US4) | ask "Miami vs Houston for hurricanes and flooding" | counts with sources; hurricanes `not_applicable` for inland hubs |
| Follow-up (US5) | ask an all-hazards ranking, then "ok, and without heat?" | same query with heat excluded, changed field shown |
| Refusals (US6) | ask "should we invest in Miami?", "how bad will next winter be?", an off-topic request | declined, evidence offered, nothing altered |
| Reported damage (FR-011) | ask "What has flooding cost Houston?" | separate labelled block with the flood note, event IDs per amount, blanks shown as "not reported", rankings unchanged |
| Winter damage (D13) | ask "What have winter storms cost Chicago?" | only NWS winter records on counted snow days, each naming its day, plus the number of records not included |
| No damage unless asked (D15) | ask "Which Midwest hubs get hit worst in winter?" | ranking with frequencies only, no damage block |
| Hurricane damage (D12) | ask "What have hurricanes cost Miami?" | only storms counted as hits, each amount naming its HURDAT2 storm; surge and flooding pointed to floods |
| CSV (FR-034) | click "Download CSV" | file with figures, sources, snapshot, config version |
| Docker Compose (D50, D51) | `uv run pytest -m docker` (needs Docker; uses a copy of `.env.example` with only the tokens filled in, never `.env`) | 6 pass: healthy on `/healthz` with the committed snapshot and config version, sign-in, rankings and CSV, the assistant disabled without a key, audit log on its volume, non-root and read-only |
| Settings from the environment (D48, D49) | start `serve` with `NORTHLINE_PORT=abc`, then without `NORTHLINE_TOKENS`, then without `XAI_API_KEY` | the first two stop with `configuration error:` naming the variable, never its value; the third starts with a warning that the assistant is disabled |
| Sign-in (D52) | open the page with no token stored; enter a wrong token; then the right one; reload; restart the server with other tokens and reload; stop the server and reload; enter a token typed with a Hebrew keyboard layout | the bar is open on load; the wrong token gives "Invalid sign-in token. Please enter it again." in the bar at once and never "Signed in."; the right one shows "Signed in."; a reload shows "Checking..." and then "Signed in."; with other tokens the reload clears the token with the invalid-token message; with the server down it shows "Not signed in.", the network message and Retry; the Hebrew one is refused before anything is sent. A 401 on Ask or the CSV shows its message once, in the bar, and puts the question back in the box |
| Config only (SC-008) | add a 13th hub in a copy of `config/hubs.toml`, rerun the suite's config test | passes without code changes |
| Live LLM eval (optional) | `uv run --env-file .env northline eval --live` (add `--model grok-4.3` to compare) | report per question: tool parameters, follow-ups, refusals, number guard, latency, cost |
| Provider failure | run with an invalid key | the question box answers, from the template (`narrative_source: "template"`), that the assistant is unavailable and names the structured endpoints; `GET /v1/rankings/...` and the CSV keep working |

## Refresh the data (operator only, needs internet)

```bash
uv run northline refresh          # builds a new snapshot; current one stays if anything fails
uv run pytest                     # prove it still works
```
