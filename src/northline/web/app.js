// Rendering for the analyst page. Pure functions from API results to HTML strings, so they can be
// tested without a browser (tests/contract/test_ui.py runs them in Node). Every figure shown
// here comes from the structured `results`; the narrative is shown as text only.
// Decisions D16, D18, D19: each hub shows its station and counties; not-ranked hubs are listed
// with their reason; "insufficient data" and "not applicable" are words, never 0.
(function (root) {
  "use strict";

  var STATUS = {
    insufficient_data: "insufficient data",
    not_applicable: "not applicable",
    no_events_recorded: "no events recorded",
  };

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // The value, then its coverage (n/m) in a smaller span so the value reads first (D55).
  function figureCell(f) {
    var cov = f.coverage ? ' <span class="cov">' + esc("(" + f.coverage.seasons_used + "/" + f.coverage.seasons_total + ")") + "</span>" : "";
    if (f.value === null || f.value === undefined) {
      return '<span class="status">' + esc(STATUS[f.status] || f.status) + "</span>" + cov;
    }
    var text = Number(f.value).toFixed(2);
    if (f.status === "no_events_recorded") text += "*";
    return '<span class="val">' + esc(text) + "</span>" + cov;
  }

  // The score with a bar under it. Scores run from 0 to 1 (a weighted average of 0-1 scaled
  // values), so the bar is the score itself, not stretched to the top hub; hidden from screen
  // readers, which read the number (D55).
  function scoreCell(score) {
    var pct = Math.max(0, Math.min(1, Number(score))) * 100;
    return '<div class="score">' + Number(score).toFixed(4) + '</div><div class="bar" aria-hidden="true"><span style="width:' +
      pct.toFixed(1) + '%"></span></div>';
  }

  // Short column name from the measure ID ("cold_days" -> "Cold days"); the full label from
  // config is shown on hover and in the parameters list (decision D22).
  function measureName(id) {
    var words = String(id).replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  // The ranking in words, as the narrative and template name it (template.ranking_name):
  // "winter", "all-hazards", or "hurricane only" for one hazard (D26).
  function rankingName(group) {
    if (group === "winter") return "winter";
    if (group === "all") return "all-hazards";
    return String(group).replace(/_/g, " ") + " only";
  }

  // Fix round, item 10 (option B, page only): server text names our decisions by number ("Our
  // decision D3 (...)", "(decision D16)"), which means nothing to a reader. The sentence says it in
  // words ("our choice, as ...") and each number moves to a small grey reference after it; the
  // title points to docs/decisions.md. A number used as a noun ("reported alongside D2") stays in
  // place as a reference. The API, the CSV export and the config keep the original text.
  function refHtml(id) {
    return '<span class="ref" title="Decision ' + id + ' in docs/decisions.md">' + id + "</span>";
  }

  function plainRefs(text) {
    var refs = [];
    function keep(ids) {
      (ids.match(/D\d+/g) || []).forEach(function (d) { if (refs.indexOf(d) === -1) refs.push(d); });
    }
    var t = String(text).replace(/\b[Oo]ur decisions? (D\d+(?:(?:, | and )D\d+)*)(?: \(([^)]*)\))?/g, function (_, ids, why) {
      keep(ids);
      if (!why) return "our choice";
      // a reason reads as "as ..."; a set of values (64 kt, 50 nmi, ...) stays in brackets
      return /^\d/.test(why) ? "our choice (" + why + ")" : "our choice, as " + why.replace(/; /g, " and ");
    }).replace(/ ?\((?:decisions? )?(D\d+(?:(?:, | and )D\d+)*)\)/g, function (_, ids) {
      keep(ids);
      return "";
    });
    var html = esc(t).replace(/\bD\d+\b/g, refHtml);
    if (!refs.length) return html;
    return html + (/[.!?]$/.test(t) ? " " : ". ") + refs.map(refHtml).join(" ");
  }

  // A Sources line leads with the measure's own rule in plain words, then where it comes from.
  function sourceLine(id, label, source) {
    var rule = label && /^[A-Z][a-z]/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label;
    return "<li>" + esc(measureName(id)) + (rule ? " (" + esc(rule) + ")" : "") + ": " + plainRefs(source) + "</li>";
  }

  function capitalize(text) {
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  // Fix round, item 12: equal weights are said once ("equal weights, 1/7 each (0.1429)"); unequal
  // weights keep their value after each measure. The explanation table keeps its Weight column.
  function weightsText(measures) {
    var w = measures.map(function (m) { return Number(m.weight); });
    var equal = w.every(function (x) { return Math.abs(x - w[0]) < 1e-9; });
    if (equal && measures.length > 1) {
      return "Measures: " + esc(measures.map(function (m) { return measureName(m.id); }).join(", ")) +
        " - equal weights, 1/" + measures.length + " each (" + w[0].toFixed(4) + ")";
    }
    return "Measures and weights: " + measures.map(function (m) {
      return esc(measureName(m.id)) + " (" + Number(m.weight).toFixed(4) + ")";
    }).join(", ");
  }

  function locationHtml(loc) {
    var html =
      '<div class="where">Station ' + esc(loc.station_id) + " " + esc(loc.station_name) +
      " (" + esc(loc.station_county) + "); storm events: " + esc(loc.event_county) + "</div>";
    if (loc.note) html += '<div class="note">' + plainRefs(loc.note) + "</div>";
    return html;
  }

  // A table in a labelled region that scrolls sideways on a narrow screen; tabindex lets the
  // keyboard scroll it (presentation only, D55).
  // A table scrolls sideways in its own box. Fix round, item 8: when it is wider than the box,
  // the right edge fades and a hint under it says so (the Denver Source column was cut off on a
  // phone with nothing to show it was there); the page sets the state with tableState.
  function tableWrap(label, table) {
    return '<div class="table-box"><div class="table-frame"><div class="table-wrap" role="region" aria-label="' + esc(label) +
      '" tabindex="0">' + table + '</div></div><p class="scroll-hint" aria-hidden="true">Scroll sideways for all columns</p></div>';
  }

  // Whether a table box overflows and whether it is scrolled to its right end (1 px of slack for
  // fractional widths).
  function tableState(scrollWidth, clientWidth, scrollLeft) {
    var overflows = scrollWidth > clientWidth + 1;
    return { overflows: overflows, atEnd: !overflows || scrollLeft + clientWidth >= scrollWidth - 1 };
  }

  function csvUrl(q) {
    var parts = [];
    if (q.region) parts.push("region=" + encodeURIComponent(q.region));
    (q.exclude_hazards || []).forEach(function (h) {
      parts.push("exclude=" + encodeURIComponent(h));
    });
    if (q.window && q.window !== "history") parts.push("window=" + encodeURIComponent(q.window));
    if (q.year !== null && q.year !== undefined) parts.push("year=" + encodeURIComponent(q.year));
    return "/v1/rankings/" + encodeURIComponent(q.hazard_group) + ".csv" + (parts.length ? "?" + parts.join("&") : "");
  }

  function renderRanking(r, changes) {
    var p = r.parameters_used;
    var measures = r.query.measures;
    var labels = {};
    p.measures.forEach(function (m) {
      labels[m.id] = m.label;
    });
    var windows = Object.keys(p.time_windows).map(function (k) {
      var w = p.time_windows[k];
      return esc(w.label) + " (" + (k === "winter" ? "winters" : "calendar years") + ")";
    });
    // Fix round, item 11: names, not ids; the hub names come from this result's own rows
    var hubNames = {};
    r.rows.concat(r.not_ranked).forEach(function (h) { hubNames[h.hub_id] = h.hub_name; });
    var params = '<div class="params"><h3>Parameters used</h3><ul>';
    params += "<li>Ranking: " + esc(capitalize(rankingName(p.ranking))) + "</li>";
    params += "<li>Region: " + esc(capitalize(p.region.name)) + ": " +
      esc(p.region.hubs.map(function (id) { return hubNames[id] || id; }).join(", ")) +
      (p.region.source ? " (source: " + plainRefs(p.region.source) + ")" : "") + "</li>";
    params += "<li>Window: " + windows.join("; ") + "</li>";
    params += "<li>" + weightsText(p.measures) + "</li>";
    // D54: one line; only a hazard that is not part of this ranking gets the mark, so the
    // parameters show the query without repeating the narrative's "changes nothing" sentence
    if (p.excluded_hazards.length) {
      var notInView = p.excluded_not_in_view || [];
      params += "<li>Excluded hazards: " + p.excluded_hazards.map(function (h) {
        return esc(h) + (notInView.indexOf(h) >= 0 ? " (not part of this ranking)" : "");
      }).join(", ") + "</li>";
    }
    params += "<li>Completeness rule (" + plainRefs(p.completeness_rule.source) + "): a season counts with at least " +
      Math.round(p.completeness_rule.min_day_share_per_season * 100) + "% of days; a hub needs at least " +
      Math.round(p.completeness_rule.min_season_share * 100) + "% of seasons</li>";
    params += "</ul></div>";

    // D55: the table first, then what it was computed with; nothing is hidden
    var html = '<section class="ranking">';
    html += '<div class="section-head"><h3>Ranking <span class="sub">' + esc(p.region.name) + "</span></h3>" +
      '<button type="button" class="csv" data-csv="' + esc(csvUrl(r.query)) + '">Download CSV</button></div>';

    // Fix round 2: under 640 px the same table stacks into one card per hub (CSS); data-label
    // names each figure there, and the explicit roles keep the table semantics for screen readers.
    var table = '<table class="rank-table" role="table"><thead role="rowgroup"><tr role="row">' +
      '<th role="columnheader">#</th><th role="columnheader">Hub</th><th role="columnheader">Score</th>';
    measures.forEach(function (m) {
      table += '<th role="columnheader" title="' + esc(labels[m] || m) + '">' + esc(measureName(m)) + "</th>";
    });
    table += '<th role="columnheader">Notes</th></tr></thead><tbody role="rowgroup">';
    var moved = {};
    (changes || []).forEach(function (c) { moved[c.hub_id] = c; });
    r.rows.forEach(function (row) {
      var mv = moved[row.hub_id];
      table += '<tr data-hub="' + esc(row.hub_id) + '"' + (mv ? ' class="moved"' : "") + ' role="row"><td role="cell" class="rank-cell"><span class="rank' +
        (row.rank === 1 ? " first" : "") + '">' + row.rank + "</span>" +
        (mv ? ' <span class="was">(was ' + (mv.before === null ? "not ranked" : mv.before) + ")</span>" : "") +
        '</td><td role="cell" class="hub-cell"><span class="hub">' + esc(row.hub_name) + "</span>" +
        locationHtml(row.location) + '</td><td role="cell" class="score-cell" data-label="Score">' + scoreCell(row.score) + "</td>";
      row.figures.forEach(function (f) {
        table += '<td role="cell" class="fig" data-label="' + esc(measureName(f.measure_id)) + '">' + figureCell(f) + "</td>";
      });
      var notes = row.tied_with.length ? "tied with " + row.tied_with.join(", ") : "";
      table += '<td role="cell" class="notes">' + esc(notes) + gapsNotes(row.figures) + "</td></tr>";
    });
    table += "</tbody></table>";
    html += tableWrap("Ranking table", table);
    html += '<p class="footnote">* no events recorded in the window; a missing event report cannot be detected. ' +
      "(n/m) = seasons meeting the completeness rule / seasons in the window.</p>";

    if (r.not_ranked.length) {
      html += '<div class="not-ranked"><h3>Not ranked</h3><p>A hub is ranked only when every measure has ' +
        "sufficient data; missing data is never read as 0.</p><ul>";
      r.not_ranked.forEach(function (nr) {
        html += '<li data-hub="' + esc(nr.hub_id) + '"><strong>' + esc(nr.hub_name) + "</strong>: not ranked - " +
          esc(nr.reason) + ". Figures: " + nr.figures.map(function (f) {
            return esc(measureName(f.measure_id)) + " " + figureCell(f);
          }).join("; ") + gapsNotes(nr.figures) + locationHtml(nr.location) + "</li>";
      });
      html += "</ul></div>";
    }

    html += '<div class="secondary"><div class="details">' + params + '<div class="sources"><h3>Sources</h3><ul>';
    p.measures.forEach(function (m) {
      html += sourceLine(m.id, m.label, m.source);
    });
    html += "</ul></div></div>";
    html += '<div class="provenance"><p class="asof">Data as of ' + esc(r.data_as_of) + ", snapshot " + esc(r.snapshot_id) +
      ", config " + esc(r.config_version) + "</p>";
    html += '<p class="method">' + plainRefs(r.method) + "</p></div></div>";
    html += "</section>";
    return html;
  }

  function scaledText(side) {
    if (side.scaled === null || side.scaled === undefined) return "-";
    return side.scaled === "not_applicable" ? '<span class="status">not applicable</span>' : Number(side.scaled).toFixed(4);
  }

  function positionText(p) {
    if (p.status === "ranked") return "rank " + p.rank + " of " + p.ranked_count + ", score " + Number(p.score).toFixed(4);
    return "not ranked - " + esc(p.not_ranked_reason);
  }

  // Explanation (US2, decisions D18 and D19): each measure for both hubs side by side, with the
  // weight, scaled value and contribution; a not-ranked hub shows its reason, never a position.
  function renderExplanation(e) {
    var p = e.parameters_used;
    var hubs = [e.hub_a].concat(e.hub_b ? [e.hub_b] : []);
    var windows = Object.keys(p.time_windows).map(function (k) {
      return esc(p.time_windows[k].label) + " (" + (k === "winter" ? "winters" : "calendar years") + ")";
    });
    var html = '<section class="explanation">';
    html += "<h3>Explaining the " + esc(rankingName(p.ranking)) + " ranking for " + esc(p.region.name) + "</h3>";
    html += '<p class="params">Window: ' + windows.join("; ") +
      (p.excluded_hazards.length ? "; excluded hazards: " + esc(p.excluded_hazards.join(", ")) : "") + "</p>";
    html += '<p class="statement">' + esc(e.statement) + "</p>";
    html += "<ul>" + hubs.map(function (h) {
      return '<li data-hub="' + esc(h.hub_id) + '"><strong>' + esc(h.hub_name) + "</strong>: " + positionText(h) +
        locationHtml(h.location) + "</li>";
    }).join("") + "</ul>";
    // Fix round 2: under 640 px the same table stacks into one card per measure (CSS); data-label
    // names each value there (with the hub's name when it belongs to one hub), and the explicit
    // roles keep the table semantics for screen readers.
    var table = '<table class="explain-table" role="table"><thead role="rowgroup"><tr role="row">' +
      '<th role="columnheader">Measure</th><th role="columnheader">Weight</th>';
    hubs.forEach(function (h) {
      table += '<th role="columnheader">' + esc(h.hub_name) + '</th><th role="columnheader">Scaled</th><th role="columnheader">Contribution</th>';
    });
    if (e.hub_b) table += '<th role="columnheader">Difference</th>';
    table += '</tr></thead><tbody role="rowgroup">';
    e.measures.forEach(function (m) {
      var sides = [m.hub_a].concat(m.hub_b ? [m.hub_b] : []);
      table += '<tr data-measure="' + esc(m.measure_id) + '" role="row"><td role="cell" class="measure" title="' + esc(m.label) + '">' +
        esc(measureName(m.measure_id)) + '</td><td role="cell" data-label="Weight">' + Number(m.weight).toFixed(4) + "</td>";
      sides.forEach(function (s, i) {
        var hub = esc(hubs[i].hub_name);
        table += '<td role="cell" data-label="' + hub + '">' + figureCell(s.figure) + '</td><td role="cell" data-label="' + hub + ' scaled">' +
          scaledText(s) + '</td><td role="cell" data-label="' + hub + ' contribution">' +
          (s.contribution === null || s.contribution === undefined ? "-" : Number(s.contribution).toFixed(4)) + "</td>";
      });
      if (e.hub_b) {
        table += '<td role="cell" data-label="Difference">' +
          (m.difference === null ? "-" : (m.difference > 0 ? "+" : "") + Number(m.difference).toFixed(4)) + "</td>";
      }
      table += "</tr>";
    });
    html += tableWrap("Explanation table", table + "</tbody></table>");
    html += changeNotes(e.measures.reduce(function (all, m) {
      return all.concat([m.hub_a.figure]).concat(m.hub_b ? [m.hub_b.figure] : []);
    }, []));
    if (e.tie_break) html += '<p class="tie">' + esc(e.tie_break) + "</p>";
    html += '<div class="secondary"><div class="details"><div class="sources"><h3>Sources</h3><ul>';
    e.measures.forEach(function (m) {
      html += sourceLine(m.measure_id, m.label, m.source);
    });
    html += '</ul></div></div><div class="provenance"><p class="asof">Data as of ' + esc(e.data_as_of) + ", snapshot " + esc(e.snapshot_id) +
      ", config " + esc(e.config_version) + "</p>";
    html += '<p class="method">' + plainRefs(e.method) + "</p></div></div></section>";
    return html;
  }

  function coverageText(f) {
    var c = f.coverage;
    if (!c) return "";
    var text = c.valid_days !== null && c.valid_days !== undefined
      ? c.valid_days + " of " + c.expected_days + " days with data, " + c.missing_days + " missing"
      : (c.years_from === "hurdat2" ? "HURDAT2 covers " : "Storm Events loaded for ") +  // the engine says which, D59
        c.years_loaded + " of " + c.years_expected + " years";
    if (f.period.seasons > 1) text += "; " + c.seasons_used + "/" + c.seasons_total + " seasons";
    var b = f.source.backup_station;
    if (b) text += "; " + b.days_filled + " blank days filled from " + b.station_id + " " + b.station_name + " (" + b.distance_km + " km)";
    return esc(text) + gapsHtml(c.office_gaps) + changeNotes([f]);
  }

  // D65: a known change in how the source reported this hub's records of this measure (config
  // reporting_changes), on every card that shows the figure; once per card, whatever the rows.
  function changeNotes(figures) {
    var seen = {};
    return figures.map(function (f) {
      var rc = f && f.reporting_change;
      if (!rc || seen[rc.note]) return "";
      seen[rc.note] = true;
      return '<div class="note reporting-change" data-since="' + esc(rc.start_year) + '">Reporting change: ' + esc(rc.note) + "</div>";
    }).join("");
  }

  // D53: one short line per figure whose NWS office has months with no records, for the ranking
  // table, naming the measure, the office and N of M months.
  function gapsNotes(figures) {
    return figures.map(function (f) {
      var g = f.coverage && f.coverage.office_gaps;
      if (!g || !g.months || !g.months.length) return "";
      return '<div class="note office-gaps" data-wfo="' + esc(g.wfo) + '">' + esc(measureName(f.measure_id)) +
        ": NWS office " + esc(g.wfo) + " has no records in " + g.months.length + " of " + g.months_in_window +
        " months; a 0 there is not confirmed</div>";
    }).join("") + changeNotes(figures);
  }

  // D31: months with no Storm Events records at all from the hub's NWS office. Fix round, item 7:
  // the summary stays visible (FR-012); the month list with usual counts (D35) is one click away.
  function gapsHtml(g) {
    if (!g || !g.months || !g.months.length) return "";
    var n = g.months.length;
    return '<div class="note office-gaps" data-wfo="' + esc(g.wfo) + '">NWS office ' + esc(g.wfo) + " has no records in " +
      n + " of " + g.months_in_window + " months; missing or quiet, so a 0 there is not confirmed." +
      '<details class="gap-months"><summary>Show the ' + (n === 1 ? "month" : n + " months") + "</summary>" +
      esc(g.months.map(function (m) {
        var u = g.usual_records && g.usual_records[m];
        return u === undefined ? m : m + " (usually " + u + ")";
      }).join(", ")) + ". The usual count for that calendar month is context, not proof.</details></div>";
  }

  // What a count was made from: the hurricane hits by name, or the Storm Events record IDs (FR-037).
  function evidenceHtml(f) {
    var src = f.source;
    if (src.storms && src.storms.length) {
      return '<div class="evidence">Hits: ' + src.storms.map(function (st) {
        return esc(st.name + " (" + st.hit_date + ", " + st.storm_id + ")");
      }).join(", ") + "</div>";
    }
    if (src.record_ids && src.record_ids.length) {
      return '<details class="evidence"><summary>' + src.record_ids.length + " Storm Events record" +
        (src.record_ids.length === 1 ? "" : "s") + "</summary>" + esc(src.record_ids.join(", ")) + "</details>";
    }
    return "";
  }

  function sourceText(f) {
    return esc(f.source.dataset + (f.source.station_id ? ", station " + f.source.station_id : "") +
      (f.source.area ? ", " + f.source.area : "") + (f.source.reason ? ": " + f.source.reason : ""));
  }

  // Comparison (US4): figures side by side, not a ranking; not applicable is a word, never 0.
  function renderComparison(c) {
    var names = {};
    c.hubs.forEach(function (h) { names[h.hub_id] = h.hub_name; });
    var html = '<section class="comparison"><h3>' + esc(c.hubs.map(function (h) { return h.hub_name; }).join(" vs ")) +
      "</h3><p>Not a ranking: each hub's own figure, nothing scaled or weighted.</p><ul>";
    c.hubs.forEach(function (h) {
      html += '<li data-hub="' + esc(h.hub_id) + '"><strong>' + esc(h.hub_name) + "</strong>" + locationHtml(h.location) + "</li>";
    });
    html += "</ul>";
    // Fix round 2, item 2: on a phone the same table stacks (CSS): one block per measure, one
    // labelled block per hub with all its provenance. data-label names each cell there; the
    // explicit roles keep table semantics for screen readers when the cells are blocks.
    var table = '<table class="compare-table" role="table"><thead role="rowgroup"><tr role="row">' +
      '<th role="columnheader">Measure</th><th role="columnheader">Window</th>';
    c.hubs.forEach(function (h) { table += '<th role="columnheader">' + esc(h.hub_name) + "</th>"; });
    table += '<th role="columnheader">Highest</th></tr></thead><tbody role="rowgroup">';
    c.measures.forEach(function (m) {
      table += '<tr data-measure="' + esc(m.measure_id) + '" role="row"><th role="rowheader" scope="row" class="measure" title="' +
        esc(m.label) + '">' + esc(measureName(m.measure_id)) + '</th><td role="cell" class="window" data-label="Window">' +
        esc(m.figures[0].period.description) + "</td>";
      m.figures.forEach(function (f) {
        table += '<td data-hub="' + esc(f.hub_id) + '" role="cell" class="hub-cell" data-label="' + esc(names[f.hub_id] || f.hub_id) + '">' +
          figureCell(f) + " " + esc(f.value === null ? "" : f.unit) +
          '<div class="coverage">' + coverageText(f) + "</div>" + evidenceHtml(f) + "</td>";
      });
      table += '<td role="cell" class="highest" data-label="Highest">' +
        esc(m.highest.map(function (h) { return names[h]; }).join(", ") || "-") + "</td></tr>";
    });
    html += tableWrap("Comparison table", table + "</tbody></table>") + '<div class="secondary"><div class="details"><div class="sources"><h3>Sources</h3><ul>';
    c.measures.forEach(function (m) {
      html += sourceLine(m.measure_id, m.label, m.source);
    });
    html += '</ul></div></div><div class="provenance"><p class="asof">Data as of ' + esc(c.data_as_of) + ", snapshot " + esc(c.snapshot_id) +
      ", config " + esc(c.config_version) + "</p>";
    html += '<p class="method">' + plainRefs(c.method) + "</p></div></div></section>";
    return html;
  }

  function money(v) {
    if (v === null || v === undefined) return '<span class="status">not reported</span>';
    var whole = Math.round(v) === v;
    return esc("$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2 }));
  }

  var DAMAGE_STATUS = {
    no_matching_records: "no matching records",
    not_applicable: "not applicable",
    insufficient_data: "insufficient data (the station's days are unknown)",
  };

  // What changed between two snapshots (US7, D39): both snapshots with their data-as-of dates,
  // then one row per changed figure or ranking position.
  function renderChanges(c) {
    function v(x) { return x.value === null ? (STATUS[x.status] || x.status.replace(/_/g, " ")) : x.value.toFixed(2); }
    function r(n) { return n === null ? "not ranked" : String(n); }
    var html = '<section class="changes"><h3>Changes since the previous snapshot</h3><p>From ' +
      esc(c.from_snapshot.snapshot_id + " (data as of " + c.from_snapshot.data_as_of + ") to " +
      c.to_snapshot.snapshot_id + " (data as of " + c.to_snapshot.data_as_of + ")") + "</p>";
    if (!c.hubs.length) {
      html += "<p>No figure or ranking position changed.</p>";
    } else {
      var table = '<table class="changes-table"><thead><tr><th>Hub</th><th>What</th><th>Old</th><th>New</th><th>Window</th></tr></thead><tbody>';
      c.hubs.forEach(function (h) {
        h.figures.forEach(function (f) {
          table += '<tr data-hub="' + esc(h.hub_id) + '"><td>' + esc(h.hub_name) + "</td><td>" + esc(f.label) + "</td><td>" +
            esc(v(f.old)) + "</td><td>" + esc(v(f.new)) + "</td><td>" + esc(f.window) + "</td></tr>";
        });
        h.ranks.forEach(function (x) {
          table += '<tr data-hub="' + esc(h.hub_id) + '"><td>' + esc(h.hub_name) + "</td><td>" +
            esc((x.ranking === "all" ? "All-hazards" : "Winter") + " rank") + "</td><td>" + esc(r(x.old_rank)) +
            "</td><td>" + esc(r(x.new_rank)) + "</td><td></td></tr>";
        });
      });
      html += tableWrap("Changes table", table + "</tbody></table>");
    }
    html += '<p class="note">' + esc(c.note) + "</p></section>";
    return html;
  }

  // Reported damage (FR-011, D11 to D15): its own panel with the configured label, never next
  // to a score; blanks are "not reported", never $0; every amount lists its event IDs.
  function renderDamage(d) {
    var html = '<section class="damage"><h3>Reported damage</h3><p class="label">' + esc(d.label) + "</p>";
    d.reports.forEach(function (r) {
      html += '<div class="damage-block" data-hub="' + esc(r.hub_id) + '" data-measure="' + esc(r.measure_id) + '">' +
        "<h4>" + esc(r.hub_name + ": " + measureName(r.measure_id)) + "</h4><p>" + esc(r.period.description) + "</p>";
      if (r.status !== "ok") {
        html += '<p><span class="status">' + esc(DAMAGE_STATUS[r.status] || r.status) + "</span></p>";
      } else {
        html += "<p>Property " + money(r.property.reported_total_usd) + " (" + r.property.events_reported + " of " +
          r.events_matched + " records with an amount); crops " + money(r.crops.reported_total_usd) + "</p>";
        var table = '<table class="damage-table"><thead><tr><th>Event ID</th><th>Date</th><th>Type</th><th>Area</th>' +
          "<th>Property</th><th>Crops</th><th>Matched to</th></tr></thead><tbody>";
        r.events.forEach(function (e) {
          var matched = e.storm_id ? e.storm_name + " (" + e.storm_id + ", hit " + e.hit_date + ")" : (e.matched_day ? "station day " + e.matched_day : "");
          if (e.flags && e.flags.length) matched += " [" + e.flags.join(", ") + "]";
          table += '<tr data-event="' + e.event_id + '"><td>' + e.event_id + "</td><td>" + esc(e.date) + "</td><td>" +
            esc(e.event_type) + "</td><td>" + esc(e.area) + "</td><td>" + money(e.property_usd) + "</td><td>" +
            money(e.crops_usd) + "</td><td>" + esc(matched) + "</td></tr>";
        });
        html += tableWrap("Damage records", table + "</tbody></table>");
      }
      if (r.storms && r.storms.length) {
        html += "<p>Storms counted as hits: " + r.storms.map(function (s) {
          return esc(s.name + " " + s.hit_date + " (" + s.events_matched + " records" +
            (s.hit_month_without_office_records ? "; no office records that month" : "") + ")");
        }).join(", ") + "</p>";
      }
      var nr = r.records_not_included;
      html += '<p class="meta">Records not included: ' + nr.count + (nr.count ? " (" + Object.keys(nr.reasons).map(function (k) {
        return esc(k.replace(/_/g, " ") + " " + nr.reasons[k]);
      }).join(", ") + ")" : "") + "</p>";
      if (r.note) html += '<p class="note">' + plainRefs(r.note) + "</p>";
      if (r.coverage_note) html += '<p class="note coverage-note">' + plainRefs(r.coverage_note) + "</p>";
      html += locationHtml(r.location) + "</div>";
    });
    html += '<p class="asof">Source: NOAA Storm Events; data as of ' + esc(d.data_as_of) + ", snapshot " +
      esc(d.snapshot_id) + ", config " + esc(d.config_version) + "</p></section>";
    return html;
  }

  // Lookup (US3): one hub's figures for one window, with the exact dates, coverage (missing days
  // are shown, never counted as 0) and the other windows that can be asked for.
  function renderFigures(lk) {
    var html = '<section class="figures"><h3>' + esc(lk.hub_name) + "</h3>" + locationHtml(lk.location);
    var table = '<table class="figures-table"><thead><tr><th>Measure</th><th>Value</th><th>Window</th><th>Coverage</th>' +
      "<th>Source</th></tr></thead><tbody>";
    lk.figures.forEach(function (f) {
      var value = f.value === null || f.value === undefined
        ? '<span class="status">' + esc(STATUS[f.status] || f.status) + "</span>"
        : esc(Number(f.value).toFixed(2) + " " + f.unit + (f.status === "no_events_recorded" ? "*" : ""));
      table += '<tr data-measure="' + esc(f.measure_id) + '"><td title="' + esc(f.definition.label) + '">' +
        esc(measureName(f.measure_id)) + "</td><td>" + value + "</td><td>" + esc(f.period.description) + "</td><td>" +
        coverageText(f) + "</td><td>" + sourceText(f) + evidenceHtml(f) + "</td></tr>";
    });
    html += tableWrap("Figures table", table + "</tbody></table>");
    if (lk.alternatives.length) {
      html += '<p class="alternatives">Also available: ' + lk.alternatives.map(function (o) {
        return esc(o.description);
      }).join("; ") + "</p>";
    }
    html += '<p class="asof">Data as of ' + esc(lk.data_as_of) + ", snapshot " + esc(lk.snapshot_id) +
      ", config " + esc(lk.config_version) + "</p></section>";
    return html;
  }

  var PARAM_NAMES = {
    tool: "question type", group: "ranking", region: "region", exclude_hazards: "excluded hazards",
    window: "time window", year: "year", hub_id: "hub", other_hub_id: "second hub", hub_ids: "hubs",
    measures: "measures", hazards: "hazards",
  };

  // D55: four facts from the answer's main ranking, before the text: rank 1 with its score (and
  // any tie), how many hubs are ranked, the window and the data-as-of date. Nothing computed here.
  function summaryStrip(r) {
    var names = {};
    r.rows.concat(r.not_ranked).forEach(function (h) { names[h.hub_id] = h.hub_name; });
    var first = r.rows[0];
    var top = first
      ? esc(first.hub_name) + '<span class="tile-sub">' + Number(first.score).toFixed(4) +
        (first.tied_with.length ? ", tied with " + esc(first.tied_with.map(function (id) { return names[id] || id; }).join(", ")) : "") + "</span>"
      : "No hub ranked";
    var p = r.parameters_used;
    var windows = Object.keys(p.time_windows).map(function (k) {
      // each window on its own line (block), so two windows never run together on a phone
      return '<span class="win">' + esc(p.time_windows[k].label) + '<span class="tile-sub">' +
        (k === "winter" ? "winters" : "calendar years") + "</span></span>";
    }).join("");
    var tiles = [
      ["Rank 1", top],
      ["Hubs ranked", r.rows.length + " of " + (r.rows.length + r.not_ranked.length)],
      ["Window", windows],
      ["Data as of", esc(r.data_as_of)],
    ];
    return '<dl class="summary">' + tiles.map(function (t) {
      return '<div class="tile"><dt>' + t[0] + "</dt><dd>" + t[1] + "</dd></div>";
    }).join("") + "</dl>";
  }

  // Fix round: what "Copy answer" copies: the answer text as shown, then its data-as-of line, so a
  // pasted answer still says how current it is.
  function copyText(a) {
    return a.narrative + "\n\nData as of " + a.data_as_of + ", snapshot " + a.snapshot_id;
  }

  // D59 (amended): the API states two facts about each answer's text: why it is this text
  // (narrative_reason) and what it was built from (narrative_basis). The badge is one sentence for
  // each, so every pair the server can send reads true without listing pairs; the page infers
  // nothing. The "model" basis says what the number guard did (D21, D25): each number in the text
  // is found in the results; it does not claim more than that.
  var REASON_TEXT = {
    model: "",
    guard_replaced: "The model's text was not used",  // the check that failed is added in sourceBadge
    provider_failed: "The model gave no usable answer (a provider error, the time limit or no text).",
    vague_question: "This question had nothing to look up, so the model was not asked.",
    no_tool: "The model did not look anything up.",
    tool_rejected: "Every lookup the model asked for was rejected.",
    refused: "This question is outside what the assistant answers.",
  };
  var BASIS_TEXT = {
    model: "",  // the number guard's sentence, from the guard fields in sourceBadge
    results: "The text was written by fixed rules from the results.",
    lookup_message: "The text is the lookup's own message; there are no results to show.",
    nothing: "The text is a fixed reply; there are no results to show.",
  };

  function sourceBadge(a) {
    var g = a.guard || {};
    var reason = REASON_TEXT[a.narrative_reason] || "";
    if (a.narrative_reason === "guard_replaced") {
      // guard check results are a defined contract: "passed", or "failed: ..." (contracts/api.md)
      var why = " (it named a number not found in the results).";
      if (g.leak_check && g.leak_check.indexOf("failed") === 0) why = " (it repeated its instructions).";
      else if (g.scope_check && g.scope_check.indexOf("failed") === 0) why = " (it read like an investment verdict or a forecast).";
      else if (g.followup_check && g.followup_check.indexOf("failed") === 0) why = " (it claimed a change the query does not contain).";
      reason += why;
    }
    var basis = BASIS_TEXT[a.narrative_basis] || "";
    if (a.narrative_basis === "model") {
      var n = g.numbers_checked;
      basis = n ? n + " number" + (n === 1 ? "" : "s") + " in this text, each found in the results" : "Written by the model; no numbers to check";
    }
    return [reason, basis].filter(Boolean).join(" ");
  }

  function renderAnswer(a) {
    var html = '<article class="answer">';
    var main = (a.results || []).filter(function (x) { return x.kind === "ranking"; })[0];
    if (main) html += summaryStrip(main.data);
    html += '<div class="narrative">' + a.narrative.split(/\n+/).map(function (p) {
      return "<p>" + esc(p) + "</p>";
    }).join("") + "</div>";
    html += '<p class="meta source-note' + (a.narrative_basis === "model" ? " trust" : "") + '">' + esc(sourceBadge(a)) + "</p>";
    // the page attaches copyText(a) to the button, so the text is not repeated in the markup
    html += '<button type="button" class="copy">Copy answer</button>';
    // D54, D59 amended: the server puts every notice in the narrative by construction, so the page
    // prints none separately and never searches the text for one
    // D32 as amended (fix round): the line compares two answers of the same kind; after a
    // different question type (a lookup after a ranking) every parameter differs, so it is noise
    if (a.changed && a.changed.length && a.changed.indexOf("tool") === -1) {
      html += '<p class="meta changed">Changed from the previous answer: ' + esc(a.changed.map(function (k) {
        return PARAM_NAMES[k] || k;
      }).join(", ")) + "</p>";
    }
    if (a.rank_changes && a.rank_changes.length) {
      html += '<p class="meta rank-changes">Positions changed: ' + a.rank_changes.map(function (c) {
        return esc(c.hub_name + " " + (c.before === null ? "not ranked" : c.before) + " to " + (c.after === null ? "not ranked" : c.after));
      }).join("; ") + "</p>";
    }
    if (a.evidence_attached) {
      html += '<p class="meta evidence-note">Recorded figures attached as evidence; they are history, not a verdict or a forecast.</p>';
    }
    (a.results || []).forEach(function (res, i) {
      if (res.kind === "ranking") html += renderRanking(res.data, i === 0 ? a.rank_changes : null);
      if (res.kind === "explanation") html += renderExplanation(res.data);
      if (res.kind === "figures") html += renderFigures(res.data);
      if (res.kind === "comparison") html += renderComparison(res.data);
      if (res.kind === "damage") html += renderDamage(res.data);
      if (res.kind === "changes") html += renderChanges(res.data);
    });
    var next = followUps(a);
    if (next.length) {
      html += '<div class="followups" role="group" aria-label="Suggested follow-ups"><span class="followups-label">Ask next</span>' +
        '<div class="chips">' + chipsHtml(next) + "</div></div>";
    }
    html += "</article>";
    return html;
  }

  // ---- Sign-in and requests (D52) -------------------------------------------------------
  // `createSession({ fetch, storage })` holds the token (in sessionStorage on the page) and
  // sends the page's requests: GET /v1/meta to check a token, /v1/ask and the CSV export. A
  // token counts as signed in only after the server accepted it in this page view: at sign-in,
  // or when the page loads with a stored token. Every request outcome is one of:
  //   ok           the response, ready to use
  //   signin       no accepted token: nothing was sent, the sign-in bar should open
  //   unauthorized a 401: the stored token was cleared, the sign-in bar should open
  //   error        any other non-200 status, with the server's message when it sent one
  //   network      the request or its response failed in transit
  //   timeout      an ask got no answer within ASK_TIMEOUT_MS and the page stopped waiting (D57)
  // Only `network` says the server could not be reached.

  var TOKEN_KEY = "northline-token";
  var MESSAGES = {
    signin: "Sign in with your token first.",
    invalidToken: "Invalid sign-in token. Please enter it again.",
    badCharacters: "The token can contain only English letters, digits and symbols, with no spaces. Check your keyboard layout.",
    network: "The server could not be reached.",
    signinNetwork: "The server could not be reached. Try signing in again.",
    unreadable: "The server returned an answer that could not be read.",
    slow: "Taking longer than usual...",
    timeout: "No answer after 75 seconds, so the page stopped waiting. Please try again.",
  };

  // D57: the server gives the model at most 60 s per question and then answers by fixed rules,
  // so the page waits 75 s (60 s plus the tools and the network) before it stops waiting; after
  // 15 s (above the recorded p95 of 13.7 s) the pending line says it is taking longer.
  var SLOW_AFTER_MS = 15000;
  var ASK_TIMEOUT_MS = 75000;

  // Visible ASCII only: the same rule as NORTHLINE_TOKENS at startup. A character above U+00FF
  // makes fetch throw before sending, and anything else non-ASCII cannot match a token anyway.
  function tokenProblem(token) {
    if (!token) return MESSAGES.signin;
    return /^[\x21-\x7e]+$/.test(token) ? null : MESSAGES.badCharacters;
  }

  function errorOutcome(status, contentType, text) {
    if (status === 401) return { kind: "unauthorized", status: status, message: MESSAGES.invalidToken };
    var body = null;
    if ((contentType || "").indexOf("application/json") === 0) {
      try { body = JSON.parse(text); } catch (e) { body = null; }
    }
    var message = body && typeof body.error === "string" && body.error
      ? body.error
      : "The server returned an error (HTTP " + status + ").";
    return { kind: "error", status: status, message: message };
  }

  // Where the page shows an Ask or CSV outcome's message, exactly once: sign-in problems in the
  // sign-in bar, everything else under the question.
  function messagePlace(kind) {
    return kind === "unauthorized" || kind === "signin" ? "bar" : "log";
  }

  // The sign-in bar for a session state ("signed-in", "unchecked": a stored token the server
  // has not accepted yet, "signed-out"), or while a check runs. "Signed in." only when accepted.
  function barView(state, checking) {
    if (checking) return { status: "Checking...", field: false, signIn: false, change: false, retry: false };
    if (state === "signed-in") return { status: "Signed in.", field: false, signIn: false, change: true, retry: false };
    return { status: "Not signed in.", field: true, signIn: true, change: false, retry: state === "unchecked" };
  }

  function createSession(deps) {
    var accepted = false;  // the stored token was accepted by the server in this page view
    function token() { return deps.storage.getItem(TOKEN_KEY); }
    function signOut() {
      accepted = false;
      deps.storage.removeItem(TOKEN_KEY);
    }
    function network() { return { kind: "network", message: MESSAGES.network }; }

    // Send with token `t`; a 401 clears the stored token only when `t` is the stored one.
    // `read(resp)` turns a 200 response into its outcome.
    function send(t, url, init, read) {
      var headers = Object.assign({}, init.headers || {}, { Authorization: "Bearer " + t });
      return deps.fetch(url, Object.assign({}, init, { headers: headers })).then(function (resp) {
        if (resp.status !== 200) {
          return resp.text().then(function (text) {
            var out = errorOutcome(resp.status, resp.headers.get("Content-Type"), text);
            if (out.kind === "unauthorized" && t === token()) signOut();
            return out;
          }, network);
        }
        return read(resp).then(null, network);
      }, network);
    }

    function readOk(resp) {
      return resp.text().then(function () { return { kind: "ok", status: 200 }; });
    }

    // A request that needs an accepted token.
    function authorized(url, init, read) {
      if (!accepted) return Promise.resolve({ kind: "signin", message: MESSAGES.signin });
      return send(token(), url, init, read);
    }

    // Check a token with GET /v1/meta (read-only, not audited, not counted in the daily limit).
    function verify(t) {
      return send(t, "/v1/meta", { method: "GET" }, readOk).then(function (r) {
        if (r.kind === "network") return { kind: "network", message: MESSAGES.signinNetwork };
        return r;
      });
    }

    return {
      state: function () {
        if (accepted) return "signed-in";
        return token() && !tokenProblem(token()) ? "unchecked" : "signed-out";
      },
      // On page load and on Retry: check the stored token. A 401 clears it; a network failure
      // or another error keeps it unchecked, never signed in.
      check: function () {
        var t = token();
        var problem = tokenProblem(t);
        if (problem) {
          if (t) signOut();  // a stored token that breaks the rule is never sent
          return Promise.resolve({ kind: "signin", message: t ? problem : null });
        }
        return verify(t).then(function (r) {
          accepted = r.kind === "ok";
          return r;
        });
      },
      // Store the token only after the server accepted it.
      signIn: function (raw) {
        var t = (raw || "").trim();
        var problem = tokenProblem(t);
        if (problem) return Promise.resolve({ kind: "signin", message: problem });
        return verify(t).then(function (r) {
          if (r.kind === "ok") {
            deps.storage.setItem(TOKEN_KEY, t);
            accepted = true;
          }
          return r;
        });
      },
      signOut: signOut,
      ask: function (question, conversationId) {
        var Abort = deps.AbortController || (typeof AbortController !== "undefined" ? AbortController : null);
        var later = deps.setTimeout || setTimeout, cancel = deps.clearTimeout || clearTimeout;
        var ctrl = Abort ? new Abort() : null;
        var timer = ctrl ? later(function () { ctrl.abort(); }, ASK_TIMEOUT_MS) : null;
        return authorized("/v1/ask", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: question, conversation_id: conversationId }),
          signal: ctrl ? ctrl.signal : undefined,
        }, function (resp) {
          return resp.text().then(function (text) {
            try {
              return { kind: "ok", status: 200, body: JSON.parse(text) };
            } catch (e) {
              return { kind: "error", status: 200, message: MESSAGES.unreadable };
            }
          });
        }).then(function (r) {
          if (timer !== null) cancel(timer);
          if (r.kind === "network" && ctrl && ctrl.signal.aborted) return { kind: "timeout", message: MESSAGES.timeout };
          return r;
        });
      },
      csv: function (url) {
        return authorized(url, { method: "GET" }, function (resp) {
          var name = (resp.headers.get("Content-Disposition") || "").split("filename=")[1] || "ranking.csv";
          return resp.blob().then(function (blob) {
            return { kind: "ok", status: 200, blob: blob, name: name.replace(/"/g, "") };
          });
        });
      },
    };
  }

  // One question at a time (D55): while /v1/ask runs, `run` ignores another start, so a double
  // click or a second Enter cannot send the question twice or race the conversation ID.
  // `onChange(busy)` lets the page disable Ask and New conversation; any outcome releases it.
  function createAskLock(onChange) {
    var busy = false;
    function set(b) {
      busy = b;
      if (onChange) onChange(b);
    }
    return {
      busy: function () { return busy; },
      run: function (start) {
        if (busy) return null;
        set(true);
        return Promise.resolve().then(start).then(function (r) {
          set(false);
          return r;
        }, function (e) {
          set(false);
          throw e;
        });
      },
    };
  }

  // ---- Question chips (D55) ------------------------------------------------------------
  // A chip puts its question in the box and focuses it; nothing is sent until Ask is pressed.
  // The empty page offers Dana's questions verbatim from the fixed live eval set
  // (evals/live/questions.toml, dana-1 to dana-5), never one from the held-out set. They equal
  // followups.EXAMPLE_QUESTIONS, which a vague first question gets (D59; test_ui checks both).
  var EXAMPLES = [
    "Which Midwest hubs get hit worst in winter?",
    "Miami vs Houston for hurricanes and flooding",
    "How many snow days did Denver have last year?",
    "Why does Dallas keep showing up so high?",
    "Which hubs carry the most weather risk overall?",
  ];

  function chipsHtml(questions) {
    return questions.map(function (q) {
      return '<button type="button" class="chip" data-fill="' + esc(q) + '">' + esc(q) + "</button>";
    }).join("");
  }

  // D59: Ask next is decided on the server by one rule for every answer (assistant/followups.py);
  // the page only shows it. Chips only fill the box (D55).
  function followUps(a) {
    return (a.follow_ups || []).slice();
  }

  // Fix round, item 5: what the page is, said once, permanently, under the question box (FR-010:
  // the reader knows which text is computed and which is written by the model). It is not repeated
  // in the welcome: on the empty page the two copies were on screen together.
  var DISCLOSURE = "Answers come from stored NOAA data with a fixed ranking method. The table and figures are " +
    "computed by the system; the text above them is written by a language model and checked against them.";
  // Fix round, item 6: the box says what to ask on an empty page, and invites a follow-up after
  // emptyPhone and followUpPhone: fix round 2, item 4: on a phone the "+" (New conversation)
  // shares the row, so the full texts no longer fit at 390 px
  var PLACEHOLDERS = {
    empty: "Ask about a hub, a region or a hazard...", emptyPhone: "Ask about a hub or hazard...",
    followUp: "Ask a follow-up or a new question...", followUpPhone: "Ask a follow-up...",
  };

  function renderExamples() {
    return '<h2 class="empty-title">Ask about weather risk at Northline\'s freight hubs</h2>' +
      '<p class="empty-sub">Try one of these, or write your own. A click puts the question in the box; nothing is sent until you press Ask.</p>' +
      '<div class="chips">' + chipsHtml(EXAMPLES) + "</div>";
  }

  var api = { MESSAGES: MESSAGES, tokenProblem: tokenProblem, errorOutcome: errorOutcome, messagePlace: messagePlace, barView: barView, createSession: createSession, plainRefs: plainRefs, SLOW_AFTER_MS: SLOW_AFTER_MS, ASK_TIMEOUT_MS: ASK_TIMEOUT_MS, createAskLock: createAskLock, tableState: tableState, copyText: copyText, DISCLOSURE: DISCLOSURE, PLACEHOLDERS: PLACEHOLDERS, EXAMPLES: EXAMPLES, REASON_TEXT: REASON_TEXT, BASIS_TEXT: BASIS_TEXT, sourceBadge: sourceBadge, chipsHtml: chipsHtml, followUps: followUps, summaryStrip: summaryStrip, renderExamples: renderExamples, esc: esc, measureName: measureName, figureCell: figureCell, locationHtml: locationHtml, csvUrl: csvUrl, renderRanking: renderRanking, renderExplanation: renderExplanation, renderFigures: renderFigures, renderComparison: renderComparison, renderDamage: renderDamage, renderChanges: renderChanges, gapsHtml: gapsHtml, gapsNotes: gapsNotes, changeNotes: changeNotes, evidenceHtml: evidenceHtml, renderAnswer: renderAnswer };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Northline = api;
})(this);
