# Research: Hub Weather Risk Assistant

Phase 0 output. Each entry: Decision, Rationale, Alternatives considered. The one-line "why"
for each main technology choice is written to be copied into the design document.

## R1. Language and tooling

- **Decision**: Python 3.12+ with `uv` for environments, locking and running.
- **Rationale**: the brief prefers Python; `uv` gives a one-command, reproducible setup for the
  interview (`uv sync`, `uv run`).
- **Alternatives**: pip + venv (slower, no lockfile by default); Poetry (heavier for one day).

## R2. Storage: versioned SQLite snapshot

- **Decision**: each snapshot is `data/snapshots/<snapshot_id>/weather.sqlite` plus
  `manifest.json`, committed to the repo and opened read-only (`mode=ro`) at question time.
  `snapshot_id` is the UTC build time, for example `2026-12-08T1500Z`.
- **Why (design doc)**: a single file needs no server, works offline in the interview, is in
  the standard library, can be opened read-only, and makes "which data answered this" one ID.
- **Alternatives**: PostgreSQL (needs a server, nothing to gain at this size); DuckDB/Parquet
  (fast analytics, but an extra dependency for about 0.4 M rows); CSV files (no indexes, easy to
  mutate by accident).

## R3. Configuration

- **Decision**: two TOML files, `config/settings.toml` (thresholds, weights, windows,
  completeness rule, limits, LLM settings) and `config/hubs.toml` (hubs, stations, counties and
  zones, regions, hazard applicability), parsed with `tomllib` and validated with Pydantic.
  The config version is the first 12 hex characters of the SHA-256 of both files.
- **Rationale**: every value Northline might still answer lives here (Principle XI); TOML is
  readable by non-developers and needs no extra parser; the hash makes each answer name the exact
  settings used.
- **Alternatives**: YAML (extra dependency, implicit typing surprises); a database table
  (harder to review in a pull request).

## R4. API framework

- **Decision**: FastAPI with Pydantic response models, served by Uvicorn.
- **Why (design doc)**: typed request and response models and automatic OpenAPI docs give Sam's
  portal team a documented contract for free, with very little code.
- **Alternatives**: Flask (no built-in schema or docs); Django (far more than needed).

## R5. Demo UI

- **Decision**: one static `index.html` with plain JavaScript, served by the same FastAPI app,
  calling only the public API. It shows the narrative, the ranking table rendered from the
  structured result, the parameters used, sources and a CSV download link.
- **Why (design doc)**: the thinnest possible client proves the API is complete and keeps Sam's
  "not another website" concern small; nothing to build or install.
- **Alternatives**: Streamlit or Gradio (fast, but would call Python directly instead of the
  API, breaking Principle VIII); React (build tooling for no gain).

## R6. LLM provider and tool calling

- **Decision**: Claude via the official `anthropic` Python SDK, model `claude-opus-5-5` (set in
  config). Messages API with a manual tool loop, read-only tools defined with `strict: true` and
  `tool_choice: auto`, adaptive thinking (the model default; it cannot be turned off on this
  model) with `effort` set explicitly in config (default `medium`), stable system prompt and
  tools cached with prompt caching, and the server-side refusal fallback
  (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`) enabled.
- **Why (design doc)**: the brief allows any provider; Claude has reliable tool use, and a manual
  loop lets us log every tool call for audit and check every number before an answer leaves the
  server.
- **Details that shape the code**:
  - Forced tool use (`tool_choice` `any` or `tool`) returns an error on this model, so the
    system prompt instructs tool use and the loop re-asks once if no tool was called for an
    in-scope question.
  - The assistant's full `response.content` is appended to the conversation unchanged
    (append-only history), which keeps thinking blocks valid across follow-ups.
  - Tool inputs are parsed as JSON and validated against Pydantic models before running.
  - `stop_reason` is checked before reading content (`refusal`, `max_tokens`).
  - Credentials: `ant auth login` or `ANTHROPIC_API_KEY`; never committed.
- **Alternatives**: Claude Managed Agents (Anthropic hosts the loop and a code sandbox; rejected
  because Principle VI allows read-only tools only, data must stay local, and every tool call must
  pass our own audit and number checks); the SDK's beta tool runner (less code, but the manual loop
  gives the audit and conditional execution we need without a beta dependency); OpenAI or a local
  model (no advantage for this brief; the provider sits behind one module so it can be swapped if
  Northline's security answer requires it).

## R7. Public data sources

- **Decision**:
  - **GHCN-Daily** per-station CSV from NCEI for SNOW, TMIN and TMAX, with quality flags.
  - **NOAA Storm Events** yearly "details" CSV files (bulk download), filtered at refresh to
    the configured counties and zones and to event types Ice Storm, Flood, Flash Flood, Coastal
    Flood, Storm Surge/Tide, Tornado, Hail and Thunderstorm Wind. Free-text narrative columns
    are dropped.
  - **HURDAT2** Atlantic best-track file from NHC.
  - Exact URLs and file names are stored in `config/settings.toml` and recorded in the snapshot
    manifest. They are checked when the refresh task is implemented.
- **Rationale**: all free and official; together they cover every hazard in the spec.
- **Alternatives**: FEMA National Risk Index (community losses, not Northline's; optional context
  only); NOAA billion-dollar disasters (retired after 2024, national scale); paid APIs (excluded).

## R8. Hub stations (to confirm at refresh)

- **Decision**: one GHCN-Daily station per hub, the main airport station:

  | Hub | Station ID | Station |
  |-----|------------|---------|
  | Chicago | USW00094846 | O'Hare |
  | Minneapolis | USW00014922 | Minneapolis-St Paul |
  | Kansas City | USW00003947 | Kansas City Intl |
  | Columbus | USW00014821 | Columbus (John Glenn) |
  | Denver | USW00003017 | Denver Intl |
  | Dallas | USW00003927 | Dallas-Fort Worth |
  | Houston | USW00012960 | Houston Bush Intercontinental |
  | Miami | USW00012839 | Miami Intl |
  | Memphis | USW00013893 | Memphis Intl |
  | Los Angeles | USW00023174 | Los Angeles Intl |
  | Seattle | USW00024233 | Seattle-Tacoma |

- **Rationale**: airport stations have the longest, most complete records. IDs are from memory
  and MUST be checked against the NCEI station list during the refresh task; the refresh fails
  if a station name does not match the configured name.
- **Alternatives**: NOAA ThreadEx city records (stitch moved stations, but not in GHCN-Daily
  format); several stations per hub (better coverage, more complexity; possible later via config).

## R9. Units and thresholds

- **Decision**: GHCN-Daily stores snowfall in mm and temperature in tenths of °C, converted from
  US observations. Values are converted back to the observed US units before thresholds are
  applied: snowfall to inches rounded to 0.1 (so 1.0" stored as 25 mm counts as 1.0"),
  temperature to whole °F. Values with a failed quality flag are treated as missing. A trace of
  snow counts as below 0.1".
- **Rationale**: avoids edge errors at exactly the threshold, and keeps every figure in the units
  Northline uses.
- **Alternatives**: comparing in metric with converted thresholds (25.4 mm vs stored 25 mm
  misses exact 1.0" days).

## R10. Event areas (counties and NWS forecast zones)

- **Decision**: each hub lists in `hubs.toml` the county (state FIPS + county FIPS) and the NWS
  forecast zone names it matches. County-based types (Flash Flood, Tornado, Hail, Thunderstorm
  Wind) match on FIPS; zone-based types (Ice Storm, Flood, Coastal Flood, Storm Surge/Tide) match
  on state and zone name. The refresh report lists matched records per hub, type and year, so a
  year with no matches is visible.
- **Rationale**: Storm Events files events by county or by forecast zone depending on type, and
  zone numbers have changed over 30 years, so names are the more stable key. Matching is in
  config, so it can be corrected without code.
- **Limitation (stated in the design doc)**: for event records we cannot detect a missing report;
  an empty year means "no event recorded", which is shown as such, not as a measured zero. The
  most recent months may be incomplete at the source, and answers covering them say so.

## R11. Hurricane hits

- **Decision**: from HURDAT2, a storm counts for a hub in a year if any point on its track,
  linearly interpolated to hourly positions between best-track fixes, is within 50 nautical miles
  of the hub's station with sustained winds of 64 kt or more. Distance by the haversine formula.
- **Rationale**: matches the spec assumption (NHC's standard 50 nmi radius and 64 kt hurricane
  definition); interpolation stops a fast storm "skipping" a hub between 6-hourly fixes.
- **Alternatives**: raw fixes only (can miss hits); wind radii data (not available for the whole
  period).

## R12. Scoring and determinism

- **Decision**: per measure, each hub's figure is divided by the highest hub's figure (0 to 1;
  if the highest is 0, all scaled values are 0). Score = weighted average over the measures that
  apply and have sufficient data, with weights renormalised over those measures and shown. Ties
  (scores equal after rounding to 4 decimals) are broken by higher snow-day average, then hub
  name, and marked as tied. Results are computed with sorted inputs and rounded only for display.
- **Rationale**: simple, explainable to Finance, and identical on every run.
- **Alternatives**: rank-sum (loses magnitude); z-scores (harder to explain, unstable with 11
  hubs).

## R13. Keeping the LLM away from the numbers

- **Decision**: the answer has two parts: `results` (structured tool output, rendered by code)
  and `narrative` (LLM text, a few sentences). A number guard extracts every number in the
  narrative and accepts it only if it appears in the tool results, the query parameters or the
  question (with formatting and rounding variants). If any number fails, the narrative is
  replaced by a deterministic template built from the results, and the event is logged.
- **Rationale**: answers Priya's untraceable figure directly (FR-013, FR-037) and keeps the
  ranking identical even if the wording varies.
- **Alternatives**: trusting the system prompt alone (not testable); no narrative at all (loses
  the "just ask" experience Dana wants).

## R14. Guardrails, sign-in, limits and audit

- **Decision**:
  - **Sign-in**: demo bearer tokens mapped to user IDs, set by environment variable; the UI asks
    for the token once.
  - **Limits**: question length and questions per user per day from config, enforced in the API
    before any LLM call.
  - **Scope and refusals**: system prompt rules for off-topic, investment and forecast questions;
    an in-scope question that produces no tool call is re-asked once, then answered with "I can
    only answer from the hub data".
  - **Injection**: tools are read-only by construction; source narratives are not stored; user
    text never changes tools, config or figures.
  - **Audit**: one JSON line per question: user ID, question, narrative, tool calls with inputs,
    snapshot ID, config version, guard results, timing.
- **Rationale**: answers Sam's questions with mechanisms that can be tested offline.
- **Alternatives**: SSO (Northline's portal login is unknown; later); a separate moderation model
  (extra cost and latency; the read-only design already limits harm).

## R15. Conversation state and follow-ups

- **Decision**: conversations are kept in memory by ID (message history, last query, pinned
  snapshot). Each answer includes the parameters used and, for a follow-up, the parameters that
  changed. Restarting the server clears conversations, which is acceptable for the demo.
- **Rationale**: simplest way to meet FR-004 and FR-036.
- **Alternatives**: persisting conversations in SQLite (not needed for a demo; easy to add).

## R16. Evaluation

- **Decision**:
  - **Offline (always, in CI-style `uv run pytest`)**: unit tests of the engine on a synthetic
    fixture snapshot with known answers; API contract tests; determinism (20 repeated calls,
    two users, identical output); provenance (every figure has a source; number guard catches a
    planted figure); guardrails (off-topic, investment, forecast, injection) using a scripted fake
    LLM; follow-up equivalence (SC-009); config-only change (add a 12th hub in the fixture
    config); the three FR-037 regression tests.
  - **Live (optional, needs credentials)**: `northline eval --live` runs fixed questions,
    including Dana's five examples and paraphrases of the winter question, against Claude and
    checks the tool parameters chosen, refusals and the number guard.
- **Rationale**: the offline suite proves the deterministic core and guards on every change
  without cost or network; the live eval checks the model's tool choices.
- **Alternatives**: LLM-as-judge grading (non-deterministic; not needed when answers are checked
  against tool outputs).

## R17. Seasons and windows

- **Decision**: winter season = November 1 to March 31, labelled by both years (for example
  "2025-26"); history = the 30 most recent complete winters (1996-97 to 2025-26) and the
  calendar years 1996-2025 for other hazards; the in-progress winter 2026-27 is excluded from
  rankings. All of this is in config.
- **Rationale**: matches the spec's clarified assumptions.

## R18. Deployment

- **Decision**: local run for the interview (`uv run northline serve`). A container deployment to
  a free tier is optional and only attempted if time allows; the snapshot is in the repo, so a
  deployment needs no NOAA access.
- **Rationale**: the brief prefers a URL but does not require one; local run is the safe path.

## Open items carried forward

- Confirm station IDs, Storm Events zone names and the HURDAT2 file name during the refresh task.
- WMO-No. 1203 still unread; the completeness rule remains our stated assumption.
- Northline's answers (cutoff 16:30) may change `settings.toml` or `hubs.toml` only.
