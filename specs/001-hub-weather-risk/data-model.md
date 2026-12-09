# Data Model: Hub Weather Risk Assistant

Phase 1 output. Three layers: configuration (TOML, edited by people), the snapshot (SQLite,
written only by refresh), and results (computed on request, never stored except in the audit
log).

## 1. Configuration

### `config/hubs.toml`

```toml
# 12 hubs: chicago, minneapolis, kansas_city, columbus, denver, dallas, houston, miami,
# memphis, los_angeles, seattle, atlanta (Northline, 2026-12-08)
[[hubs]]
id = "chicago"                      # stable key, lowercase
name = "Chicago"
state = "IL"
lat = 41.9602                       # station location unless Northline gives hub coordinates
lon = -87.9316
station_id = "USW00094846"
station_name = "CHICAGO OHARE INTL AP"   # refresh fails if NCEI name differs
station_county_fips = "17043"       # county the station lies in (shown in answers, D16)
station_county_name = "DuPage County, IL"
county_fips = "17031"               # event county: the city center's (D16), county-based events
county_name = "Cook County, IL"
zones = ["COOK", "NORTHERN COOK COUNTY", "CENTRAL COOK COUNTY"]   # NWS zone names, zone-based events
wfo = "LOT"                          # the NWS office writing the hub's Storm Events records (D31)
hazards_not_applicable = ["hurricane"]   # counts as 0 risk, shown as "not applicable" (D19)
# not_applicable_reasons = { snow = "..." }   # why a hazard does not apply, shown with the figure (Miami, D29)
# backup_station = { station_id, station_name, station_county_fips, station_county_name, lat, lon,
#                    distance_km, elements = ["SNOW"] }   # fills only blank days (Atlanta, D29)
# Denver, Memphis and Los Angeles: station_id is a nearby station chosen by D17; the replaced
# airport station is kept as a comment.

[[regions]]
id = "midwest"
name = "Midwest"
source = "Northline (Ofek), 2026-12-08"
hubs = ["chicago", "minneapolis", "kansas_city", "columbus"]
```

Validation: unique hub IDs; every state is a US postal code; `wfo` is three capital letters;
`hazards_not_applicable` only names configured hazards and `not_applicable_reasons` only names
hazards in it; a backup station is not the hub's own station; every hub in a region is a configured hub, and a region has at least one
hub.

### `config/settings.toml`

```toml
[windows]
winter_months = [11, 12, 1, 2, 3]
history_seasons = 30
last_complete_winter = "2025-26"
last_calendar_year = 2025

[completeness]
min_day_share_per_season = 0.90     # assumption, not WMO
min_season_share = 0.80             # assumption, not WMO
event_lag_months = 6                # periods ending this close to the snapshot date are flagged

[[measures]]
id = "snow_days"
hazard = "snow"
group = "winter"
element = "SNOW"
op = ">="
threshold = 1.0
unit = "in"
label = "Days with 1.0\" or more of snowfall"
source = "Our decision D2 (Northline has no formal threshold; no official snow-day definition)"

[[measures]]
id = "cold_days"
hazard = "extreme_cold"
group = "winter"
element = "TMIN"
op = "<="
threshold = 0
unit = "F"
source = "Our decision D3 (Northline has no formal threshold); computed from daily minimum temperature"

[[measures]]
id = "ice_storms"
hazard = "ice"
group = "winter"
event_types = ["Ice Storm"]
unit = "event days"                 # decision D14: distinct days with a record, not records
source = "NOAA Storm Events 'Ice Storm' (NWS classification); our decisions D4 and D14"

# ... snow_days_measurable (0.1 in, reported only), heat_days (TMAX >= 100 F, D6),
# hurricanes (HURDAT2, 64 kt, 50 nmi, D7), floods (Flood, Flash Flood, Coastal Flood,
# Storm Surge/Tide, D8), severe_storms (Tornado, Hail, Thunderstorm Wind, D9);
# floods and severe_storms are also counted in event days (D14)

[weights.winter]                    # our decision D5: equal weights
snow_days = 1.0
cold_days = 1.0
ice_storms = 1.0

[damage]                            # decisions D11 to D13, D15; separate, only when asked, never in a score
measures = ["snow_days", "cold_days", "ice_storms", "heat_days", "floods", "severe_storms", "hurricanes"]
label = "Damage reported for the hub's county or zone (NOAA Storm Events). Community-wide, not Northline's costs, not adjusted for inflation."

[damage.notes]                      # shown with the label for that measure
floods = "Flood totals include flooding and storm surge caused by hurricanes and tropical storms."
hurricanes = "Only hurricane and tropical storm records during storms counted as hurricane hits for this hub; each amount names its storm. Storm surge and flooding from the same storms are under floods."
snow_days = "Only NWS winter records whose dates overlap a day counted as a snow day at the hub's station; each amount names its day. Records on other days are not included."
cold_days = "Only NWS cold records whose dates overlap a day counted as a cold day at the hub's station; each amount names its day. Records on other days are not included."
heat_days = "Only NWS heat records whose dates overlap a day counted as a heat day at the hub's station; each amount names its day. Records on other days are not included."

[damage.station_days]               # decision D13: match = overlap with a counted station day
snow_days = ["Winter Storm", "Heavy Snow", "Blizzard", "Lake-Effect Snow", "Winter Weather", "Sleet"]
cold_days = ["Cold/Wind Chill", "Extreme Cold/Wind Chill"]
heat_days = ["Heat", "Excessive Heat"]   # names confirmed at refresh

[damage.hurricanes]                 # decision D12
event_types = ["Hurricane (Typhoon)", "Hurricane", "Tropical Storm"]   # names confirmed at refresh
match_days_before = 1               # record may begin 1 day before the hit date
match_days_after = 2                # and up to 2 days after it

[limits]
max_question_chars = 500
max_questions_per_user_per_day = 100

[llm]
provider = "xai"                    # adapter name: "xai" or "scripted" (tests)
model = "grok-4.7"                  # alternative: "grok-4.3"
reasoning_effort = "low"
base_url = "https://api.x.ai/v1"
api_key_env = "XAI_API_KEY"         # name of the env variable, never the key itself
timeout_seconds = 30                # one model request; at most 30 (D57)
question_budget_seconds = 60        # all requests of one question; at most 60 (D57)
max_requests_per_question = 4
```

Validation: every weight names a measure in its group; weights are non-negative and not all
zero; thresholds have units; each measure has a `source`; every measure in `[damage].measures`
and every key in `[damage.notes]` and `[damage.station_days]` names a configured measure; event
type lists are non-empty; `match_days_before` and `match_days_after` are non-negative integers;
`timeout_seconds` is more than 0 and at most 30, `question_budget_seconds` more than 0 and at
most 60, and the timeout not more than the budget (D57 amended): a higher value is an error at
load, never capped silently, and `NORTHLINE_LLM_TIMEOUT_SECONDS` is checked the same way.

**Config version** (D60): first 12 hex characters of SHA-256 over the parsed content of both
files without the model and server settings (`[llm]` and `[limits]`), as canonical JSON. It
covers what affects the data and the scores, so a timeout, model or daily-limit change and a
comment never change it or force a snapshot rebuild; a hub, threshold, weight, window, damage
or source change does.

## 2. Snapshot (SQLite, read-only after build)

| Table | Columns | Notes |
|-------|---------|-------|
| `stations` | `station_id` PK, `name`, `lat`, `lon`, `first_date`, `last_date` | From NCEI metadata |
| `daily_obs` | `station_id`, `date`, `element` (`SNOW`/`TMIN`/`TMAX`), `value` (US units, NULL if missing or QC-failed), `raw_value`, `qflag`, `mflag` | PK (`station_id`, `date`, `element`). One row per calendar day in the window, including days with no report (value NULL), so coverage is a simple count |
| `events` | `event_id` PK (Storm Events ID), `event_type`, `begin_date`, `end_date`, `state`, `cz_type` (C/Z), `cz_fips`, `cz_name`, `hub_id`, `source_file`, `damage_property_usd` (REAL, NULL = not reported), `damage_crops_usd` (REAL, NULL = not reported) | Matched by each record's own `cz_type` (C on county FIPS, Z on state and zone name). Hurricane and tropical storm records (`[damage.hurricanes]`) and winter, cold and heat records (`[damage.station_days]`) are stored for damage matching only and feed no count. Event-based counts use distinct `begin_date` values per hub and measure (D14). Narrative columns are not stored. Damage strings ("25.00K", "1.2M", "0.5B") are parsed to US dollars; blank or unparseable stays NULL, never 0 (FR-011a) |
| `event_years` | `year`, `source_file`, `loaded` (bool), `rows_matched` | One row per year in the window; the basis of event coverage |
| `hurricane_hits` | `storm_id`, `storm_name`, `year`, `hub_id`, `closest_nmi`, `max_wind_kt_within_radius`, `hit_time` | Derived at refresh from HURDAT2; PK (`storm_id`, `hub_id`) |
| `office_months` | `wfo`, `month` (YYYY-MM), `records` | Written at refresh (D31): records of any type and area per configured NWS office and month, every month of a loaded year up to the last record, 0 included; PK (`wfo`, `month`) |
| `coverage_report` | `hub_id`, `measure_id`, `season`, `valid_days`, `expected_days`, `share` | Written at refresh for the manifest and the change report |

`manifest.json`: `snapshot_id`, `created_utc`, per source `{url, downloaded_utc, sha256,
rows, first_date, last_date}`, `data_as_of` (the earliest of the sources' last dates), config
version used at build, and the refresh coverage summary.

State transitions: `building` (temporary directory) to `ready` (atomic rename). A failed build
never replaces a ready snapshot. Snapshots are never edited.

## 3. Results (computed, returned by API and tools)

### Figure

`hub_id`, `measure_id`, `value` (number or null), `status` (`ok` | `insufficient_data` |
`not_applicable` | `no_events_recorded`), `flags` (may include `recent_period_incomplete` and
`office_months_without_records`),
`unit`, `period` (`start`, `end`, `label`, `kind` (`winter` | `calendar_year` |
`snow_season`), `seasons` averaged over, `description`: the window in words with exact dates,
spec D24), `coverage` (station measures: `valid_days`, `expected_days`, `missing_days`,
`share`, `seasons_used`, `seasons_total`; event measures: `years_loaded`,
`years_expected`, `years_from` (`storm_events` | `hurdat2`, D59), `share`, `office_gaps` (D31: `wfo`, `months` with no records at all from the
hub's office, `months_in_window`, `usual_records`: the office's median count for each such
month's calendar month, context only, D35), plus the note that missing reports cannot be detected and,
when there are such months, that a 0 there is not confirmed), `source` (`dataset`,
`station_id` or area, `record_ids` for events, `storms` for hurricanes: `storm_id`, `name`,
`hit_date` of each HURDAT2 hit, with the hit `rule`; `backup_station` for station measures with
one (D29: `station_id`, `station_name`, `station_county`, `distance_km`, `days_filled`);
`reason` for a not-applicable figure), `location` (`station_id`, `station_name`,
`station_county`, `station_county_fips`, `event_county`, `event_county_fips`,
`event_zone_names`, `note` when the station lies outside the event county; spec D16),
`definition` (label, unit, threshold, operator, source), `seasons` (per season or year: value,
whether it counted, days with data or whether the year is loaded), `snapshot_id`,
`data_as_of`, `config_version`.

### FigureLookup (spec D24)

`query` (`kind` `lookup`, `hub`, `measures`, `window`, `year`: the year used, resolved when not
given), `hub_id`, `hub_name`, `location`, `window`, `figures` (list of Figure), `alternatives`
(the other windows that can be asked for: `window`, `year`, `description`), `snapshot_id`,
`data_as_of`, `config_version`.

### Comparison (spec D26)

`query` (`kind` `compare`, `hubs`, `hazards`, `measures`, `window`, `year`), `hubs` (each
`hub_id`, `hub_name`, `location`), `measures` (per measure: `measure_id`, `hazard`, `label`,
`unit`, `source`, `figures` (one Figure per hub, in the order of `hubs`), `highest` (hub IDs
with the highest figure among those with sufficient data; empty when fewer than two have one)),
`method`, `snapshot_id`, `data_as_of`, `config_version`. No damage field.

### Query

`kind` (`rank` | `lookup` | `compare` | `explain` | `changes` | `damage`), `hazard_group` (`winter` |
`all` | a hazard), `measures`, `exclude_hazards`, `hubs`, `region`, `window` (`history` |
`last_winter` | `calendar_year` | `snow_season`), `year`, `weights`. Follow-ups produce a new
Query and a `changed` list of fields.

### RankingResult

`query`, `parameters_used`, `rows` (ordered: `rank`, `hub_id`, `hub_name`, `score`, `scaled`
per measure (a number, or `"not_applicable"` for a measure that does not apply, which counts as
0 risk; spec D19), `weights_used` (the same for every ranked hub), `location`, `figures`,
`flags`, `tied_with`), `weights_used`, `method` (text of the scaling, applicability and
tie-break rules), `not_ranked` (hubs lacking sufficient data for a weighted measure, spec D18:
`hub_id`, `hub_name`, `reason`, `missing` (per measure: `measure_id`, `label`, `data`,
`seasons_passing`, `seasons_total`, `seasons_needed`, `season_unit`, `passing_seasons`),
`location`, `figures`), `snapshot_id`, `data_as_of`, `config_version`.

### Explanation

`query` (`kind` `explain`, `hubs`), `ranking_query` it explains, `parameters_used`, `hub_a`
and `hub_b` (optional) positions (`status` `ranked` | `not_ranked`, `rank`, `ranked_count`,
`score`, `tied_with`, `not_ranked_reason`, `location`), `measures` (per measure: `label`,
`unit`, `weight`, `source`, and for each hub the `figure`, `scaled` value (a number,
`"not_applicable"`, or null when the hub is not ranked) and `contribution`, plus the
`difference`), `score_difference`, `higher_hub`, `tied`, `tie_break`, `drivers` (measure IDs,
largest first), `statement`, `method`, `snapshot_id`, `data_as_of`, `config_version`. The
arithmetic is fixed in spec D23.

### DamageResult (spec D28)

`query` (`kind` `damage`, `hubs`, `measures`, `window`, `year`), `label`, `reports` (list of
DamageReport), `snapshot_id`, `data_as_of`, `config_version`.

### DamageReport

`hub_id`, `hub_name`, `measure_id`, `measure_label`, `period`, `label` (the configured label,
always present), `note` (from `[damage.notes]`, if any), `status` (`ok` | `no_matching_records`
| `not_applicable` for hurricanes at hubs where they do not apply | `insufficient_data` when
the hub's figure for the measure is insufficient data), `location`, `storms` (hurricanes: each
hit in the window with `storm_id`, `name`, `hit_date`, `events_matched`, `property_usd`),
`events_matched`, `records_not_included` (`count`, `reasons` counted by `outside_window` |
`no_counted_day` | `station_days_unknown`, and the `event_ids`; always 0 for ice storms, floods
and severe storms), for each of `property` and `crops` a total: `reported_total_usd` (sum of
reported amounts, or null shown as "not reported" when no event has one), `events_reported`,
`events_not_reported`; and one `events` list (each `event_id`, `date`, `end_date`,
`event_type`, `area`, `property_usd` and `crops_usd` (null for "not reported"),
`source_file`, for hurricanes `storm_id`, `storm_name`, `hit_date` and a `flags` entry
`matched_two_hits` when it fell in two windows, and for snow, cold and heat the
`matched_day`); `office_gaps` and `coverage_note` (D31; a hurricane hit in a month with no office
records has `hit_month_without_office_records` and is named in the note);
`source` (dataset, area, source files, and for hurricanes HURDAT2 and the match window),
`snapshot_id`, `data_as_of`, `config_version`. Only for the measures in `[damage].measures`.
Never part of `RankingResult`, `Explanation`, `Figure`, comparison results or any score; in
`/v1/ask` answers it appears only when the question asks about cost, losses or damage (D15).

### ChangeReport

`query` (`hub_id`, `from_snapshot`, `to_snapshot`), `from_snapshot` and `to_snapshot` (each
`snapshot_id`, `data_as_of`, `config_version`), `hubs` (only hubs with a change: `hub_id`,
`hub_name`, `figures` with `measure_id`, `label`, `unit`, `window`, `old` and `new` as
`{value, status}`, and `ranks` with `ranking` (`winter` | `all`), `old_rank`, `new_rank`, null for
not ranked), `unchanged_hubs`, `rankings_compared`, `window` (`history`), `note`,
`config_version` (D39).

### Answer (API `/v1/ask`)

`conversation_id`, `narrative`, `narrative_source` (`model` | `template`), `narrative_reason` (required,
D59, why this text: `model` | `guard_replaced` | `provider_failed` | `vague_question` | `no_tool` |
`tool_rejected` | `refused`), `narrative_basis` (required, D59, what the text was built from: `model` |
`results` | `lookup_message` | `nothing`; only the pairs in `loop.ALLOWED_PAIRS` are accepted, and
`narrative_source` is `model` exactly when the basis is; the page's badge is one sentence for each),
`results` (list of
`{kind, data}` with one of the above as `data`, the main result first, D30), `query` (the main
call's validated tool input, D30), `changed` (fields of the main query that differ from the
previous answer's), `rank_changes` (follow-up rankings: `hub_id`, `hub_name`, `before`, `after`,
null for not ranked, D32), `notices` (the newer-snapshot sentence, FR-036, which is also in the
narrative; the page prints a notice only if the narrative does not already say it. An excluded
hazard that is not part of the ranking is said in the narrative, not as a notice, D54), `follow_ups` (the page's "Ask next"
buttons, by one rule on the server, D59), `newer_snapshot_id` (FR-036),
`refused` (bool) with `refusal_reason` (`off_topic` |
`investment` | `forecast` | `manipulation` | `not_a_hub`, from the `decline` tool, D44, or `provider_refused` when the
model provider's own policy declined, D41), `evidence_attached` (bool:
the server added recorded figures to an investment or forecast refusal, D36), `guard`
(`numbers_checked`, `passed`, `replaced`, `failed_numbers`, `followup_check`: null on a first
question, else `passed` or `failed: ...`; `scope_check`: null for template text, else `passed` or
`failed: says '...'`, D37; `leak_check`: the same for quoted system rules, D43), `provider`,
`model`, `snapshot_id`, `data_as_of`, `config_version`.

### AuditRecord (JSON Lines)

`time_utc`, `user_id`, `conversation_id`, `question`, `narrative`, `narrative_source`,
`narrative_reason` and `narrative_basis` (D59), `tool_calls` (name, input, validation result, result summary; `by: "server"` for refusal
evidence, D36), `guard`, `refused`,
`provider_error` (if any), `provider_retries` (the errors retried: a timeout, a lost connection,
HTTP 429 or a 5xx, at most one per question; D45, D57), `provider`, `model`, `usage` (tokens),
`snapshot_id`, `config_version`, `latency_ms`. Optional: `model_text`, the model's text, written
only when the guard replaced it (D56); a used text equals `narrative`. No other personal data.

## 4. Validation rules from requirements

- A NULL `value` never counts toward a threshold count (FR-017).
- "Season" in the completeness rule means the measure's period: a winter season (November to
  March) for winter measures, a calendar year for heat days and the event-based non-winter
  measures.
- Hurricane coverage is the share of years in the window covered by the HURDAT2 file (its first
  and last storm years), with the same note as event measures that a missing record cannot be
  detected.
- A season counts only if `valid_days / expected_days >= min_day_share_per_season`; a hub
  measure is `insufficient_data` if counted seasons / total seasons `< min_season_share`
  (FR-019).
- `not_applicable` comes only from `hazards_not_applicable` (FR-020).
- The in-progress season is never in `seasons_used` (FR-035).
- Every Figure has a non-empty `source` and `snapshot_id` (FR-012).
- Event coverage = loaded years / expected years from `event_years`; a figure whose period ends
  within `event_lag_months` of the snapshot date carries `recent_period_incomplete` (FR-018).
- An event record matches a hub by its own `cz_type`: `C` on `county_fips`, `Z` on state and zone
  name (R10).
- Damage columns are read only by `engine/damage.py`; `RankingResult` and `Explanation` never
  contain damage, and scores are identical whatever the damage values are (FR-011a).
- A NULL damage field is "not reported": it is excluded from `reported_total_usd`, counted in
  `events_not_reported`, and never shown as $0; a reported zero is shown as $0 (FR-011a).
- Every `DamageReport` carries the configured `label` and the event IDs behind each amount
  (FR-011).
- Each event ID appears in at most one damage block (FR-011a): flood and storm surge types feed
  only `floods`, hurricane and tropical storm types feed only `hurricanes`.
- A hurricane damage event counts only if it is in the hub's zones and begins from
  `match_days_before` before to `match_days_after` after a `hurricane_hits` date for that hub; it
  names that `storm_id`; inside two windows it goes to the nearer hit date, ties to the earlier
  storm, and is flagged (D12).
- A snow, cold or heat damage record counts only if its `begin_date` to `end_date` overlaps a day
  counted for that measure at the hub's station, and names that day (the earliest such day if
  several); if it overlaps no counted day but at least one day with a NULL value, it is not
  included with reason `station_days_unknown`, otherwise `no_counted_day`; if the hub's measure is
  `insufficient_data` the block is `insufficient_data`, and a record in a season that fails the
  completeness rule is not included with reason `station_days_unknown` (D13).
- Event-based counts (ice storms, floods, severe storms) are distinct `begin_date` values per hub
  and measure, not records; `record_ids` still lists every record (D14).
- Every block reports `records_not_included` (FR-011a).
- A block with no matched records (for example snow damage at a hub with no counted snow days)
  says "no matching records", never $0.
