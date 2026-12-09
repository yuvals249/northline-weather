# Implementation Plan: Hub Weather Risk Assistant

**Branch**: `001-hub-weather-risk` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-hub-weather-risk/spec.md`

## Summary

Analysts ask plain-English questions about weather risk at Northline's hubs and get a sourced,
reproducible answer. A one-off refresh step downloads public NOAA data (GHCN-Daily station
observations, Storm Events, HURDAT2 hurricane tracks) into an immutable, versioned SQLite
snapshot that is committed to the repo. At question time nothing calls NOAA. A deterministic
Python engine computes every count, coverage figure, score and ranking from that snapshot and
the TOML configuration. An LLM behind a one-method provider interface (default: xAI
`grok-4.7`, alternative `grok-4.3`, both at low reasoning effort, set in config) only turns the
question into calls to read-only tools and writes a short narrative around the tool results.
Tool inputs are validated by our own models, and if the model fails or declines, a fixed template
renders the results instead (no fallback model). A number check rejects any figure
in the narrative that no tool returned. A FastAPI service exposes everything (with and without
the LLM) so the planning portal can use it later. Reported damage from NOAA event records is
shown in a separate labelled block, only when the question asks about cost, losses or
damage, and never enters a score. A single static HTML page is the analyst page. An
offline pytest suite (engine, determinism, provenance, guardrails, the three pilot regression
tests) plus an optional live LLM eval show it still works after a change.

## Technical Context

**Language/Version**: Python 3.12+ (developed on 3.15), managed with `uv`

**Primary Dependencies**: FastAPI + Uvicorn (API), Pydantic v2 (config, API and tool-input
models), `openai` Python SDK pointed at the xAI Responses API (`https://api.x.ai/v1`), `httpx`
(refresh downloads and API tests). Standard library for
storage (`sqlite3`) and config parsing (`tomllib`).

**Storage**: one SQLite file per snapshot under `data/snapshots/<snapshot_id>/`, plus a
`manifest.json` (sources, URLs, download time, last date per dataset, row counts, SHA-256).
Opened read-only at question time. Audit log as JSON Lines files under `var/audit/`.

**Testing**: pytest. Offline suite uses a small synthetic fixture snapshot and a scripted fake
LLM; optional live eval calls the configured xAI model with fixed questions.

**Target Platform**: local macOS/Linux for the interview (`uv run northline serve`); any free
container host later (optional).

**Project Type**: web service (API) with a thin static web UI and a CLI.

**Performance Goals**: structured endpoints under 1 s; LLM answers typically under 20 s and
always under the spec's one minute (SC-006).

**Constraints**: no network to data sources at question time (SC-003); identical output for
identical parameters, snapshot and config (SC-001); public data only; about one day of build.

**Scale/Scope**: a handful of users; 12 hubs (Atlanta confirmed by Northline); 12 stations x 30
years x 3 elements (about 0.4 M daily rows) plus filtered event records; snapshot well under 50 MB.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | How the design meets it | Status |
|-----------|-------------------------|--------|
| I. Deterministic rankings, LLM as interface | All figures and orders come from `engine/` pure functions over the snapshot; the UI renders the ranking table from tool output, not from LLM text; tie-break fixed in code | Pass |
| II. Every number traces to a source | Every figure is a `Figure` object with dataset, station or area, period, coverage, snapshot and config version; event-day counts carry every record ID; number guard blocks untraced numbers in the narrative | Pass |
| III. Data collected ahead, stored locally | `northline refresh` is the only code with network access to NOAA; answers read a committed snapshot; a failed refresh leaves the current snapshot | Pass |
| IV. Missing data is never zero | Missing or QC-failed values are stored as NULL; counts use only valid days; coverage per hub, measure and season; completeness rule from config flags hubs | Pass |
| V. Follow-ups keep context | Conversation keeps message history and last query; answers show parameters and a diff against the previous query; snapshot pinned per conversation | Pass |
| VI. Guardrails by construction | Tools are read-only functions over a read-only DB connection; no code execution, web or write tools; every tool input validated by our own models (xAI has no strict-schema mode); narratives from source records are not stored; input limits and rate limits; refusal rules in the system prompt and tested | Pass |
| VII. Evaluated after every change | Offline pytest suite incl. determinism, provenance, guardrails and FR-037 regressions; optional live eval | Pass |
| VIII. API first | FastAPI with OpenAPI docs; UI uses only the API; structured endpoints work without the LLM | Pass |
| IX. Honest refusals | System prompt rules plus eval cases for investment and forecast questions; evidence offered instead; if the model fails or declines, the fixed template answers, never a second model | Pass |
| X. Not applicable is not zero | Applicability per hub and hazard in `hubs.toml`; engine returns `not_applicable`, counts it as 0 risk with its weight kept and shows it as "not applicable", never 0 (spec D19) | Pass |
| XI. Configuration over code | `config/settings.toml` and `config/hubs.toml` hold every open-question value; config version = hash of both files without the model and server settings (D60), shown on every answer | Pass |
| XII. Narrow scope, done well | Build order: winter ranking end to end first, then explain, lookups, other hazards, follow-ups, changes | Pass |

No violations; Complexity Tracking is empty.

**Post-design re-check (after Phase 1)**: still Pass. The data model stores no free-text
narratives (removes an injection path, VI); the contracts expose every figure with provenance
(II); `tools.md` lists only read-only operations (VI); the number guard and fake-LLM tests make
VII enforceable offline.

## Project Structure

### Documentation (this feature)

```text
specs/001-hub-weather-risk/
├── plan.md              # This file
├── research.md          # Phase 0: decisions, rationale, alternatives
├── data-model.md        # Phase 1: entities, snapshot schema, config schema
├── quickstart.md        # Phase 1: run and validation guide
├── contracts/
│   ├── api.md           # HTTP API contract (portal and analyst page)
│   └── tools.md         # LLM tool contract (read-only)
└── tasks.md             # Phase 2 (/speckit-tasks, not created here)
```

### Source Code (repository root)

```text
pyproject.toml               # uv project, console script "northline"
config/
├── settings.toml            # thresholds, weights, windows, completeness, limits, LLM settings
└── hubs.toml                # hubs, stations, counties/zones, regions, hazard applicability
data/
└── snapshots/<snapshot_id>/ # weather.sqlite + manifest.json (committed)
src/northline/
├── config.py                # load and validate TOML, compute config version
├── snapshot.py              # open snapshot read-only, read manifest, list snapshots
├── refresh/                 # the only package that touches the network
│   ├── ghcn.py              # GHCN-Daily station CSVs
│   ├── storm_events.py      # Storm Events yearly detail files, filtered to hub areas
│   ├── hurdat2.py           # HURDAT2 Atlantic best tracks
│   └── build.py             # assemble a new snapshot + coverage report
├── engine/
│   ├── seasons.py           # season and window definitions
│   ├── measures.py          # per hub, measure, season counts and coverage
│   ├── ranking.py           # scaling, weights, tie-break, ranking result
│   ├── explain.py           # why A above B, why hub X is where it is
│   ├── damage.py            # reported damage block (only reader of damage columns)
│   └── changes.py           # diff between two snapshots
├── assistant/
│   ├── providers/
│   │   ├── base.py          # LLMProvider interface: respond(...) -> ProviderTurn
│   │   ├── xai_responses.py # xAI Responses API adapter (OpenAI SDK, store=false)
│   │   └── scripted.py      # scripted fake for tests, no network
│   ├── tools.py             # tool schemas, Pydantic input validation, dispatch to engine
│   ├── loop.py              # provider-agnostic tool loop, conversation state, template fallback
│   ├── prompt.py            # system prompt (scope, refusals, style)
│   ├── template.py          # fixed narrative built from tool results
│   └── guard.py             # input limits, rate limits, number guard, follow-up check
├── api/
│   ├── app.py               # FastAPI routes
│   ├── auth.py              # demo bearer tokens
│   └── models.py            # request/response models
├── audit.py                 # JSON Lines audit log
├── cli.py                   # northline refresh | serve | rank | eval
└── web/index.html           # analyst page (static, calls the API)
tests/
├── fixtures/                # tiny synthetic snapshot + config
├── unit/                    # seasons, measures, coverage, ranking, scaling, tie-break
├── contract/                # API responses match contracts/api.md
├── eval/                    # golden questions via scripted fake LLM, determinism, guardrails
├── regression/              # FR-037: LA blanks, two top threes, untraceable flood figure
└── integration/             # checks on the committed real snapshot
evals/live/                  # optional: fixed questions against the configured model
docs/design.md               # design document deliverable (later)
```

**Structure Decision**: a single Python package with clear layers (refresh, engine, assistant,
api). The engine has no dependency on the LLM or the API, so the committee list can always be
produced without the model (FR-031), and the tests can drive the engine directly. The LLM vendor
is isolated in `assistant/providers/`: switching model is a config change, switching vendor is a
config change plus one adapter.

## Complexity Tracking

No constitution violations to justify.
