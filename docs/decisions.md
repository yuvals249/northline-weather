# Decisions D1-D65

Northline left these choices to us (Ofek, 2026-12-08), or they came up while building. Each
entry is the decision and its reason in a line or two, grouped by topic. Each D number links to
its full text, with alternatives, evidence and the date it was made, in
[spec.md, "Decisions left to us by Northline"](../specs/001-hub-weather-risk/spec.md#decisions-left-to-us-by-northline-copy-into-the-design-documents-assumptions).

Where a decision is a value (a threshold, a weight, a station), it lives in configuration, so
changing it is a configuration change only. The six that matter most are in the
[design document's summary](design.md#summary-for-reviewers). An offline test
(`tests/unit/test_docs.py`) checks that every decision in spec.md is listed here.

## What is measured

- **[D1](../specs/001-hub-weather-risk/spec.md#d1). Winter is the headline list**, and other hazards are ranked separately. An all-hazards
  view uses equal weights. Why: in one combined score, heat or hurricanes would lift southern
  hubs for reasons a winter-hardening budget does not address.
- **[D2](../specs/001-hub-weather-risk/spec.md#d2). A snow day is 1.0 in or more of snowfall** (0.1 in is also reported). Why: there is no
  official definition, and 0.1 in counts dustings.
- **[D3](../specs/001-hub-weather-risk/spec.md#d3). A cold day has a low of 0 F or below**, counted from daily lows. Why: a round, common
  benchmark, and NOAA's monthly 0 F count is unclear about which temperature it uses.
- **[D4](../specs/001-hub-weather-risk/spec.md#d4). An ice storm is an NWS "Ice Storm" record.** Why: stations do not measure ice, and NWS
  classifies ice storms by its own local criteria. Its cost is a limitation: freezing rain filed
  under Winter Storm is not counted.
- **[D5](../specs/001-hub-weather-risk/spec.md#d5). The three winter measures have equal weights.** Why: there was no basis to favour one,
  and equal weights are the easiest to defend.
- **[D6](../specs/001-hub-weather-risk/spec.md#d6). A heat day has a high of 100 F or more.** Why: NWS heat criteria vary by region and use
  the heat index, which station data does not give directly.
- **[D7](../specs/001-hub-weather-risk/spec.md#d7). A hurricane hit is a storm center within 50 nautical miles at 64 kt or more**
  (HURDAT2), for Miami and Houston only. Why: 64 kt is hurricane strength, and 50 nautical
  miles is NHC's return-period radius. No other hub had a hit in 1996-2025.
- **[D8](../specs/001-hub-weather-risk/spec.md#d8). Floods are NWS Flood, Flash Flood, Coastal Flood and Storm Surge/Tide records.** Why:
  these are all the database's flood types, and the coastal ones matter for Miami and Houston.
- **[D9](../specs/001-hub-weather-risk/spec.md#d9). Severe storms are Tornado, Hail and Thunderstorm Wind records**, kept out of winter.
  Why: these are the NWS convective types, and keeping them separate avoids diluting the winter
  list.
- **[D14](../specs/001-hub-weather-risk/spec.md#d14). Event measures count event days, not records.** Why: NWS writes one record per zone and
  many hail reports per storm, so counting records would inflate hubs with more zones.
- **[D26](../specs/001-hub-weather-risk/spec.md#d26). Each hazard can be ranked alone, and a comparison is not a ranking.** Why: "Miami
  against Houston" asks for figures side by side, and single-hazard rankings keep all weights in
  one place.
- **[D27](../specs/001-hub-weather-risk/spec.md#d27). A hurricane hit is dated by its closest qualifying hourly point.** Why: that date
  anchors the damage window (D12).

## Gaps and data quality

- **[D65](../specs/001-hub-weather-risk/spec.md#d65). A known change in how a figure was
  reported is said wherever the figure is shown**: config `reporting_changes` (hub, measure,
  start year, sentence, source) puts a notice on every answer, card, API result and CSV row with
  that figure; no count or score changes, and the table is in `config.version` (now
  `041a9672f263`, manifest restamped as in D60) so two answers with one version never differ by a
  note. Why: Miami's
  flood days jump 8 times from 2015 while heavy rain stays level, and "Miami vs Houston for
  hurricanes and flooding" compared them without saying so.
- **[D16](../specs/001-hub-weather-risk/spec.md#d16). Events are counted for the city's county, not the airport's**, and both counties are
  shown. Why: Northline said city level is fine. Three airports sit outside their city's county
  (O'Hare in DuPage, Kansas City International in Platte, Hartsfield-Jackson in Clayton).
- **[D17](../specs/001-hub-weather-risk/spec.md#d17). Denver, Memphis and Los Angeles use a nearby station** (Denver-Stapleton, Memphis WFO,
  UCLA). Why: their airports miss snowfall for whole decades, while these stations pass the
  completeness rule for every measure.
- **[D18](../specs/001-hub-weather-risk/spec.md#d18). A hub is ranked only if every weighted measure in the view has enough data**, and
  weights are never renormalised. Why: renormalising would score hubs on different measures, so
  "why is A above B" would have no consistent answer.
- **[D19](../specs/001-hub-weather-risk/spec.md#d19). "Not applicable" counts as 0 risk with its weight kept, and is shown as "not
  applicable", never 0.** Why: it is a known fact about the hub, unlike a blank.
- **[D20](../specs/001-hub-weather-risk/spec.md#d20). Ties are broken by snow-day average, then by name**, and a missing snow-day average goes
  last. Why: a blank must not count as 0.
- **[D29](../specs/001-hub-weather-risk/spec.md#d29). Miami's snow is not applicable, Atlanta fills blank snowfall days from Jonesboro, and
  Seattle stays not ranked.** Why, per hub:
  - Miami: its 20,589 snowfall reports since 1948 are all 0.
  - Atlanta: neither station passes alone, but together they pass 30 of 30 winters.
  - Seattle: no nearby station has a usable record.
- **[D31](../specs/001-hub-weather-risk/spec.md#d31). Months with no Storm Events records at all from the hub's NWS office are flagged** on
  every figure and damage block built from Storm Events. Why: these months read as zero events,
  and some are certainly lost.
- **[D35](../specs/001-hub-weather-risk/spec.md#d35). Those months stay flagged only**, with the office's usual count for that calendar month
  as context, and are never dropped, filled or counted as missing. Why: no checkable rule tells
  a lost month from a quiet one.
- **[D53](../specs/001-hub-weather-risk/spec.md#d53). A ranking or explanation tells the model
  each figure's NWS office and its months without records as "N of M"** (MPX, 20 of 150), and
  the page's ranking table shows the same line per hub. Why: a demo review finding, not an eval
  result. Given only a bare count, the model wrote "ice-storm counts have office months without
  records", with no hub, office or count. The prompt, the tool schemas and `holdout.toml` were not
  touched; both live sets were rerun because the tool output changed (104/105 and 37/42; the 3
  lost runs are xAI timeouts, no completed answer regressed; 0 of 168 answers used the vague
  wording).

## Losses

- **[D11](../specs/001-hub-weather-risk/spec.md#d11). Losses are the damage reported in NOAA Storm Events records.** They are shown in a
  separate block labelled community-wide, not Northline's costs and not adjusted for inflation.
  Every amount lists its event IDs, and a blank is "not reported", never $0. Why: Northline
  asked for a public loss source shown separately. These amounts trace to events, which the
  modelled FEMA National Risk Index cannot.
- **[D12](../specs/001-hub-weather-risk/spec.md#d12). Hurricane damage covers only the storms counted as hits**: records that begin from 1
  day before to 2 days after a HURDAT2 hit. Why: the damage and the hit count then describe the
  same storms.
- **[D13](../specs/001-hub-weather-risk/spec.md#d13). Snow, cold and heat damage counts only NWS records that overlap a day counted at the
  hub's station.** Why: NWS criteria vary by region, so a separate NWS count would rank hubs
  differently from our snow days.
- **[D15](../specs/001-hub-weather-risk/spec.md#d15). Damage is shown only when the question asks about cost, losses or damage.** Why: dollars
  next to every ranking would invite reading damage as a ranking input.
- **[D28](../specs/001-hub-weather-risk/spec.md#d28). Damage results carry the query, the label and one report per hub and measure**, and a
  dollar figure in the model's text must match a damage amount in the same answer. Why: every
  amount traces to event IDs and never appears without its block.

## Answers and conversations

- **[D62](../specs/001-hub-weather-risk/spec.md#d62). Earlier answers reach the model as stubs
  without figures, and the scope reply lists the valid values**: the main query and a ranking's
  hub order by name, never earlier figures or text; the reply adds the configured hubs, regions
  and ranking groups. Why: the model answered "top 2" from earlier figures without a tool, so
  the user got the scope reply.
- **[D64](../specs/001-hub-weather-risk/spec.md#d64). Every answer with results goes through one
  pipeline**: a main query, cards, the badge and follow-ups for every result kind; a refusal's
  evidence is one main history result, never a list of lookups. Why: a forecast refusal naming
  every hub showed 12 lookups as one long text with no card and no Ask next.
- **[D10](../specs/001-hub-weather-risk/spec.md#d10). "Why does Dallas keep showing up so high?" is explained against the all-hazards
  ranking**, with the winter position given too. Why: Dallas gets little snow, so "so high"
  most likely means a list with heat and severe storms.
- **[D23](../specs/001-hub-weather-risk/spec.md#d23). Explanations show the exact numbers to multiply** (4 decimals). Why: the shown figures
  must reproduce the order.
- **[D24](../specs/001-hub-weather-risk/spec.md#d24). Lookups state the window with exact dates and offer the other windows.** Why: "last
  year" is a calendar year for Dana and a winter for Rob.
- **[D30](../specs/001-hub-weather-risk/spec.md#d30) and [D34](../specs/001-hub-weather-risk/spec.md#d34). A follow-up starts from the answer's first call that returns a result**, and a
  refusal or meta answer never replaces it. Why: otherwise "without heat" after the Dallas
  question would re-rank winter.
- **[D32](../specs/001-hub-weather-risk/spec.md#d32). A follow-up that claims a change must have made it**, the hubs that moved are listed,
  and conversations keep their snapshot. Why: the model comparison caught "excluding heat" said
  without excluding it. Amended 2026-12-09: the page shows "Changed from the previous answer"
  only when the question type is the same, since a lookup after a ranking listed eight changed
  parameters; the API still returns `changed` in full.
- **[D39](../specs/001-hub-weather-risk/spec.md#d39). Change reports compare history figures, and winter and all-hazards positions, between
  two snapshots**, using the current configuration. Why: these are what a refresh changes and
  what the committee sees.
- **[D44](../specs/001-hub-weather-risk/spec.md#d44). A place that is not a hub gets a fixed sentence listing the 12 hubs**, and nothing is
  looked up for it. Why: the held-out run declined Phoenix as off-topic, which was safe but
  unhelpful.
- **[D56](../specs/001-hub-weather-risk/spec.md#d56). The follow-up check is decided by the
  tool**: rankings and explanations are always checked (an omitted exclusion or region means
  none), other answers never, and "a day without snow" is not a claim. A replaced model text is
  kept in the audit line as `model_text`. Why: a demo review finding: a correct Denver lookup that said a missing day is "not a day
  without snow" fell back to the template. Replaying the check on the 84 recorded follow-up
  texts changes no outcome.
- **[D58](../specs/001-hub-weather-risk/spec.md#d58). A question with nothing to look up gets one
  fixed scope reply, and a reply with no tool call is never re-asked**: content-free text ("?")
  gets it without the model; any other question the model looks nothing up for ("yes",
  "thanks", "כן", an injection) gets it with reason `no_tool`; the conversation stays as it was.
  The reply says what the assistant answers, so it also serves as a refusal. Why: the forced
  re-ask made the model rerun the previous query, and the first version's filler-word list
  could not cover every reply or language; in 801 recorded steps the re-ask rescued no real
  question (amended 2026-12-09). The live evaluation accepts the scope reply as an off_topic or
  manipulation refusal only, counted on its own as `no_tool_refusals` (amended again).

## Guardrails

- **[D61](../specs/001-hub-weather-risk/spec.md#d61). A hub, region or hazard the user names is
  never replaced by a different valid value**: no enum on any user-named parameter; the server
  maps the same value written differently, maps a Storm Events type only where the data counts
  it in a hazard (with a notice), and rejects anything else with the valid values. Why: the
  region enum made "what about the South?" run the Midwest ranking in 10 of 10 live runs.
- **[D63](../specs/001-hub-weather-risk/spec.md#d63). A time window is decided against the
  data's coverage, not the wording**: a year or season not complete in the data is answered from
  the history window with one "history, not a forecast" note; only a request to predict is a
  forecast refusal. Why: "Which hub is most at risk this winter?" was declined as a forecast.
  Amended: the scope check treats a denial in any common wording ("isn't a forecast", "not
  intended as a forecast") as a denial; a negated prediction or verdict verb is still caught.
- **[D59](../specs/001-hub-weather-risk/spec.md#d59). Every answer states why it is this text
  (`narrative_reason`) and what the text was built from (`narrative_basis`), and one server rule
  decides its Ask next (`follow_ups`)**: only the twelve possible pairs are accepted; the badge is
  one sentence for each field, and the list is shown as buttons, so the page infers neither; a
  suggestion is offered only if it changes the answer, and a vague question reuses the previous
  answer's or the empty page's examples. Why: the page guessed, so a fixed answer without
  results said "built from the results", and "Without heat?" could sit under a ranking without
  heat. Amended twice: the fields come from state (what the template built, an error's
  `unknown_hubs`, the engine's `years_from`), never from matching text, and one combined reason
  was split in two because it could not say both facts truly.
- **[D21](../specs/001-hub-weather-risk/spec.md#d21) and [D25](../specs/001-hub-weather-risk/spec.md#d25). The number guard.** A number in the model's text must match a tool output or
  the query after rounding. Numbers from the question do not count, and dates are whole tokens.
  Why: a planted "99" in a question got through when the question was a source.
- **[D36](../specs/001-hub-weather-risk/spec.md#d36). Refusals use fixed text.** The server attaches evidence to investment and forecast
  refusals, and mixed questions answer their in-scope part. Why: evidence every time, and no
  verdict wording can slip in.
- **[D37](../specs/001-hub-weather-risk/spec.md#d37). Verdict or forecast wording in model text is replaced** (scope check), except NWS names
  such as "forecast zone". Why: the number guard cannot see a verdict built on correct numbers.
- **[D38](../specs/001-hub-weather-risk/spec.md#d38). If every tool call was rejected, a fixed text lists the valid values.** Why: a model
  that failed to follow "put Seattle first" still wrote "Echo is now first".
- **[D41](../specs/001-hub-weather-risk/spec.md#d41). A refusal by xAI's own content policy is shown as a refusal, not an outage.** Why: in
  live run 1 the prompt-extraction question got HTTP 403, and the answer said the assistant was
  unavailable.
- **[D43](../specs/001-hub-weather-risk/spec.md#d43). Model text that quotes the system rules is replaced** (leak check). Why: otherwise only
  the provider's filter stopped extraction.
- **[D45](../specs/001-hub-weather-risk/spec.md#d45). A provider timeout is retried once per question**, and the retry is logged in the audit
  log and the eval. Why: there was about one xAI timeout per 100 live questions. Extended by
  D57 to a lost connection, 429 and 5xx, within a 60 s budget.
- **[D57](../specs/001-hub-weather-risk/spec.md#d57). A question gets at most 60 s of model
  time, with one recorded retry and no silent SDK retry.** Each request gets at most 30 s
  (amended from 40 s after a live hang held an answer 48.6 s), the retry runs only with 15 s
  left, and a spent budget ends in the template; the page stops waiting at 75 s. Both limits are
  `[llm].timeout_seconds` and `[llm].question_budget_seconds`, and config rejects values above
  30 s and 60 s instead of capping them silently (amended again). Why: the SDK's
  hidden retry plus D45 let one question wait 240 s (three recorded answers took 243 s), while
  the 751 clean recorded answers have a p95 of 13.7 s.

## Display, export, evaluation and documents

- **[D22](../specs/001-hub-weather-risk/spec.md#d22). UI column headers are the measure IDs written as words.** Why: a new config field would
  force a 33 MB snapshot rebuild for a display change.
- **[D33](../specs/001-hub-weather-risk/spec.md#d33). The CSV carries the coverage notes as extra columns on each row.** Why: a note that is
  not on its row is lost after the first filter.
- **[D40](../specs/001-hub-weather-risk/spec.md#d40). Every live eval run is saved in the repository.** Why: reviewers can read the real
  questions and answers, not only a table.
- **[D42](../specs/001-hub-weather-risk/spec.md#d42). A held-out live set is frozen before its first run.** Why: run 2's 100% came after fixes
  against the same questions.
- **[D46](../specs/001-hub-weather-risk/spec.md#d46). The design document stays short.** This index and the evaluation detail
  ([evals/README.md](../evals/README.md)) live next to it. Why: the brief asks for "a short
  design document", and reviewers read the summary and a few sections.
- **[D47](../specs/001-hub-weather-risk/spec.md#d47). The held-out set may be rerun on the same
  commit to compare models; every run is kept.** Why: the first grok-4.7 run predates D44 and D45,
  and the main set favours grok-4.7. The grok-4.3 comparison stays as recorded at `e8e41e6`; after
  D53 only grok-4.7 was rerun.
- **[D54](../specs/001-hub-weather-risk/spec.md#d54). An answer says each sentence once.** The
  excluded-hazard sentence ("Heat is not part of the winter ranking, so excluding it changes
  nothing.") is said in the narrative only, not also as a notice; the page does not print a
  notice the narrative already says (the newer-snapshot sentence); and the parameters show one
  line, "Excluded hazards: heat (not part of this ranking)", marking only hazards outside the
  ranking. Why: a demo review finding, not an eval result: the page showed the sentence twice,
  and the parameters line nearly a third time. Nothing the model sees changed (prompt, tool
  schemas, tool output, `holdout.toml`).
- **[D55](../specs/001-hub-weather-risk/spec.md#d55). The analyst page puts the answer first and
  stacks on phones; presentation only, nothing hidden or removed.** One card per question (answer, table, then parameters and
  sources), one question at a time, a summary strip, score bars, example questions, a box pinned
  at every width, decision numbers in plain words with small grey references (option B, page
  only), and under 640 px the ranking, explanation and comparison as one card per hub or
  measure, with New conversation as a "+". Why: Yuval's demo and browser reviews; nothing the
  model sees changed.

## Running it: environment, Docker and sign-in

- **[D60](../specs/001-hub-weather-risk/spec.md#d60). `config.version` covers only what affects
  the data and the scores**: both files without `[llm]` and `[limits]`, by content. Why: a
  timeout change would otherwise force a 33 MB snapshot rebuild; the snapshot's manifest was
  restamped instead, checked against the config at the commit that built it.
- **[D48](../specs/001-hub-weather-risk/spec.md#d48). Whatever changes between environments is an
  environment variable; the TOML keeps the method and is unchanged.** Why: a model or limit change
  per environment should not change `config.version` and force a snapshot rebuild.
- **[D49](../specs/001-hub-weather-risk/spec.md#d49). Invalid values and missing tokens stop the
  server; a missing xAI key only disables the assistant.** Why: reviewers may not have a key, and
  everything except `/v1/ask` works without one.
- **[D50](../specs/001-hub-weather-risk/spec.md#d50). The image holds the code and locked
  dependencies only, runs as a non-root user, and runs one server process.** Why: conversations
  and daily limits are in memory, and data, config and secrets stay outside the image.
- **[D51](../specs/001-hub-weather-risk/spec.md#d51). Docker Compose takes secrets from an env
  file, mounts the data and config read-only, keeps the audit log on a named volume and publishes
  on 127.0.0.1 only.** Why: data, config and secrets change without the code, and a demo with
  token sign-in should not be exposed by default.
- **[D52](../specs/001-hub-weather-risk/spec.md#d52). The analyst page signs in through a sign-in
  bar, tokens are visible ASCII only, and a 401 clears the token.** Why: a token with a
  non-ASCII character showed "The server could not be reached." and stayed stored until a new
  tab was opened.

## Follow-ups

- **Option A for decision wording ([D55](../specs/001-hub-weather-risk/spec.md#d55)): rewrite it
  at its source**, in `config/settings.toml` and the engine's notes ("Our decision D3 (reason)",
  "(decision D16)"), so the API and the CSV read like the page. Deferred because it changes
  `config.version`, which forces a snapshot rebuild (about 33 MB), and the model sees these
  strings, so both live sets would have to be rerun and the recorded figures in the documents
  updated.
