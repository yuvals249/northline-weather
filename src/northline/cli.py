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
    print_summary(cfg, report)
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
