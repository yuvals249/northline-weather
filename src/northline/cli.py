"""Command line: `northline refresh | rank | serve | eval`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from northline.config import Config, load_config
from northline.env import EnvError, RuntimeEnv, api_key, apply_overrides, read_env

# Code defaults, used when neither a flag nor a variable is set (D48).
DEFAULT_CONFIG = Path("config")
DEFAULT_SNAPSHOTS = Path("data/snapshots")
DEFAULT_CACHE = Path("var/cache")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def resolve(args: argparse.Namespace, env: RuntimeEnv) -> argparse.Namespace:
    """Fill each unset flag from its variable, then from the code default: flag > variable > default."""
    args.config = args.config or env.config or DEFAULT_CONFIG
    args.snapshots = args.snapshots or env.snapshots or DEFAULT_SNAPSHOTS
    if hasattr(args, "cache"):
        args.cache = args.cache or env.cache_dir or DEFAULT_CACHE
    if hasattr(args, "host"):
        args.host = args.host or env.host or DEFAULT_HOST
        args.port = args.port or env.port or DEFAULT_PORT
    args.env = env
    return args


def _load(args: argparse.Namespace) -> Config:
    return apply_overrides(load_config(args.config), args.env)


def _cmd_refresh(args: argparse.Namespace) -> int:
    from northline.refresh.build import SourceFailed, build_snapshot, make_fetcher, print_summary

    cfg = _load(args)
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

    cfg = _load(args)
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
    """Start the API after the startup checks (D49): no tokens stops it; no xAI key only disables
    the assistant, so the structured endpoints, rankings and CSV still work."""
    import uvicorn

    from northline.api.app import create_app

    env: RuntimeEnv = args.env
    if not env.tokens:
        print(
            "configuration error: NORTHLINE_TOKENS is not set; serve needs at least one user:token pair "
            "(see .env.example)",
            file=sys.stderr,
        )
        return 2
    cfg = _load(args)
    llm = cfg.settings.llm
    try:
        app = create_app(config_dir=args.config, snapshots_root=args.snapshots, env=env)
    except (OSError, RuntimeError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    snap = app.state.snapshot
    print(
        f"northline serve: config {args.config} (version {cfg.version}); snapshots {args.snapshots}, "
        f"serving {snap.snapshot_id} (data as of {snap.data_as_of}{', pinned' if app.state.snapshot_pinned else ''}); "
        f"audit log {app.state.audit.directory}",
        file=sys.stderr,
    )
    print(
        f"northline serve: model {llm.model} at {llm.base_url}, timeout {llm.timeout_seconds:g} s per request and "
        f"{llm.question_budget_seconds:g} s per question (D57); "
        f"{cfg.settings.limits.max_questions_per_user_per_day} questions per user per day; "
        f"{len(set(env.tokens.values()))} user(s) can sign in",
        file=sys.stderr,
    )
    if llm.provider == "xai" and not api_key(llm.api_key_env):
        print(
            f"warning: {llm.api_key_env} is not set, so the assistant is disabled: POST /v1/ask answers that it "
            "is unavailable. Rankings, figures, explanations, comparisons, damage, changes and the CSV export work.",
            file=sys.stderr,
        )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    """Offline: the pytest suite. --live: the questions in evals/live/questions.toml against the
    configured provider (or --model), saved in full to evals/results/ (D40)."""
    import subprocess
    from datetime import UTC, datetime

    if not args.live:
        return subprocess.call([sys.executable, "-m", "pytest", "-q", *args.pytest_args])

    from northline import live_eval
    from northline.assistant.providers.xai_responses import XAIResponsesProvider
    from northline.snapshot import current_snapshot, open_snapshot

    cfg = _load(args)
    llm = cfg.settings.llm.model_copy(update={"model": args.model}) if args.model else cfg.settings.llm
    if llm.provider != "xai":
        print(f"the live eval needs a real provider; [llm].provider is {llm.provider!r}", file=sys.stderr)
        return 2
    if not api_key(llm.api_key_env):
        print(f"{llm.api_key_env} is not set; the live eval needs it (uv run --env-file .env ...)", file=sys.stderr)
        return 2
    sid = current_snapshot(args.snapshots)
    if sid is None:
        print(f"no data snapshot in {args.snapshots}; run 'northline refresh' first", file=sys.stderr)
        return 2
    snap_path = args.snapshots / sid
    cases, pricing = live_eval.load_questions(args.questions)
    if args.only:
        unknown = set(args.only) - {c["id"] for c in cases}
        if unknown:
            print(f"unknown case ids: {sorted(unknown)}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c["id"] in args.only]
    price = pricing.get(llm.model)
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    snap = open_snapshot(snap_path)
    meta = live_eval.run_meta(cfg, snap, llm.model, args.questions, args.repeat, price, commit)
    print(f"Live eval: {len(cases)} cases x {args.repeat} on {llm.model}, snapshot {sid}")
    runs = live_eval.run_eval(cfg, snap_path, lambda: XAIResponsesProvider(llm), cases, price, args.repeat, args.workers)
    groups = live_eval.consistency(cases, runs)
    meta["finished_utc"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    print()
    print(live_eval.summary_table(cases, runs, groups))
    tot = live_eval.totals(runs, groups)
    print(f"\nCase runs passed: {tot['case_runs_passed']}/{tot['case_runs']}; same-answer groups "
          f"{tot['same_answer_groups_passed']}/{tot['same_answer_groups']}; cost ${tot['cost_usd']}")
    if not args.no_save:
        label = None if args.questions.stem == "questions" else args.questions.stem
        md, jl = live_eval.write_results(args.out, llm.model, meta, cases, runs, groups, label)
        print(f"Saved {md} and {jl}")
    return 0 if tot["case_runs_passed"] == tot["case_runs"] and tot["same_answer_groups_passed"] == tot["same_answer_groups"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="northline", description="Northline hub weather risk assistant")
    parser.add_argument("--config", type=Path, help="configuration directory (NORTHLINE_CONFIG; default config)")
    parser.add_argument(
        "--snapshots", type=Path, help="snapshots directory (NORTHLINE_SNAPSHOTS; default data/snapshots)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("refresh", help="build a new data snapshot from NOAA (needs internet)")
    p.add_argument("--cache", type=Path, help="download cache directory (NORTHLINE_CACHE_DIR; default var/cache)")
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

    p = sub.add_parser("eval", help="offline: run the test suite; --live: the fixed questions against the model")
    p.add_argument("--live", action="store_true", help="ask the configured model (needs the API key)")
    p.add_argument("--model", help="model to use instead of [llm].model, for example grok-4.3")
    p.add_argument("--repeat", type=int, default=1, help="runs per case (pass rate = passes / runs)")
    p.add_argument("--workers", type=int, default=4, help="cases run in parallel")
    p.add_argument("--only", nargs="+", help="case ids to run")
    p.add_argument("--questions", type=Path, default=Path("evals/live/questions.toml"))
    p.add_argument("--out", type=Path, default=Path("evals/results"), help="where results are saved (D40)")
    p.add_argument("--no-save", action="store_true", help="print only; do not write the results files")
    p.add_argument("pytest_args", nargs="*", help="extra pytest arguments (offline mode)")
    p.set_defaults(func=_cmd_eval)

    p = sub.add_parser("serve", help="run the API")
    p.add_argument("--host", help="address to listen on (NORTHLINE_HOST; default 127.0.0.1)")
    p.add_argument("--port", type=int, help="port to listen on (NORTHLINE_PORT; default 8000)")
    p.set_defaults(func=_cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        env = read_env()
    except EnvError as exc:  # names the variable, never its value
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    for name in env.unknown:
        print(f"warning: unknown variable {name} ignored (see .env.example for the variables in use)", file=sys.stderr)
    try:
        return args.func(resolve(args, env))
    except EnvError as exc:  # an override the config rejects (D57 amended), named, never its value
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
