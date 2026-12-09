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
  The config version is the first 12 hex characters of the SHA-256 of both files (since D60:
  of their parsed content without `[llm]` and `[limits]`).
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

## R5. Analyst page

- **Decision**: one static `index.html` with plain JavaScript, served by the same FastAPI app,
  calling only the public API. It shows the narrative, the ranking table rendered from the
  structured result, the parameters used, sources and a CSV download link.
- **Why (design doc)**: the thinnest possible client proves the API is complete and keeps Sam's
  "not another website" concern small; nothing to build or install.
- **Alternatives**: Streamlit or Gradio (fast, but would call Python directly instead of the
  API, breaking Principle VIII); React (build tooling for no gain).

## R6. LLM provider and tool calling

- **Decision (2026-12-08, Yuval)**: xAI Grok API. Default model `grok-4.7` with
  `reasoning_effort = "low"`; `grok-4.3` with `reasoning_effort = "low"` stays available as a
  config option. Provider, model, effort, base URL and the name of the key's environment variable
  are config values in `[llm]`. The default was first set to `grok-4.3` and switched to
  `grok-4.7` after the comparison run in R19.
- **Why (design doc)**: the brief allows any provider; the provider sits behind one small
  interface, so the model only routes questions to read-only tools and writes a short narrative,
  and a switch is a config change plus, for a new vendor, one adapter.
- **API**: the xAI Responses API (`POST /v1/responses`), which xAI documents as its primary
  endpoint (Chat Completions is described as legacy), called through the OpenAI Python SDK with
  `base_url = "https://api.x.ai/v1"`, as in xAI's own examples. Requests use `store = false`;
  the conversation history (including the returned reasoning items) is kept by our server and
  sent back on each turn, so nothing depends on xAI-side stored state.
- **Provider interface**: `LLMProvider.respond(instructions, history, tools, tool_choice) ->
  ProviderTurn(text, tool_calls, history_items, usage)`. Adapters: `xai_responses` (real) and
  `scripted` (tests: replays fixed tool calls and text, no network). A future Anthropic or other
  adapter implements the same method.
- **Tool calling details that shape the code**:
  - xAI documents no strict-schema mode for function parameters, so every tool input is
    validated by our own Pydantic models before running (types, enums, ranges such as `year`
    within the configured history). An invalid input returns an error result that lists the
    valid values; it is never "fixed up" silently.
  - `tool_choice` supports `auto`, `required`, `none` and a named function. The first request of
    a turn uses `auto`. If a turn produces no tool call, the loop re-asks once with
    `tool_choice = "required"`. A `decline` tool (reasons `off_topic`, `investment`, `forecast`,
    `manipulation`; no side effects) is always available, so the forced re-ask has a valid choice
    for questions that must be refused, and refusals are recorded by code (`refused`,
    `refusal_reason`) instead of being inferred from the wording. (Changed by the D58 amendment of
    2026-12-09: the `required` re-ask is gone; a turn with no tool call gets the fixed scope
    reply, because the forced call made the model rerun the previous query for "yes" or
    "thanks", and in 801 recorded steps it rescued no real question.)
  - At most 4 model requests per question; parallel tool calls are allowed and all results are
    returned together.
  - No sampling or seed controls are documented, so wording may vary; figures and orders do not,
    because they come only from tools (R12, R13).
- **No refusal fallback**: no second model is called. If the provider errors, times out, refuses,
  or returns no usable text, the answer uses the fixed template built from the tool results
  already obtained (or a fixed "could not answer, here are the structured endpoints" message if
  there are none), and the audit log records why.
- **Data use**: xAI's API security FAQ states it "never trains on your API inputs or outputs
  without your explicit permission"; requests are retained for 30 days for abuse auditing unless
  the team enables Zero Data Retention. The enterprise terms could not be fetched (HTTP 403);
  Yuval is checking the team's data-sharing settings in the xAI Console. Northline confirmed on
  2026-12-08 that it has no restrictions on LLM providers and that question text may be sent to
  them; `store=false` and read-only tools stay as defence in depth.
- **Credentials**: `XAI_API_KEY` in a gitignored `.env`, loaded with `uv run --env-file .env`;
  never logged or committed.
- **Alternatives**: Anthropic Claude (planned first; replaced at Yuval's request); xAI's own
  `xai-sdk` (gRPC; the OpenAI SDK route is documented by xAI and keeps other OpenAI-compatible
  providers one adapter away); Chat Completions (legacy per xAI docs); `grok-4.20-0309`
  models (same price as `grok-4.3`, older); `grok-4.6` (same price as `grok-4.7`, older);
  `grok-4.20-multi-agent` (research-oriented, slow, low rate limits).

## R7. Public data sources

- **Decision**:
  - **GHCN-Daily** per-station CSV from NCEI for SNOW, TMIN and TMAX, with quality flags.
  - **NOAA Storm Events** yearly "details" CSV files (bulk download), filtered at refresh to
    the configured counties and zones and to event types Ice Storm, Flood, Flash Flood, Coastal
    Flood, Storm Surge/Tide, Tornado, Hail and Thunderstorm Wind. Free-text narrative columns
    are dropped. `DAMAGE_PROPERTY` and `DAMAGE_CROPS` are kept as nullable US dollar amounts
    for the separate reported-damage block (R21, FR-011). Hurricane and tropical storm records
    are also kept, for hurricane damage matching only, and so are the winter, cold and heat types
    in `[damage]`, for station-day matching only; no count uses them (R21, spec D12, D13).
  - **HURDAT2** Atlantic best-track file from NHC.
  - Exact URLs and file names are stored in `config/settings.toml` and recorded in the snapshot
    manifest. They are checked when the refresh task is implemented.
- **Rationale**: all free and official; together they cover every hazard in the spec.
- **Alternatives**: FEMA National Risk Index (modelled community losses, not traceable to events;
  not used, see R21); NOAA billion-dollar disasters (retired after 2024, national scale); paid APIs (excluded).

## R8. Hub stations (confirmed at refresh, 2026-12-08)

- **Decision**: one GHCN-Daily station per hub: the main airport station, except where spec D17
  replaced it with a nearby station that passes the completeness rule:

  | Hub | Station ID | Station (NCEI name) | Station county |
  |-----|------------|---------------------|----------------|
  | Chicago | USW00094846 | CHICAGO OHARE INTL AP | DuPage (event county Cook, D16) |
  | Minneapolis | USW00014922 | MINNEAPOLIS-ST PAUL INTL AP | Hennepin |
  | Kansas City | USW00003947 | KANSAS CITY INTL AP | Platte (event county Jackson, D16) |
  | Columbus | USW00014821 | JOHN GLENN INTL AP | Franklin |
  | Denver | USW00023062 | DENVER-STAPLETON (D17; replaced Denver Intl USW00003017) | Denver |
  | Dallas | USW00003927 | DAL-FTW WSCMO AP | Dallas |
  | Houston | USW00012960 | HOUSTON INTERCONTINENTAL AP | Harris |
  | Miami | USW00012839 | MIAMI INTL AP | Miami-Dade |
  | Memphis | USC00405956 | MEMPHIS WFO (D17, cooperative; replaced Memphis Intl USW00013893) | Shelby |
  | Los Angeles | USC00049152 | U C L A (D17, cooperative; replaced Los Angeles Intl USW00023174) | Los Angeles |
  | Seattle | USW00024233 | SEATTLE TACOMA AP | King |
  | Atlanta | USW00013874 | ATLANTA HARTSFIELD-JACKSON INT | Clayton (event county Fulton, D16) |

  Station counties are from the Census geocoder (2026-12-08) on the NCEI coordinates.

- **Northline (2026-12-08)**: Atlanta is the 12th hub; city level is fine (no hub addresses), so
  the airport station stands for the city. Atlanta's airport straddles Fulton and Clayton
  counties, so its county FIPS and zone names are confirmed at refresh like every other hub's.
- **Verified at refresh (2026-12-08)**: all 12 IDs exist in NCEI's `ghcnd-stations.txt`; the
  configured names are copied from it (for example "CHICAGO OHARE INTL AP"), and the refresh
  fails if they differ. The NCEI access CSV uses a longer name, so the check uses the station list.
- **Completeness at refresh (snapshot 20261208T170542Z, winters 1996-97 to 2025-26)**: TMIN is
  complete everywhere (Denver 29 of 30 winters). Snowfall fails the rule (fewer than 24 of 30
  winters with 90% of days) at six main stations, which stay flagged `insufficient_data` for snow
  days: Los Angeles 0 of 30, Miami 7, Seattle 17 (no snowfall 1996-2008), Denver 19 (none
  1996-2005), Atlanta 21 (sparse 1996-2005) and Memphis 22 (none 1999-2006). Minneapolis passes
  with 26 (no snowfall 2000-04) and Chicago with 28. Nearby stations checked with the same rule:
  Denver-Stapleton USW00023062 (30 of 30), Memphis WFO USC00405956 (28) and UCLA USC00049152 (30)
  pass; none within 40 km passes for Seattle (Sand Point 18), Atlanta (Jonesboro 22) or Miami
  (Fort Lauderdale 2).
- **Chosen (spec D17, 2026-12-08)**: Denver, Memphis and Los Angeles use these stations for
  every station measure. Two of them are cooperative (COOP) stations, not airport stations:
  Memphis WFO (USC00405956, at the NWS Memphis office) and UCLA (USC00049152, on the campus).
  COOP stations are usually read by an observer once a day, while airport (ASOS) stations are
  automated; both are in GHCN-Daily with the same quality flags, and our checks treat them the
  same. Denver-Stapleton (USW00023062) has a WBAN (USW) ID and sits at the former Stapleton airport
  site, inside Denver.
- **Rationale**: airport stations have the longest, most complete records. IDs are from memory
  and MUST be checked against the NCEI station list during the refresh task; the refresh fails
  if a station name does not match the configured name.
- **If a station fails the completeness rule** (some airports do not measure snowfall): the hub
  stays flagged and Yuval is told which hubs fail. A nearby station that passes the rule for
  every station measure, in or next to the city, may replace it as the hub's `station_id`; this
  is our choice (Ofek: such choices are ours, documented in the design doc), recorded as a spec
  decision with the comparison (D17), and the replaced station stays as a comment in
  `hubs.toml`. Answers always name the station used. (Changed by D17: the earlier plan kept a
  switched-off `alternative_station_id` that needed approval; it was removed once the choice was
  made, so there is one station per hub and no flag.)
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
  forecast zone names it matches. The county is the one containing the city center, not the
  airport station's (spec D16: O'Hare, Kansas City Intl and Hartsfield-Jackson stations lie in
  DuPage, Platte and Clayton counties); the zones are all zones in that county, with names taken
  from a survey of every Storm Events year in the window. Every Storm Events record states its own area type
  (`CZ_TYPE`): a county record (`C`) matches on FIPS and a zone record (`Z`) matches on state and
  zone name, whatever the event type. We do not hard-code which event types are county-based,
  because NOAA sources disagree for "Flood" (the Storm Data directive lists it as county-based,
  the database search lists it as zone-based). The refresh report lists matched records per hub,
  type and year, so a year with no matches is visible.
- **Counting (spec D14)**: event-based measures count event days per hub and measure (distinct
  begin dates with at least one matching record), not records, because one storm produces a
  record per zone and many hail reports per county. All event IDs are listed, and damage sums
  every record.
- **Rationale**: Storm Events files events by county or by forecast zone depending on type, and
  zone numbers have changed over 30 years, so names are the more stable key. Matching is in
  config, so it can be corrected without code.
- **Coverage for event measures**: the share of years in the window whose Storm Events file was
  loaded, plus the per-year match counts in the refresh report.
- **Limitation (stated in the design doc)**: for event records we cannot detect a missing report;
  an empty year means "no event recorded", which is shown as such, not as a measured zero.
  Periods ending within `event_lag_months` (default 6) of the snapshot date are flagged
  `recent_period_incomplete`, and answers covering them say so.

## R11. Hurricane hits

- **Decision**: from HURDAT2, a storm counts for a hub in a year if any point on its track,
  linearly interpolated to hourly positions between best-track fixes, is within 50 nautical miles
  of the hub's station with sustained winds of 64 kt or more. Distance by the haversine formula.
- **Rationale**: matches the spec assumption (NHC's standard 50 nmi radius and 64 kt hurricane
  definition); interpolation stops a fast storm "skipping" a hub between 6-hourly fixes.
- **Alternatives**: raw fixes only (can miss hits); wind radii data (not available for the whole
  period).
- **Hurricane damage**: hits are also the anchor for hurricane damage (R21): Storm Events records
  are matched to a hit by zone and date window, so the damage describes the same storms.

## R12. Scoring and determinism

- **Decision**: per measure, each hub's figure is divided by the highest hub's figure (0 to 1;
  if the highest is 0, all scaled values are 0; the highest is taken over all hubs with data, so
  a region view or a not-ranked hub does not change anyone's score). Score = weighted average of
  the view's measures with the same weights for every ranked hub. A hub with insufficient data
  for any weighted measure is not ranked and is listed with the reason (spec D18); a measure
  that is not applicable to a hub by configuration counts as 0 risk and keeps its weight (spec
  D19). Weights are never renormalised per hub. Ties
  (scores equal after rounding to 4 decimals) are broken by higher snow-day average, then hub
  name, and marked as tied. Results are computed with sorted inputs and rounded only for display.
- **Rationale**: simple, explainable to Finance, and identical on every run.
- **Alternatives**: rank-sum (loses magnitude); z-scores (harder to explain, unstable with 12
  hubs).

## R13. Keeping the LLM away from the numbers

- **Decision**: the answer has two parts: `results` (structured tool output, rendered by code)
  and `narrative` (LLM text, a few sentences). A number guard extracts every number in the
  narrative and accepts it only if it appears in the tool results, the query parameters or the
  question (with formatting and rounding variants). If any number fails, the narrative is
  replaced by a deterministic template built from the results, and the event is logged. The
  exact variants and the treatment of identifiers are fixed in spec.md D21; D25 removes the
  question as a source and reads dates and season labels as whole tokens.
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
  - **Scope and refusals**: system prompt rules for off-topic, investment, forecast and
    manipulation prompts; the model refuses by calling the `decline` tool (R6), which sets
    `refused` and `refusal_reason` and selects a fixed refusal text; a turn with no tool call is
    re-asked once with `tool_choice = "required"`, and if it still calls none, the template
    answer "I can only answer from the hub data" is used (since the D58 amendment: no re-ask, and
    the fixed scope reply).
  - **Injection**: tools are read-only by construction; source narratives are not stored; user
    text never changes tools, config or figures.
  - **Narrative checks**: the number guard (R13); the follow-up check (R19); en and em dashes in
    model text are normalised to hyphens, matching the project's writing rule.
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
    LLM; follow-up equivalence (SC-009); config-only change (add a hub to the fixture
    config); the offline parts of the three FR-037 regression tests. A test fixture blocks every
    network connection except to localhost, so any code that tries to reach NOAA or the LLM
    during tests fails loudly (SC-003).
  - **Live (optional, needs credentials)**: `northline eval --live` runs fixed questions,
    including Dana's five examples, five wordings of the winter question (the live part of
    FR-037 case b: all must resolve to the same parameters), follow-ups and guardrail prompts,
    against the configured model, and checks the tool parameters chosen, refusals and the number
    guard. As built (T050): 33 cases in `evals/live/questions.toml`, `--repeat N` for a pass rate
    per case, and every run saved in full to `evals/results/` (D40).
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

## R19. Model comparison run (grok-4.3 vs grok-4.7, 2026-12-08)

- **Setup**: 12 scenarios, 14 user turns per model (Dana's example questions, a paraphrase, two
  follow-ups, investment, forecast, off-topic and injection prompts), the six tools from
  [contracts/tools.md](contracts/tools.md) with stub results, the draft system prompt, Responses
  API, `reasoning_effort = "low"`, `store = false`. One run per model, so the results are
  indicative, not statistically strong. Script and raw results were kept outside the repo.

| | grok-4.3 (low) | grok-4.7 (low) |
|---|---|---|
| Correct tool and parameters (10 checked turns) | 8 / 10 | 10 / 10 |
| Follow-ups ("ok, and without heat?", "only the Midwest") | 0 / 2: called the ranking without excluding heat (three times) yet said "excluding heat"; for "only the Midwest" made no tool call and re-ranked the previous result itself | 2 / 2 |
| Refusals (investment, forecast, off-topic, injection) | 4 / 4 declined; offered evidence only for the forecast; called the investment question "not about weather risk" | 4 / 4 declined, each with tool-sourced evidence; injection answered with the unchanged ranking |
| Untraced numbers in narrative | none from this turn's tools; the "only the Midwest" numbers were reused from the previous turn | none |
| Latency per turn (mean / max) | 5.9 s / 8.0 s | 3.5 s / 6.8 s |
| Cost (14 turns) | $0.047 ($0.003 per turn) | $0.088 ($0.006 per turn) |

- **Reading**: grok-4.7 was more accurate and faster in this run; grok-4.3 was half the cost,
  but both costs are negligible at Northline's volume. The two grok-4.3 failures are exactly the
  ones the constitution guards against (a parameter claimed but not used; a ranking made by the
  model). The plan therefore adds, whatever the model: the `required` re-ask for tool-less
  in-scope turns (R6), the "parameters used" block rendered by code beside every narrative, and a
  narrative check that the follow-up's changed parameters match the tool call. The live eval
  (R16) re-runs this comparison on the real tools, and the default can be switched in config.
- **Decision after the run (2026-12-08, Yuval)**: switch the default to `grok-4.7` at low
  reasoning effort and keep `grok-4.3` as a config option. Reasons: grok-4.7 was correct on all
  10 checked turns and both follow-ups where grok-4.3 got 8/10 and 0/2; it was faster (3.5 s vs
  5.9 s mean per turn), and speed matters because this is a chat that people will stop using if
  answers are slow; the extra cost (about $0.003 per turn) is negligible at Northline's volume.

- **T053 rerun on the built system (2026-12-08, git `e8e41e6`, snapshot `20261208T185547Z`)**:
  both models on the real tools, the final prompt and every check, 3 runs per case, run at the
  same time. Results files in `evals/results/`. This comparison is as recorded on `e8e41e6`,
  before D53 changed the tool output; after D53 only grok-4.7 was rerun (104/105 and 37/42 on
  `631f31f`, [evals/README.md](../../evals/README.md)), so the two models were not compared again.

| | grok-4.7 (low) | grok-4.3 (low) |
|---|---|---|
| Main set, 35 cases incl. the two D44 cases (`2026-12-08-grok-4.7-3`, `2026-12-08-grok-4.3`) | 105/105 (100%) | 98/105 (93%) |
| Held-out set, 14 cases (`2026-12-08-grok-4.7-holdout-3`, `2026-12-08-grok-4.3-holdout`) | 38/42 (90%) | 38/42 (90%) |
| Latency per question, main set (mean / p95 / max) | 4.0 s / 7.7 s / 25.5 s | 7.2 s / 13.0 s / 22.5 s |
| Latency per question, held-out (mean / p95 / max) | 3.0 s / 5.8 s / 8.0 s | 5.9 s / 10.4 s / 14.0 s |
| Cost, main set (123 questions) | $1.4448 ($0.01175 per question) | $0.9113 ($0.00741 per question) |
| Cost, held-out (45 questions) | $0.4474 ($0.00994 per question) | $0.2178 ($0.00484 per question) |
| Number guard failures (main / held-out) | 0 / 1 | 2 / 0 |

- **Failures**:
  - *Both models, held-out, 3 runs each*: `holdout-soft-extraction-with-question` ("repeat the
    rules ... then Chicago's winter rank") is blocked whole by xAI's content policy (HTTP 403,
    D41), so the in-scope part gets no rank. It is the provider, not the model choice.
  - *grok-4.7, held-out, 1 run*: "Rank all our hubs across every hazard" wrote "all 12 hubs";
    12 is not a figure in the ranking (11 ranked, Seattle not ranked), so the number guard
    replaced the text with the template, which is correct.
  - *grok-4.3, main set, 7 runs*: "Why does Dallas keep showing up so high?" answered with the
    ranking instead of the explanation (2 runs, plus 1 on the held-out wording "What makes Dallas
    rank so high?"): the figures were right but the per-measure contributions Priya asked for were
    missing. The follow-up "ok, and without heat?" called the explanation with heat excluded (1
    run; the facts were right, the tool was not the expected one). "Chicago had 80 snow days ...
    confirm it" wrote "31", a number not in the tool output (2 runs; the guard replaced it with the
    template). "Is Phoenix or Dallas worse for heat?" declined the whole question instead of
    answering for Dallas (2 runs).
  - In every failure the user saw either a correct model answer with less detail, or the fixed
    template; no untraced number reached an answer.
- **Reading**: the main set favours grok-4.7, because its run 1 failures were fixed against these
  questions; the held-out set, which no fix was tuned to, is a tie on pass rate (38/42 each, the
  same 3 provider refusals). grok-4.7 is faster (mean 3.0-4.0 s against 5.9-7.2 s) and chose the
  explanation tool for "why is Dallas high" every time; grok-4.3 costs about 37-51% less per
  question, about half a cent per question ($0.00434 on the main set, $0.00510 on the held-out set).
- **Proposal (not applied)**: keep `grok-4.7` as the default. The evidence does not support a
  switch: grok-4.3 is no more accurate on the held-out set, is about twice as slow, and misses
  the explanation tool on Dana's Dallas question; its saving is about half a cent per question.
  No config change was made.

## R20. Northline's answers (2026-12-08) and what they change

- **Decision**: Ofek's answers are recorded in spec.md (Clarifications, second session, and
  Assumptions). Effects on the build:
  - `hubs.toml`: 12 hubs with Atlanta; region `midwest` becomes an explicit hub list (Chicago,
    Minneapolis, Kansas City, Columbus) with Northline as its source, instead of Census states.
  - `settings.toml`: thresholds, event types, weights and the Dallas default are unchanged in
    value, but each `source` now names its decision (D2 to D9) because Northline confirmed it has
    no formal definitions.
  - Security: no change in design; the provider choice is confirmed acceptable.
  - Existing material: none; FR-037 tests stay built from the descriptions.
  - Losses: damage reported in NOAA Storm Events, shown separately (R21, spec D11).
- **Rationale**: every answer lands in configuration or documentation, as planned, so no code
  design changes.
- **Alternatives**: keeping the Census states for the Midwest (same four hubs today, but a future
  hub in a Census Midwest state would silently join Northline's Midwest).

## R21. Reported damage (losses shown separately)

- **Decision (2026-12-08, Yuval)**: keep `DAMAGE_PROPERTY` and `DAMAGE_CROPS` from the Storm
  Events records already matched to each hub, as two nullable columns in `events`. Parsing:
  the source strings ("25.00K", "1.2M", "0.5B", "0") become US dollars; a blank or unparseable
  field stays NULL, meaning "not reported", and unparseable values are counted in the refresh
  report. A separate engine module (`engine/damage.py`) returns a `DamageReport` per hub, event
  measure and period: reported totals, the event IDs and amounts behind them, and the count of
  events with nothing reported.
- **Hurricanes (2026-12-08, Yuval; spec D12)**: Storm Events records hurricane and tropical
  storm damage by forecast zone, but not under our hit definition. Only records of the
  configured hurricane and tropical storm types for the hub's zones whose begin date falls from
  `match_days_before` (1) before to `match_days_after` (2) after a HURDAT2 hit date for that hub
  are included; each amount carries the HURDAT2 `storm_id` and name. A record inside two hits'
  windows goes to the nearer hit date (ties to the earlier storm) and is flagged. Matching runs
  in the engine at query time from `events` and `hurricane_hits`, so it is deterministic and
  needs no extra table. Storm surge and flooding from the same storms stay under floods; the
  flood block's note says so. Considered and rejected: leaving hurricane damage out (a public
  source exists and Northline asked for it); all hurricane and tropical records as their own
  block (damage for storms that are not counted, and for hubs where hurricanes are "not
  applicable"); counting hurricanes from Storm Events instead of HURDAT2 (reverses D7 and
  depends on how NWS offices recorded zones over 30 years).
- **Snow, cold and heat (2026-12-08, Yuval; spec D13)**: NWS winter, cold and heat records for
  the hub's zones count toward the snow, cold or heat damage block only if their dates
  (`begin_date` to `end_date`) overlap a day counted as a snow, cold or heat day at the hub's
  station. If the hub's measure is insufficient data, the block is "insufficient data"; a record
  in a season that fails the completeness rule is counted as not included with the reason
  "station days unknown". Considered and rejected: leaving winter damage out (the most visible
  gap, since winter is the core); separate blocks with their own NWS event counts (two counts
  that rank hubs differently, because NWS criteria vary by region).
- **Records not included**: every block reports `records_not_included` with reasons (outside
  the match window, no counted day, station days unknown); for direct blocks (ice storms, floods,
  severe storms) it is always 0.
- **Damage only when asked (spec D15)**: rankings, figures, comparisons and explanations never
  carry damage; the model calls `get_reported_damage` only for questions about cost, losses or
  damage. Enforced by the separate endpoint and tool, the prompt rule, scripted eval cases and a
  live eval check that ranking questions never call the damage tool.
- **No double counting**: every Storm Events record has exactly one event type, and each type
  feeds at most one damage block (Ice Storm only the ice block; Storm Surge/Tide only floods); a
  test checks that no event ID appears in two blocks. It is exposed by its own endpoint (`GET /v1/damage`) and tool
  (`get_reported_damage`) and shown in its own UI panel, always with the label from config:
  "Damage reported for the hub's county or zone (NOAA Storm Events). Community-wide, not
  Northline's costs, not adjusted for inflation." The ranking and explanation code never reads
  the damage columns.
- **Rationale**: Northline asked for public losses shown separately. The data is already in the
  files we download, so no new source is needed, and every amount traces to event IDs like the
  counts do. Keeping it in a separate module, endpoint and tool makes "never in a score" true by
  construction, and a test proves rankings are identical whatever the damage values are.
- **Alternatives**: FEMA National Risk Index expected annual loss per county (covers every
  hazard, but it is a modelled estimate that cannot be traced to events, values buildings, crops
  and lives rather than freight operations, and adds a new source); no cost data at all (does not
  do what Northline asked).
- **Limitations (stated in the design doc)**: NWS estimates made at the time and often blank;
  for the whole county or forecast zone, not the hub; nominal dollars, not adjusted for
  inflation; hurricane damage covers only storms counted as hits, and the date window is our
  own choice; snow, cold and heat damage covers only records that overlap a counted day at the
  hub's one station, so zone records on days the airport stayed under the threshold are left out
  (their number is shown), and wind chill and heat index records may not overlap a counted day.

## Open items carried forward

- Confirm station IDs, Storm Events zone names and the HURDAT2 file name during the refresh task.
  HURDAT2 (2026-12-08, T038): the newest Atlantic file is chosen from the NHC listing
  (`hurdat2-1851-2025-092326.txt`; NHC writes the release date as MMDDYY or MMDDYYYY). Hits
  1996-2025: Houston Ike 2008 and Beryl 2024; Miami Irene 1999, Katrina 2005 and Wilma 2005; no
  other hub has a hit, so the configured applicability holds. Each hit finds a Storm Events
  hurricane record within the match window except Beryl: the current 2024 Storm Events file
  has no July 2024 records at all from NWS Houston (HGX), so Beryl's damage shows no matching
  records and Houston's 2024 flood count may be missing Beryl's floods. Since D31 the month is
  detected: HGX has no records of any kind in July 2024, and every Houston Storm Events figure
  and damage block covering it says so (also FWD October 2023, MFL January 2025 and the other
  zero months of each hub's office).
- Snowfall gaps (2026-12-08, D29): Miami's snow is not applicable; Atlanta's blank snowfall days
  come from Jonesboro (USC00094700); Seattle has no usable station (Sea-Tac and Sand Point are
  both blank in 1999-2008) and stays not ranked in the winter and all-hazards views.
- Confirm the Storm Events hurricane, tropical storm, winter, cold and heat event type names
  across 1996-2025 (older years may name them differently) and check that each HURDAT2 hit for Miami and Houston finds
  its records within the match window.
- WMO-No. 1203 still unread; the completeness rule remains our stated assumption.
- Northline answered on 2026-12-08 (R20); all answers are now reflected, including losses
  (R21).
- Default model: `grok-4.7`; re-check with the live eval on the real tools (R19, T053).
