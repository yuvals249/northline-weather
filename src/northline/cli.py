"""Command line: `northline refresh | rank | serve`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from northline.config import load_config

DEFAULT_CONFIG = Path("config")
DEFAULT_SNAPSHOTS = Path("data/snapshots")
DEFAULT_CACHE = Path("var/cache")


def _cmd_refresh(args: argparse.Namespace) -> int:
    from northline.refresh.build import SourceFailed, build_snapshot, make_fetcher, print_summary

    cfg = load_config(args.config)
    fetch = make_fetcher(None if args.no_cache else args.cache, use_cache=not args.no_cache)
    try:
        report = build_snapshot(cfg, args.snapshots, fetch)
    except SourceFailed as exc:
        print(f"refresh failed, current snapshot kept: source {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # a bug or a local problem (disk, permissions): same promise, no traceback
        print(f"refresh failed, current snapshot kept: unexpected error {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print_summary(cfg, report)
    return 0


def _fmt(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _cell(f) -> str:
    if f.status == "not_applicable":
        return "not applicable"
    cov = f"{f.coverage.seasons_used}/{f.coverage.seasons_total}" if f.coverage else ""
    mark = "*" if f.status == "no_events_recorded" else ""
    value = "insufficient" if f.status == "insufficient_data" else f"{_fmt(f.value)}{mark}"
    return f"{value} ({cov})"


def _where(loc) -> str:
    text = f"station {loc.station_id} {loc.station_name} ({loc.station_county}); events: {loc.event_county}"
    return text + (" - station outside the event county (D16)" if loc.note else "")


def format_ranking(result) -> str:
    """Aligned text table of a ranking with figures, coverage, flags, location and sources."""
    measures = result.query.measures
    width = max(18, *(len(m) for m in measures))
    p = result.parameters_used
    lines = [
        f"Ranking: {p['ranking']}   Region: {p['region']['name']} ({', '.join(p['region']['hubs'])})",
        "Window: " + "; ".join(
            f"{w['label']} ({w['start']} to {w['end']}; {'winters' if period == 'winter' else 'calendar years'})"
            for period, w in p["time_windows"].items()
        ),
        "Weights: " + ", ".join(f"{m['id']}={m['weight']:.4f}" for m in p["measures"])
        + (f"   Excluded hazards: {', '.join(p['excluded_hazards'])}" if p["excluded_hazards"] else ""),
        "",
        f"{'#':>2}  {'hub':<14} {'score':>6}" + "".join(f"  {m:>{width}}" for m in measures) + "  flags",
    ]
    for row in result.rows:
        line = f"{row.rank:>2}  {row.hub_name:<14} {_fmt(row.score, 4):>6}"
        line += "".join(f"  {_cell(f):>{width}}" for f in row.figures)
        flags = [fl for fl in row.flags if not fl.startswith(("not_applicable:", "office_months_without_records:"))]
        flags += [f"tied with {', '.join(row.tied_with)}"] if row.tied_with else []
        lines.append(line + "  " + ("; ".join(flags) if flags else "-"))
    if result.not_ranked:
        lines += ["", "Not ranked (a hub is ranked only when every measure has sufficient data; blanks are never read as 0):"]
        for nr in result.not_ranked:
            line = f"    {nr.hub_name:<14} {'':>6}" + "".join(f"  {_cell(f):>{width}}" for f in nr.figures)
            lines.append(line + f"  not ranked - {nr.reason}")
    lines += [
        "",
        "Figures are seasonal averages; (n/m) = seasons meeting the completeness rule / seasons in window.",
        "* no events recorded in the window; a missing event report cannot be detected.",
        "not applicable = the hazard cannot affect the hub (configuration); it counts as 0 risk (D19).",
    ]
    gaps = {}
    for r in list(result.rows) + list(result.not_ranked):
        g = next((f.coverage.office_gaps for f in r.figures if f.coverage and f.coverage.office_gaps), None)
        if g and g.months:
            gaps[r.hub_name] = g
    if gaps:
        lines.append(
            "Storm Events months with no records at all from the hub's NWS office (D31; missing or quiet, "
            "so a 0 there is not confirmed; the months are in the JSON):"
        )
        lines.append("  " + "; ".join(f"{h} {g.wfo} {len(g.months)}" for h, g in gaps.items()))
    backups = [
        (r.hub_name, f.source.backup_station)
        for r in list(result.rows) + list(result.not_ranked)
        for f in r.figures
        if f.source.backup_station
    ]
    for hub_name, b in backups:
        lines.append(
            f"{hub_name}: {b.days_filled} days the station left blank were filled from {b.station_id} "
            f"{b.station_name} ({b.station_county}, {b.distance_km:g} km away; D29)."
        )
    rule = p["completeness_rule"]
    lines.append(
        f"Completeness rule ({rule['source']}): a season counts if >= {rule['min_day_share_per_season']:.0%} of days"
        f" have a valid value; a hub needs >= {rule['min_season_share']:.0%} of seasons."
    )
    lines.append("Sources:")
    lines += [f"  {m['id']}: {m['label']} - {m['source']}" for m in p["measures"]]
    lines.append("Where each hub's figures come from (NOAA GHCN-Daily station; NOAA Storm Events county and its zones):")
    lines += [f"  {r.hub_name}: {_where(r.location)}" for r in list(result.rows) + list(result.not_ranked)]
    lines.append(f"Method: {result.method}")
    lines.append(f"Snapshot {result.snapshot_id}, data as of {result.data_as_of}, config {result.config_version}")
    return "\n".join(lines)


def _cmd_rank(args: argparse.Namespace) -> int:
    from northline.engine.ranking import UnknownGroup, UnknownHazard, UnknownRegion, rank
    from northline.engine.seasons import WindowError
    from northline.snapshot import current_snapshot, open_snapshot

    cfg = load_config(args.config)
    snap_id = current_snapshot(args.snapshots)
    if snap_id is None:
        print(f"no data snapshot in {args.snapshots}; run 'northline refresh' first", file=sys.stderr)
        return 1
    snap = open_snapshot(args.snapshots / snap_id)
    try:
        result = rank(cfg, snap, args.group, region=args.region, exclude_hazards=args.exclude, window=args.window, year=args.year)
    except (UnknownGroup, UnknownRegion, UnknownHazard, WindowError) as exc:
        print(exc.args[0], file=sys.stderr)
        return 2
    except NotImplementedError as exc:
        print(f"{exc}; for now use --exclude hurricane", file=sys.stderr)
        return 2
    print(result.model_dump_json(indent=2) if args.json else format_ranking(result))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import os

    import uvicorn

    os.environ["NORTHLINE_CONFIG"] = str(args.config)
    os.environ["NORTHLINE_SNAPSHOTS"] = str(args.snapshots)
    uvicorn.run("northline.api.app:app_from_env", factory=True, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="northline", description="Northline hub weather risk assistant")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="configuration directory")
    parser.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS, help="snapshots directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("refresh", help="build a new data snapshot from NOAA (needs internet)")
    p.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="download cache directory")
    p.add_argument("--no-cache", action="store_true", help="download everything again")
    p.set_defaults(func=_cmd_refresh)

    p = sub.add_parser("rank", help="rank hubs by risk (offline, from the current snapshot)")
    p.add_argument("group", help="ranking group, for example 'winter'")
    p.add_argument("--region", help="region ID, for example 'midwest'")
    p.add_argument("--exclude", action="append", default=[], help="hazard to leave out (repeatable)")
    p.add_argument("--window", default="history", help="history, last_winter, calendar_year or snow_season")
    p.add_argument("--year", type=int, help="year for calendar_year or snow_season windows")
    p.add_argument("--json", action="store_true", help="print the full JSON result")
    p.set_defaults(func=_cmd_rank)

    p = sub.add_parser("serve", help="run the API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=_cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
