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

Response `200`: `Answer` (narrative, structured results, query, changed fields, refusal flag,
guard result, snapshot and config version). A follow-up sends the returned `conversation_id`.

Errors: `400` question empty or over `max_question_chars`; `401` missing or unknown token;
`429` daily question limit reached. If the LLM provider fails or declines, the response is still
`200`, with `narrative_source: "template"` and the reason in the audit log; if it failed before
any tool ran, the narrative says so and points to the structured endpoints below, which do not
use the LLM.

## Structured endpoints (no LLM; same engine the tools use)

| Method and path | Query parameters | Returns |
|-----------------|------------------|---------|
| `GET /v1/meta` | none | hubs, regions, hazards, measures with thresholds and sources, windows, current snapshot, config version |
| `GET /v1/rankings/{group}` | `group` = `winter` or `all` or a hazard; `region`, `exclude` (hazards, repeatable), `window`, `year` | `RankingResult`: ranked `rows` and `not_ranked` hubs with reasons (spec D18); every row, not-ranked hub and figure has a `location` (station and event county, D16); a measure that does not apply is `"not_applicable"`, never 0 (D19) |
| `GET /v1/rankings/{group}.csv` | same as above | CSV, one row per hub and measure (ranked and not-ranked hubs), with rank or "not ranked" and its reason, value or status ("insufficient data", "not applicable"; never 0 for either), source, coverage, station, station county, event county, snapshot and config version columns |
| `GET /v1/hubs/{hub_id}/figures` | `measure` (repeatable), `window`, `year` | list of `Figure` |
| `GET /v1/compare` | `hubs` (2 or more), `hazards` (repeatable), `window` | figures per hub and hazard, with `not_applicable` where configured |
| `GET /v1/explain` | `hub`, optional `other`, plus the ranking parameters | `Explanation` |
| `GET /v1/damage` | `hubs` (1 or more), `measures` (repeatable; the measures in `[damage].measures`), `window`, `year` | list of `DamageReport`, each with its label, note, status, event IDs and records not included (hurricane amounts also name their HURDAT2 storm, snow, cold and heat amounts their station day); separate from rankings |
| `GET /v1/changes` | optional `hub`, optional `from`, `to` snapshot IDs (default: previous and current) | `ChangeReport`, or `404` with a message if there is no earlier snapshot |

Unknown hub or region: `404` with the list of configured hubs or regions.

## Operations

| Method and path | Auth | Purpose |
|-----------------|------|---------|
| `GET /healthz` | none | liveness, current snapshot ID, config version |
| `GET /` | none | demo UI (static page that calls the endpoints above) |

Data refresh is not an HTTP endpoint: it runs from the CLI (`northline refresh`) by an operator,
so no API caller can trigger network access to NOAA.

## Guarantees

- Same parameters, snapshot and config give byte-identical JSON for structured endpoints.
- No endpoint writes data except the audit log.
- Rankings, ranking CSVs, figures, comparisons and explanations never contain damage amounts;
  reported damage is returned only by `GET /v1/damage` (and the matching tool), always with its
  label, and `/v1/ask` includes it only when the question asks about cost, losses or damage.
- `/v1/ask` results contain only figures produced by the structured engine.
