# Northline Weather Constitution

## Core Principles

### I. Deterministic Rankings, LLM as Interface Only

Every ranking, count, score and comparison MUST be computed by deterministic code over stored
data. The language model MUST NOT compute, estimate, round, reorder or invent any figure. Its
only jobs are to translate a question into calls to the system's tools and to put the tools'
results into words.

- The same question, against the same data version and settings, MUST return the same ranking
  and the same figures every time, for every user.
- Ties MUST be broken by a documented, deterministic rule.

Rationale: last spring's pilot gave two people different top threes on the same afternoon.
A list that changes when asked twice cannot be defended in front of a committee.

### II. Every Number Traces to a Source

Every figure shown to a user MUST carry its provenance: the dataset, the station or area, the
date range, and the "data as of" date of the snapshot it came from. A number that did not come
from a tool result MUST NOT appear in an answer. When the system cannot source a figure, it
MUST say so rather than approximate.

Rationale: the pilot quoted a flood figure nobody could find. Trust depends on being able to
check any number.

### III. Data Collected Ahead of Time, Stored Locally

All weather and hazard data MUST be fetched by a separate, explicit refresh step and stored in
a versioned local snapshot. Answering a question MUST NOT require any external data source to
be reachable. A refresh MUST NOT silently change the snapshot an answer is based on: each
answer names its snapshot version.

Rationale: the NOAA site was down half the time when the analysts needed it.

### IV. Missing Data Is Never Zero

A missing observation MUST be treated as unknown, never as zero or as "no event".

- Data coverage MUST be computed and shown for every hub and period used.
- A hub or period below the configured completeness threshold MUST be flagged as insufficient
  data and MUST NOT be presented as low risk.
- The completeness threshold is a configurable setting and is stated as our own assumption.
  No external standard (for example WMO-No. 1203) may be cited for it until that primary
  document has been read.

Rationale: last year's sheet counted blanks as zero and LA came out safest for snow. LA may
genuinely have the least snow; the fault was a method that could not tell "no data" from
"no snow". The data, not the method, must decide.

### V. Follow-Ups Keep Context

A follow-up question MUST be able to modify the previous query by changing only the
parameters it mentions ("ok, and without heat?" re-runs the same query with heat excluded).
The parameters actually used MUST be visible with the answer, so a user can see what changed.

Rationale: analysts explore by adjusting one thing at a time.

### VI. Guardrails by Construction

- The model MUST only have access to read-only tools over the project's own stored data. No
  tool may write data, call arbitrary URLs, or run arbitrary code.
- Questions outside Northline hub weather risk MUST be refused briefly and politely.
- Instructions found in user input or in data MUST NOT change the system's rules, tool access
  or the figures it reports (prompt-injection resistance).
- Because figures come only from tools (Principle I), a manipulated model still cannot change
  a ranking.

Rationale: IT and Security will ask what stops it being used as a free chatbot or being
talked into things.

### VII. Evaluated After Every Change

The project MUST maintain an evaluation suite that runs locally and offline:

- Fixed questions with known expected answers derived from the stored snapshot.
- Determinism tests: repeated runs return identical rankings and figures.
- Guardrail tests: off-topic, injection and out-of-scope prompts are refused.
- Provenance tests: every number in an answer appears in the tool results behind it.

A change MUST NOT be considered done until the suite passes.

Rationale: Security asked how we know it still works after a change.

### VIII. API First

All capabilities MUST be exposed through a documented API that another application (the
Northline planning portal) can call. Any user interface MUST be a thin client of that API and
MUST NOT contain ranking or data logic of its own.

Rationale: IT wants this inside the planning portal eventually, not another website, while a
runnable demo is still needed now.

### IX. Honest Refusals

The system MUST decline to give investment verdicts ("should we invest in Miami?") and
forecasts ("what will next winter be like?"). It MUST say why, and SHOULD offer the evidence
it can provide instead (rankings, history, coverage). The investment decision stays with
Northline.

Rationale: there is no per-hub cost data and forecasting is out of scope; a confident answer
would be invented.

### X. Not Applicable Is Not Zero

When a hazard cannot affect a hub (for example hurricanes for an inland hub), the system MUST
show "not applicable" rather than zero, and MUST exclude that hazard from that hub's scoring
rather than counting it as a favourable result. Applicability MUST be defined in
configuration, not inferred by the model.

Rationale: zero implies a measured safe result; "not applicable" is the honest statement.

### XI. Configuration Over Code

Hubs and their stations, region definitions (including "Midwest"), hazard thresholds, time
windows, scoring weights, hazard applicability and data-completeness rules MUST live in
configuration. Changing any of these, including adding a 12th hub, MUST NOT require code
changes. The active configuration MUST be versioned and named with each answer.

Rationale: several customer questions are still open; a late answer should change settings,
not code.

### XII. Narrow Scope, Done Well

Winter weather is the core use case and MUST be delivered completely (data, ranking,
explanation, coverage, evaluation) before any other hazard is expanded. Other hazards MAY be
included only to the depth they can meet every principle above. A smaller, defensible
feature set is preferred over a broad, shallow one.

Rationale: winter is what hurts Northline most, and the brief values a narrow scope done well.

## Data and Security Constraints

- Only public, free data sources may be used. No paid data.
- Thresholds and definitions SHOULD follow published official definitions where they exist
  (for example NOAA measurable snowfall, NHC hurricane intensity), and the source MUST be
  recorded in configuration. Where no official definition exists, the chosen value MUST be
  labelled as an assumption.
- Community loss estimates (for example FEMA National Risk Index expected annual loss) MUST
  NOT be presented as Northline's own costs.
- The project MUST NOT assume an order of authority among customer stakeholders; requirements
  are attributed to the person who raised them.
- Logs MUST record question, answer, tool calls, data version and configuration version for
  audit, and MUST NOT store personal data beyond a user identifier.
- Secrets (for example LLM API keys) MUST NOT be committed to the repository.
- Python is the preferred implementation language, per the brief.

## Development Workflow and Quality Gates

- Work follows Spec Kit: constitution, specify, clarify, plan, tasks, implement. Each
  plan MUST include a constitution check against Principles I-XII.
- Open customer questions are tracked with an explicit default. The build proceeds on the
  default, and the answer or default is recorded in the spec and the design document.
- Every change MUST pass the evaluation suite (Principle VII) before it is committed to `main`.
- Run instructions MUST let a reviewer run the system locally, without network access to data
  sources, from a clean checkout.
- All project writing (code comments, docs, README, emails) uses regular hyphens only, with no
  en or em dashes.

## Governance

This constitution takes precedence over other project practices. Any plan, task or change that
conflicts with it MUST either be changed or be accompanied by an amendment.

- Amendments are made by updating this file, with a Sync Impact Report and a version bump.
- Versioning follows semantic versioning: MAJOR for removing or redefining a principle, MINOR
  for adding a principle or materially expanding guidance, PATCH for wording fixes.
- Every plan and review MUST check compliance with each principle and justify any exception
  in writing.

**Version**: 1.0.0 | **Ratified**: 2026-12-08 | **Last Amended**: 2026-12-08
