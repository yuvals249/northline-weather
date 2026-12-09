# HTTP API Contract

Base path `/v1`. JSON in and out, except the CSV export. FastAPI also serves the generated
OpenAPI schema at `/openapi.json` and docs at `/docs`; this file is the human-readable contract.

All `/v1` endpoints require `Authorization: Bearer <token>` (demo tokens from the environment).
Every response that contains figures includes `snapshot_id`, `data_as_of` and `config_version`.
Field shapes are defined in [data-model.md](../data-model.md) section 3.

## Natural-language questions (uses the LLM)

### `POST /v1/ask`

Request:

```json
{ "question": "Which Midwest hubs get hit worst in winter?", "conversation_id": null }
```

Response `200`: `Answer` (narrative, structured results with the main one first, the main
query, changed fields, `rank_changes`, `notices`, `narrative_reason`, `narrative_basis` and `follow_ups` (D59), `newer_snapshot_id`, refusal flag, guard
result, snapshot and config version; D30, D32). A follow-up sends the returned
`conversation_id`; it stays on the conversation's snapshot, and if a newer one has been
published since, `newer_snapshot_id` names it and the narrative says so (FR-036).

`results` is a list of `{kind, data}` items, where `kind` is `ranking`, `explanation`,
`figures`, `comparison`, `damage` or `changes` and `data` is exactly what the matching
structured endpoint returns for the same parameters. `query` is the validated tool input of the
last tool call; `guard` includes `failed_numbers`.

Errors: `400` question empty or over `max_question_chars`; `401` missing or unknown token;
`404` unknown `conversation_id`, or one started by another user; `429` daily question limit
reached. If the LLM provider fails or declines, the response is still
`200`, with `narrative_source: "template"` and the reason in the audit log; if it failed before
any tool ran, the narrative says so and points to the structured endpoints below, which do not
use the LLM.

## Structured endpoints (no LLM; same engine the tools use)

| Method and path | Query parameters | Returns |
|-----------------|------------------|---------|
| `GET /v1/meta` | none | `Meta`: hubs (station, station county, event county and zones, hazards not applicable, regions), regions, hazards, measures with thresholds and sources, ranking groups built so far, weights per group, windows, completeness rule, current snapshot, config version |
| `GET /v1/rankings/{group}` | `group` = `winter`, `all` or a hazard (`snow`, `extreme_cold`, `ice`, `heat`, `hurricane`, `flood`, `severe_storms`; equal weights over that hazard's measures, D26); `region`, `exclude` (hazards, repeatable), `window`, `year` | `RankingResult`: ranked `rows` and `not_ranked` hubs with reasons (spec D18); every row, not-ranked hub and figure has a `location` (station and event county, D16); a measure that does not apply is `"not_applicable"`, never 0 (D19) |
| `GET /v1/rankings/{group}.csv` | same as above | CSV, one row per hub and measure (ranked and not-ranked hubs), with rank or "not ranked" and its reason, value or status ("insufficient data", "not applicable"; never 0 for either), source, coverage, station, station county, event county, snapshot and config version columns, then the data-coverage columns (D33): not-applicable reason, backup station and days filled, NWS office, months without office records, months in window, and the gap months with their usual counts |
| `GET /v1/hubs/{hub_id}/figures` | `measure` (repeatable; none means every measure built so far), `window` (default `history`), `year` (only for `calendar_year` and `snow_season`; default the last complete one) | `FigureLookup` (spec D24): the query with the year used, the hub and its `location`, the `figures` (each period with the window in words and exact dates, station coverage with `missing_days`), and `alternatives`, the other windows that can be asked for |
| `GET /v1/compare` | `hubs` (2 or more, repeatable), `hazards` (repeatable; none means all), `window`, `year` | `Comparison` (spec D26): per measure of the chosen hazards, each hub's `Figure` (with `not_applicable` where configured, never 0) and the `highest` hub among those with sufficient data; not a ranking |
| `GET /v1/explain` | `hub`, optional `other`, plus the ranking parameters (`group` default `winter`, `region`, `exclude`, `window`, `year`) | `Explanation` (spec D23): both hubs' positions, per measure the figures, scaled values, weight, contributions and difference, the tie-break when tied, the ranking query it explains; a not-ranked hub gets its reason, never a position (D18) |
| `GET /v1/damage` | `hubs` (1 or more, repeatable), `measures` (repeatable; the measures in `[damage].measures`; none means all), `window`, `year` | `DamageResult` (spec D28): the query, the configured label and one `DamageReport` per hub and measure, each with its label, note, status, event IDs and records not included (hurricane amounts also name their HURDAT2 storm, snow, cold and heat amounts their station day); separate from rankings |
| `GET /v1/changes` | optional `hub`, optional `from`, `to` snapshot IDs (default: previous and current) | `ChangeReport` (D39): per hub, each history figure whose value or status changed (old, new) and changed winter and all-hazards positions, with both snapshots' data-as-of dates; `404` with the message if there is no earlier snapshot, and with the valid values for an unknown hub or snapshot |

Errors share one shape: `{"error": "..."}`, with `"valid": [...]` where there is a list. An
unknown hub, region, hazard, measure or ranking group, or a hub outside the requested region view, gives `404` with the valid
values (for a region view, the hubs in it); an unknown window, a `year` with a window that takes
none, or a year outside the configured history or not yet complete gives `400` with the valid
windows. A missing or unknown token gives `401`.

## Operations

| Method and path | Auth | Purpose |
|-----------------|------|---------|
| `GET /healthz` | none | liveness, current snapshot ID, `data_as_of`, config version |
| `GET /` and `GET /app.js` | none | analyst page (static page and its script; it calls `/v1/meta` to check the user's token at sign-in and on load (D52), then `/v1/ask` and the CSV export with it) |

Data refresh is not an HTTP endpoint: it runs from the CLI (`northline refresh`) by an operator,
so no API caller can trigger network access to NOAA.

## Guarantees

- Same parameters, snapshot and config give byte-identical JSON for structured endpoints.
- No endpoint writes data except the audit log.
- Storm Events figures carry `coverage.office_gaps` and the flag `office_months_without_records`,
  and damage reports carry `office_gaps` and `coverage_note`, when the hub's NWS office has
  months with no records at all (D31); station figures name a backup station and its filled days
  in `source.backup_station`, and a not-applicable figure gives `source.reason` (D29).
- Rankings, ranking CSVs, figures, comparisons and explanations never contain damage amounts;
  reported damage is returned only by `GET /v1/damage` (and the matching tool), always with its
  label, and `/v1/ask` includes it only when the question asks about cost, losses or damage.
- `/v1/ask` results contain only figures produced by the structured engine.
- A refused `/v1/ask` answer (`refused: true`) has the fixed refusal text followed by its results
  rendered by fixed rules, never the model's text; an investment or forecast refusal carries
  recorded figures attached by the server (`evidence_attached: true`, D36). A model narrative with
  verdict or forecast wording, or one written after every tool call was rejected, is replaced by
  fixed text (D37, D38); so is one that quotes the system rules (leak check, D43). A request the model provider's own policy declines is a refusal with
  `refusal_reason: "provider_refused"`, not a provider error (D41). A question about a place that
  is not a hub says so and lists the hubs (`refusal_reason: "not_a_hub"`, D44).
