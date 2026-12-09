# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Northline hub weather risk assistant: analysts ask plain-English questions about weather risk at
12 freight hubs and get deterministic, sourced answers from public NOAA data. The language model
(xAI Grok, through the OpenAI SDK) only turns questions into tool calls and puts results into
words; every number comes from the engine. The governing rules are in
`.specify/memory/constitution.md` (deterministic rankings, every number sourced, missing data is
never zero, not applicable is not zero, configuration over code).

Spec Kit artifacts live in `specs/001-hub-weather-risk/`: `spec.md` (requirements FR-xxx and
decisions D1, D2, ... with reasons), `plan.md`, `research.md` (R1-R21), `data-model.md`,
`contracts/api.md`, `contracts/tools.md` and `tasks.md` (T001-T086, marked `[X]` when done).

## Commands

```
uv sync                                         # install (Python pinned to 3.13 in .python-version)
uv run pytest                                   # all tests, offline (network is blocked in tests)
uv run pytest tests/unit/test_ranking.py::test_d18_without_snow_ranks_every_hub   # one test
uv run northline rank winter --region midwest   # ranking table from the committed snapshot
uv run northline rank all --exclude heat        # all-hazards view without heat
uv run northline rank hurricane                 # one hazard alone (D26)
uv run northline rank winter --json             # full RankingResult JSON
NORTHLINE_TOKENS="analyst1:demo-token" uv run northline serve   # API on 127.0.0.1:8000
uv run northline refresh                        # rebuild the snapshot from NOAA (needs internet)
uv run northline eval                           # offline eval: the pytest suite
uv run --env-file .env northline eval --live --repeat 3   # live eval on xAI; saves evals/results/ (D40)
# evals/live/holdout.toml is a held-out set (D42): never tune to it; run it with --questions
uv run pytest -m docker                         # Docker Compose smoke test (skipped by default; throwaway env file)
docker compose up --build                       # the service in a container; reads .env (D50, D51)
```

`refresh` caches downloads in `var/cache/` (gitignored); with a warm cache it takes about 12 s,
cold about 30 minutes. There is no linter configured.

## Architecture

- **Config** (`config/settings.toml`, `config/hubs.toml`, loaded by `src/northline/config.py`):
  hubs, stations, event areas, regions, measures with thresholds, weights per ranking group,
  windows, completeness rule, damage matching, LLM settings, source URLs and known reporting
  changes (`[[reporting_changes]]`, D65: a notice on every figure of that hub and measure, no
  count or score changed). Frozen Pydantic
  models with cross-checks; a bad config fails at load. `config.version` is a hash of both files'
  parsed content without `[llm]` and `[limits]` (`config.RUNTIME_TABLES`, D60), stamped on every
  result (currently `041a9672f263`): a data, score or shown-note change (hub, threshold, weight,
  window, damage, source, `reporting_changes`, D65) changes it; a model or server setting or a
  comment does not. `[llm].timeout_seconds` (30) and
  `[llm].question_budget_seconds` (60) are the D57 limits the loop uses; config rejects higher
  values (`MAX_REQUEST_SECONDS`, `MAX_QUESTION_SECONDS`), and env overrides are validated too.
- **Snapshot** (`src/northline/snapshot.py`, `data/snapshots/<id>/weather.sqlite` +
  `manifest.json`): the only data the engine reads, opened read-only. Built in a temp folder and
  published by atomic rename; the newest ID is current. The snapshot is committed to git (about
  33 MB), and its manifest must carry the current config version: after a data or score edit to
  `config/*.toml`, run `uv run northline refresh`, delete the old snapshot folder and commit the
  new one, or `tests/integration/test_real_snapshot.py` fails.
- **Refresh** (`src/northline/refresh/`): the only code that touches the network. `ghcn.py`
  parses GHCN-Daily station files (a failed quality flag or a missing day is a NULL row, never
  0); `storm_events.py` keeps Storm Events records for each hub's county (C records, by FIPS) or
  zones (Z records, by state and zone name), parses damage strings and drops narratives;
  it also counts every record of each hub's NWS office (`wfo`) per month into `office_months`
  (D31); `hurdat2.py` parses the NHC Atlantic best track and finds hurricane hits (hourly interpolation,
  haversine, radius and wind from the `hurricanes` measure in config) for every hub;
  `build.py` writes the tables, coverage and manifest.
- **Engine** (`src/northline/engine/`): `seasons.py` (windows from config), `measures.py`
  (`Figure` per hub, measure and window: station threshold counts or event days, coverage,
  status `ok | insufficient_data | not_applicable | no_events_recorded`, source and `location`),
  `ranking.py` (`rank()` returning `RankingResult` with `rows` and `not_ranked`; groups are
  `winter`, `all` and one per hazard, D26), `explain.py` (`Explanation`, D23), `compare.py`
  (`Comparison`: figures side by side, not a ranking, D26). `changes.py` (`ChangeReport`, D39) compares
  two snapshots' history figures and winter and all-hazards positions. Hurricane figures count HURDAT2 hits
  from `hurricane_hits` and name their storms (D27). `damage.py` (`DamageResult`, D11-D13, D28)
  is the only engine module that reads the damage columns;
  station measures read `hub_series()`, which fills a hub's blank days from its `backup_station`
  (Atlanta's snowfall, D29); Storm Events figures and damage list the months with no records
  from the hub's office (`office_gaps`, D31, with the usual count per month as context, D35),
  without changing any count; the ranking CSV repeats these notes in extra columns (D33); a test checks this, and that every
  ranking, explanation and comparison is identical whatever the damage values are (D15).
- **Environment** (`src/northline/env.py`, D48, D49): the only module that reads `os.environ`
  (a test checks this). `VARIABLES` lists the 13 variables; `.env.example`, the README table and
  `tests/unit/test_packaging.py` must match it. Precedence: flag, then variable, then TOML or code
  default. `apply_overrides()` applies the `[llm]`/`[limits]` overrides without changing
  `config.version`; never edit `config/*.toml` for a per-environment value. Errors name the
  variable, never its value. `serve` stops without `NORTHLINE_TOKENS` but only warns without the
  xAI key. `tests/conftest.py` clears every variable for each test.
- **API** (`src/northline/api/app.py`, `create_app(config_dir, snapshots_root, env=...)`):
  FastAPI with bearer tokens from `NORTHLINE_TOKENS` ("user:token,user:token"; visible ASCII
  only, D52), compared as bytes so any header gets the JSON 401, never a 500. Responses
  contain no timestamps, so the same request returns byte-identical JSON.
- **Docker** (`Dockerfile`, `compose.yaml`, `.dockerignore`, D50, D51): one non-root uvicorn
  process (state is in memory); snapshots and config mounted read-only, audit log on the named
  volume `audit`, port on 127.0.0.1. Secrets only through `env_file`; never name one in
  `compose.yaml`, and never run `docker compose config` against the real `.env` (it prints the
  values); the smoke test sets `NORTHLINE_ENV_FILE` to a throwaway file.
- **CLI** (`src/northline/cli.py`): `refresh`, `rank`, `serve`, `eval` (offline: pytest; `--live`:
  `src/northline/live_eval.py` runs `evals/live/questions.toml` against the model and saves the
  full results to `evals/results/`, D40).
- **Assistant** (`src/northline/assistant/`), behind `POST /v1/ask`:
  - `providers/`: the `LLMProvider` protocol (`base.py`), the xAI Responses adapter
    (`xai_responses.py`: `store=false`, the history is resent each turn, earlier answers only as
    figure-free stubs from `loop._history_stub`, D62; the key comes only
    from the env var named in config) and `ScriptedProvider` (`scripted.py`), which every test
    uses instead of a real model.
  - `tools.py`: tool schemas built from config (enums only for values the model chooses:
    measures, windows, decline reasons; hubs, regions and hazards the user names have none, D61),
    Pydantic input checks, `dispatch()` and `ranking_view()`, the compact result the model sees.
    A bad input returns an error with the valid values, never a guess: a named value maps to the
    data (same value written differently, or a Storm Events type in its hazard's `event_types`,
    with a notice) or is rejected. A year or season not complete in the data is answered from
    the history window with one note (D63).
  - `loop.py`: `ask()` runs one question. Content-free text (`guard.is_vague`: no letter or
    digit in any script) gets the scope reply (`loop.scope_reply`: `template.SCOPE_REPLY_FIRST`
    or `_FOLLOWUP` plus the configured hubs, regions and ranking groups, D62) without a model
    request (`vague_question`); any other question the model calls no tool for gets the same
    reply (`no_tool`) and is never re-asked; both leave the conversation as it was (D58,
    amended). Every answer carries a required `narrative_reason` (why this
    text) and `narrative_basis` (what it was built from), set by the path, never by matching
    text; `Answer` accepts only `ALLOWED_PAIRS`, and the page's badge is one sentence for each
    (D59). It also carries `follow_ups` (the page's Ask next, from
    `followups.py`: offered only if it changes the answer; a vague question reuses the previous
    answer's, or `EXAMPLE_QUESTIONS`, which must equal `EXAMPLES` in `app.js`) (D59).
    Every request uses tool choice "auto", at most `max_requests_per_question` requests. The model's text is the answer only
    if a tool ran and the number guard passed; otherwise `template.py` renders the results by
    fixed rules (also on provider errors and declines). The answer's main query is its first
    result-producing call (D30), and follow-ups diff against it (`changed`, `rank_changes`) and
    must not claim a change it lacks (follow-up check, D32; only `rank_hubs` and
    `explain_ranking` answers are checked, an omitted exclusion or region meaning none, and "a
    day without snow" is not a claim, D56).
    A `decline` ends the answer; investment and forecast refusals get recorded figures attached
    by the server as evidence, and a refused answer's text is always the fixed refusal plus the
    template, never the model's (D36). Model text with verdict or forecast wording is replaced
    (scope check, D37), text quoting the system rules (leak check, D43), and any text when every
    tool call was rejected (D38). A place that is not a hub gets a fixed sentence and the hub
    list (D44). A timeout, a lost connection, HTTP 429 or a 5xx is retried once per question,
    recorded in `provider_retries` (D45, D57); the OpenAI client itself never retries
    (`max_retries=0`). Each question has a 60 s model budget (D57, `[llm].question_budget_seconds`): a
    request gets at most 30 s (`[llm].timeout_seconds`), the retry runs only with 15 s left, and a spent budget ends in the
    template. A refusal by xAI's own content policy (HTTP 403 permission-denied) is a refusal,
    not an outage (D41).
    Conversations live in memory, are pinned to one snapshot (the API switches new conversations to a newly published one and
    tells pinned ones) and belong to the user who started them.
  - `guard.py`: question length, the per-user daily limit, dash normalisation and the number
    guard (D21 and D25: a narrative number must equal, after rounding half up to its written
    decimals or as a percent of a share, a number in the tool output or the query, never one
    only in the question; dates and season labels are whole tokens, so their day and month
    parts are not figures; "$" amounts must match a `*_usd` amount of a damage result in the
    same answer, D28; tokens mixing letters and digits are identifiers and are ignored).
  - `prompt.py` (system instructions from config) and `template.py` (fixed answers and refusals).
- **Audit** (`src/northline/audit.py`): one JSON line per question in `var/audit/YYYY-MM-DD.jsonl`
  (`NORTHLINE_AUDIT_DIR` overrides the folder); no tokens or keys.
- **UI and CSV**: `src/northline/web/` (`index.html` and `app.js`, pure render functions tested in
  Node by `tests/contract/test_ui.py`; it calls `/v1/meta` to check the token, `/v1/ask` and the CSV endpoint; sign-in and
  every request goes through `createSession` in `app.js`, D52: a sign-in bar instead of a prompt;
  a token is checked with `GET /v1/meta` at sign-in and on load, and "Signed in." only after a
  200; visible-ASCII tokens only; a 401 clears the token; each message appears once, sign-in
  problems in the bar (`messagePlace`); only a failed connection says the server could not be
  reached; the ranking table names each hub's NWS office and its months without records as N of
  M, D53; a notice the narrative already says is not printed again, D54; `index.html` only wires
  the page) and
  `src/northline/api/csv_export.py` (`GET /v1/rankings/{group}.csv`, one row per hub and measure).
- **Meta** (`src/northline/engine/meta.py`): `build_meta()` serves both `/v1/meta` and the
  `list_hubs_and_regions` tool, so the two cannot drift apart.

Ranking rules that span several files (spec D14, D16-D20):
- Scaling divides each figure by the highest figure among all hubs with data, so a region view
  or a not-ranked hub never changes another hub's score.
- A hub is ranked only if every weighted measure in the view has sufficient data; others go to
  `not_ranked` with the reason and passing seasons. Weights are never renormalised per hub.
- A hazard in a hub's `hazards_not_applicable` counts as 0 risk with its weight kept, and is
  shown as `"not_applicable"`, never 0.
- Event measures count event days (distinct begin dates), not records.
- Every figure, row and not-ranked hub carries a `location`: the station and its county, and the
  event county (the city center's county, which differs from the station's for Chicago, Kansas
  City and Atlanta).

## Tests

- `tests/fixtures/build_fixture.py` builds a synthetic 8-hub snapshot with hand-derived values in
  `EXPECTED`; `tests/fixtures/config/` is its config. Assert against `EXPECTED`, not against
  engine output.
- `tests/conftest.py` blocks every non-local network connection (autouse) and provides the
  `config`, `snapshot`, `snapshots_root` and `api_client` fixtures.
- `tests/integration/` runs on the committed real snapshot; `tests/regression/` covers the
  pilot's failures; `tests/contract/` covers the API and the UI; `tests/eval/` runs whole
  questions through `/v1/ask` with scripted model turns (`make_ask_client` fixture).
- A live check against xAI (not part of the tests) needs the key from `.env`:
  `NORTHLINE_TOKENS="analyst1:demo-token" uv run --env-file .env northline serve`.
- `tests/docker/` (marker `docker`, deselected by `addopts`) builds and starts the Compose stack.

## Working rules for this repo

- Use regular hyphens only, never en or em dashes, in code, comments, docs and commit messages.
- `.env` holds `XAI_API_KEY`; do not read or print it.
- Work on branch `001-hub-weather-risk`; each improvement after the mandatory work goes on its own
  branch from it (for example `002-config-docker`) and is merged back after review. One commit
  per task or logical step, with the task ID
  (or decision number) in the message; push every few commits. The final PR to main is merged
  with a merge commit, not squashed, and only after approval.
- Any new decision made during implementation goes into `spec.md` Assumptions as the next D
  number with its reason, gets a one-line entry in `docs/decisions.md` (`tests/unit/test_docs.py`
  checks both lists match, and that every relative link in the docs resolves), and is reported
  in the summary. Mark finished tasks `[X]` in
  `tasks.md`, and mark task text that a later decision changed.
- The completeness rule (90% of days per season, 80% of seasons) is our own assumption, not a
  WMO rule; do not cite WMO for it.
- The assignment brief and Northline's answers (Ofek, recorded in `spec.md`) are binding; every
  change must stay consistent with them and with decisions D1-D65 (and any later D numbers).
- Rebuild and commit a snapshot only when its data or config really changes; each one adds
  about 33 MB to the git history.
- Work milestone by milestone and stop after each one for review.
