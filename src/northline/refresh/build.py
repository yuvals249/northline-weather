"""Build a new data snapshot from public sources (the only code that uses the network).

Steps: check every hub's station against NCEI's station list, download each station's
GHCN-Daily file, download the yearly Storm Events details files and keep only records for the
hubs' areas, compute coverage, write the manifest and publish atomically. If any source fails,
nothing is published and the current snapshot stays in use (FR-015, FR-016).
"""

from __future__ import annotations

import hashlib
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Callable

import httpx

from northline.config import Config
from northline.refresh import ghcn, hurdat2, storm_events
from northline.snapshot import SnapshotBuilder

USER_AGENT = "northline-weather-refresh/0.1"


class SourceFailed(RuntimeError):
    def __init__(self, source: str, detail: str):
        super().__init__(f"{source}: {detail}")
        self.source = source


@dataclass
class Download:
    url: str
    data: bytes
    sha256: str
    downloaded_utc: str


Fetcher = Callable[[str], Download]


def make_fetcher(cache_dir: Path | None, use_cache: bool = True, retries: int = 3) -> Fetcher:
    """HTTP GET with a simple file cache (keyed by file name) and retries."""
    client = httpx.Client(timeout=180, follow_redirects=True, headers={"User-Agent": USER_AGENT})

    def fetch(url: str) -> Download:
        cached = cache_dir / url.rstrip("/").rsplit("/", 1)[-1] if cache_dir else None
        if cached and use_cache and cached.exists() and cached.stat().st_size > 0:
            data = cached.read_bytes()
            stamp = datetime.fromtimestamp(cached.stat().st_mtime, UTC)
        else:
            last_error: Exception | None = None
            for attempt in range(retries):
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    data = resp.content
                    break
                except httpx.HTTPError as exc:  # retry transient failures
                    last_error = exc
                    time.sleep(2 * (attempt + 1))
            else:
                raise SourceFailed(url, f"download failed: {last_error}")
            stamp = datetime.now(UTC)
            if cached:
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(data)
        return Download(url, data, hashlib.sha256(data).hexdigest(), stamp.strftime("%Y-%m-%dT%H:%M:%SZ"))

    return fetch


def window_bounds(cfg: Config) -> tuple[date, int, int]:
    """Station data start date, and the first and last Storm Events years to load."""
    w = cfg.settings.windows
    first_winter = w.last_winter_start_year - w.history_seasons + 1
    first_year = w.last_calendar_year - w.history_seasons + 1
    winter_start_month = min(m for m in w.winter_months if m >= 7) if any(m >= 7 for m in w.winter_months) else 1
    station_start = min(date(first_year, 1, 1), date(first_winter, winter_start_month, 1))
    return station_start, min(first_year, first_winter), date.today().year


def winter_label(d: date, winter_months: tuple[int, ...]) -> str | None:
    if d.month not in winter_months:
        return None
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def event_types_to_load(cfg: Config) -> set[str]:
    types: set[str] = set()
    for m in cfg.measures:
        types.update(m.event_types)
    types.update(cfg.settings.damage.hurricanes.event_types)
    for t in cfg.settings.damage.station_days.values():
        types.update(t)
    return types


@dataclass
class RefreshReport:
    snapshot_id: str = ""
    path: Path | None = None
    station_coverage: dict[str, dict[str, float]] = field(default_factory=dict)
    station_last_date: dict[str, str] = field(default_factory=dict)
    event_matches: Counter = field(default_factory=Counter)  # (hub, type) -> records
    event_years: dict[int, bool] = field(default_factory=dict)
    unparseable_damage: int = 0
    hurricane_hits: list = field(default_factory=list)  # hurdat2.Hit, every hub, within the window
    hurdat2_years: tuple[int, int] | None = None
    hub_offices: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))  # hub -> wfo -> records
    office_gap_months: dict[str, list[str]] = field(default_factory=dict)  # wfo -> months with 0 records (D31)
    data_as_of: str = ""


def build_snapshot(
    cfg: Config,
    snapshots_root: Path,
    fetch: Fetcher,
    log: Callable[[str], None] = print,
) -> RefreshReport:
    report = RefreshReport()
    src = cfg.settings.sources
    station_start, first_event_year, last_event_year = window_bounds(cfg)
    sources_manifest: dict = {}

    with SnapshotBuilder(snapshots_root) as b:
        conn = b.conn
        report.snapshot_id = b.snapshot_id

        # --- GHCN-Daily ---------------------------------------------------------------
        log("GHCN-Daily: checking stations against the NCEI station list")
        try:
            stations_dl = fetch(src.ghcn_stations_url)
        except SourceFailed:
            raise
        except Exception as exc:  # pragma: no cover - network specific
            raise SourceFailed("ghcn_stations", str(exc)) from exc
        wanted = {h.station_id for h in cfg.hubs} | {h.backup_station.station_id for h in cfg.hubs if h.backup_station}
        meta = ghcn.parse_stations_txt(stations_dl.data.decode("utf-8", errors="replace"), wanted)
        station_files = {}
        for hub in cfg.hubs:
            try:
                m = ghcn.check_station(meta, hub.station_id, hub.station_name)
            except ghcn.StationMismatch as exc:
                raise SourceFailed("ghcn_stations", str(exc)) from exc
            url = ghcn.station_csv_url(src.ghcn_daily_base_url, hub.station_id)
            log(f"  {hub.id}: {hub.station_id} {m.name}")
            try:
                dl = fetch(url)
                parsed = ghcn.parse_daily_csv(dl.data.decode("utf-8", errors="replace"), hub.station_id, station_start)
            except SourceFailed:
                raise
            except Exception as exc:
                raise SourceFailed(f"ghcn_daily {hub.station_id}", str(exc)) from exc
            conn.execute(
                "INSERT OR REPLACE INTO stations VALUES (?, ?, ?, ?, ?, ?)",
                (m.station_id, m.name, m.lat, m.lon, parsed.first_date.isoformat(), parsed.last_date.isoformat()),
            )
            conn.executemany("INSERT OR REPLACE INTO daily_obs VALUES (?, ?, ?, ?, ?, ?, ?)", parsed.rows)
            report.station_last_date[hub.id] = parsed.last_date.isoformat()
            station_files[hub.station_id] = {
                "url": url,
                "sha256": dl.sha256,
                "downloaded_utc": dl.downloaded_utc,
                "rows": len(parsed.rows),
                "first_date": parsed.first_date.isoformat(),
                "last_date": parsed.last_date.isoformat(),
            }
        # backup stations (D29): only the listed elements are stored; the engine uses them only on
        # days the hub's station has no valid value
        for hub in cfg.hubs:
            bk = hub.backup_station
            if bk is None:
                continue
            try:
                m = ghcn.check_station(meta, bk.station_id, bk.station_name)
            except ghcn.StationMismatch as exc:
                raise SourceFailed("ghcn_stations", str(exc)) from exc
            url = ghcn.station_csv_url(src.ghcn_daily_base_url, bk.station_id)
            log(f"  {hub.id} backup for {', '.join(bk.elements)}: {bk.station_id} {m.name}")
            try:
                dl = fetch(url)
                parsed = ghcn.parse_daily_csv(dl.data.decode("utf-8", errors="replace"), bk.station_id, station_start)
            except SourceFailed:
                raise
            except Exception as exc:
                raise SourceFailed(f"ghcn_daily {bk.station_id}", str(exc)) from exc
            conn.execute(
                "INSERT OR REPLACE INTO stations VALUES (?, ?, ?, ?, ?, ?)",
                (m.station_id, m.name, m.lat, m.lon, parsed.first_date.isoformat(), parsed.last_date.isoformat()),
            )
            kept = [r for r in parsed.rows if r[2] in bk.elements]
            conn.executemany("INSERT OR REPLACE INTO daily_obs VALUES (?, ?, ?, ?, ?, ?, ?)", kept)
            station_files[bk.station_id] = {
                "url": url,
                "sha256": dl.sha256,
                "downloaded_utc": dl.downloaded_utc,
                "rows": len(kept),
                "first_date": parsed.first_date.isoformat(),
                "last_date": parsed.last_date.isoformat(),
                "backup_for": {"hub": hub.id, "elements": list(bk.elements)},
            }
        sources_manifest["ghcn_daily"] = {
            "station_list": {"url": src.ghcn_stations_url, "sha256": stations_dl.sha256},
            "stations": station_files,
            "first_date": min(f["first_date"] for f in station_files.values()),
            "last_date": min(f["last_date"] for f in station_files.values()),
        }

        # --- Storm Events -------------------------------------------------------------
        log(f"Storm Events: years {first_event_year}-{last_event_year}")
        try:
            index = fetch(src.storm_events_base_url)
        except SourceFailed:
            raise
        except Exception as exc:  # pragma: no cover
            raise SourceFailed("storm_events_index", str(exc)) from exc
        files = storm_events.latest_details_files(index.data.decode("utf-8", errors="replace"))
        types = event_types_to_load(cfg)
        event_files = {}
        last_event_date: str | None = None
        office_months: Counter = Counter()
        loaded_years: list[int] = []
        for year in range(first_event_year, last_event_year + 1):
            name = files.get(year)
            if name is None:
                conn.execute("INSERT INTO event_years VALUES (?, NULL, 0, 0)", (year,))
                report.event_years[year] = False
                log(f"  {year}: no file published")
                continue
            url = src.storm_events_base_url.rstrip("/") + "/" + name
            try:
                dl = fetch(url)
                result = storm_events.filter_details(storm_events.decompress(dl.data), name, list(cfg.hubs), types)
            except SourceFailed:
                raise
            except Exception as exc:
                raise SourceFailed(f"storm_events {name}", str(exc)) from exc
            conn.executemany(
                "INSERT OR REPLACE INTO events (event_id, hub_id, event_type, begin_date, end_date, state, cz_type,"
                " cz_fips, cz_name, source_file, damage_property_usd, damage_crops_usd)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                result.rows,
            )
            conn.execute("INSERT INTO event_years VALUES (?, ?, 1, ?)", (year, name, len(result.rows)))
            report.event_years[year] = True
            report.unparseable_damage += result.unparseable_damage
            office_months.update(result.office_months)
            loaded_years.append(year)
            for (hub_id, wfo), n in result.hub_offices.items():
                report.hub_offices[hub_id][wfo] += n
            for (hub_id, etype, _), n in result.matched.items():
                report.event_matches[(hub_id, etype)] += n
            if result.last_begin_date and (last_event_date is None or result.last_begin_date > last_event_date):
                last_event_date = result.last_begin_date
            event_files[str(year)] = {
                "url": url,
                "sha256": dl.sha256,
                "downloaded_utc": dl.downloaded_utc,
                "records_read": result.records_read,
                "rows": len(result.rows),
            }
            log(f"  {year}: {result.records_read} records read, {len(result.rows)} kept")
        # every month of every loaded year up to the last record, per configured office, with
        # its record count; 0 means the office has no records of any kind that month (D31)
        last_month = (last_event_date or "")[:7]
        rows = [
            (wfo, f"{y}-{m:02d}", office_months[(wfo, f"{y}-{m:02d}")])
            for wfo in sorted({h.wfo for h in cfg.hubs})
            for y in loaded_years
            for m in range(1, 13)
            if f"{y}-{m:02d}" <= last_month
        ]
        conn.executemany("INSERT INTO office_months VALUES (?, ?, ?)", rows)
        report.office_gap_months = {
            wfo: [month for w, month, n in rows if w == wfo and n == 0] for wfo in sorted({h.wfo for h in cfg.hubs})
        }
        sources_manifest["storm_events"] = {
            "index_url": src.storm_events_base_url,
            "files": event_files,
            "first_date": f"{first_event_year}-01-01",
            "last_date": last_event_date,
            "unparseable_damage_values": report.unparseable_damage,
        }

        # --- HURDAT2 -------------------------------------------------------------------
        hurricane = next((m for m in cfg.measures if m.kind == "hurricane"), None)
        if hurricane is not None:
            log("HURDAT2: Atlantic best track")
            base = src.hurdat2_base_url.rstrip("/") + "/"
            try:
                listing = fetch(base)
                name = hurdat2.latest_file(listing.data.decode("utf-8", errors="replace"))
                dl = fetch(base + name)
                storms = hurdat2.parse(dl.data.decode("utf-8", errors="replace"))
                first_storm_year, last_storm_year = hurdat2.years_covered(storms)
            except SourceFailed:
                raise
            except Exception as exc:
                raise SourceFailed("hurdat2", str(exc)) from exc
            # hits are computed for every hub, so a hit at a hub configured as not applicable is
            # reported at refresh (D7); the engine reads only the applicable hubs' hits
            for hub in cfg.hubs:
                for hit in hurdat2.hits_for_hub(storms, hub.id, hub.lat, hub.lon, hurricane.radius_nmi, hurricane.threshold):
                    if hit.year >= min(first_event_year, station_start.year):
                        report.hurricane_hits.append(hit)
            conn.executemany("INSERT INTO hurricane_hits VALUES (?, ?, ?, ?, ?, ?, ?)", [h.row() for h in report.hurricane_hits])
            report.hurdat2_years = (first_storm_year, last_storm_year)
            sources_manifest["hurdat2"] = {
                "url": base + name,
                "sha256": dl.sha256,
                "downloaded_utc": dl.downloaded_utc,
                "storms": len(storms),
                "first_year": first_storm_year,
                "last_year": last_storm_year,
                "hits": len(report.hurricane_hits),
                "rule": f"center within {hurricane.radius_nmi:g} nmi of the hub's station at {hurricane.threshold:g} kt or more",
            }
            log(f"  {name}: {len(storms)} storms, {first_storm_year}-{last_storm_year}, {len(report.hurricane_hits)} hits")

        # --- coverage report ----------------------------------------------------------
        winter_months = cfg.settings.windows.winter_months
        for hub in cfg.hubs:
            sid = hub.station_id
            for measure in cfg.measures:
                if measure.kind != "station":
                    continue
                counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
                bk = hub.backup_station
                backup_id = bk.station_id if bk and measure.element in bk.elements else ""
                # the backup station fills only days the hub's station has no valid value (D29)
                for d_text, value in conn.execute(
                    "SELECT p.date, COALESCE(p.value, b.value) FROM daily_obs p LEFT JOIN daily_obs b"
                    " ON b.station_id = ? AND b.element = p.element AND b.date = p.date"
                    " WHERE p.station_id = ? AND p.element = ?",
                    (backup_id, sid, measure.element),
                ):
                    d = date.fromisoformat(d_text)
                    label = winter_label(d, winter_months) if measure.period == "winter" else str(d.year)
                    if label is None:
                        continue
                    counts[label][1] += 1
                    if value is not None:
                        counts[label][0] += 1
                rows = [
                    (hub.id, measure.id, label, valid, expected, round(valid / expected, 4))
                    for label, (valid, expected) in sorted(counts.items())
                ]
                conn.executemany("INSERT INTO coverage_report VALUES (?, ?, ?, ?, ?, ?)", rows)
            share = {}
            for element in ghcn.ELEMENTS:
                valid, total = conn.execute(
                    "SELECT COUNT(value), COUNT(*) FROM daily_obs WHERE station_id = ? AND element = ?", (sid, element)
                ).fetchone()
                share[element] = round(valid / total, 4) if total else 0.0
            report.station_coverage[hub.id] = share

        last_dates = [sources_manifest["ghcn_daily"]["last_date"]]
        if last_event_date:
            last_dates.append(last_event_date)
        report.data_as_of = min(last_dates)
        manifest = {
            "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data_as_of": report.data_as_of,
            "config_version": cfg.version,
            "sources": sources_manifest,
            "coverage_summary": report.station_coverage,
            "event_years": {str(y): loaded for y, loaded in report.event_years.items()},
        }
        report.path = b.publish(manifest)
    return report


def print_summary(cfg: Config, report: RefreshReport, out=None) -> None:
    out = out or sys.stdout  # looked up at call time, so redirected output is honoured
    print(f"\nSnapshot {report.snapshot_id} published, data as of {report.data_as_of}", file=out)
    print("\nStation coverage over the whole download (share of days with a valid value):", file=out)
    print(f"  {'hub':<12} {'SNOW':>6} {'TMIN':>6} {'TMAX':>6}  last date", file=out)
    for hub in cfg.hubs:
        c = report.station_coverage.get(hub.id, {})
        print(
            f"  {hub.id:<12} {c.get('SNOW', 0):>6.1%} {c.get('TMIN', 0):>6.1%} {c.get('TMAX', 0):>6.1%}"
            f"  {report.station_last_date.get(hub.id, '')}",
            file=out,
        )
    missing = [y for y, ok in report.event_years.items() if not ok]
    print(f"\nStorm Events years loaded: {sum(report.event_years.values())}; missing: {missing or 'none'}", file=out)
    print("Matched Storm Events records per hub and type:", file=out)
    for hub in cfg.hubs:
        parts = [f"{t}={n}" for (h, t), n in sorted(report.event_matches.items()) if h == hub.id]
        print(f"  {hub.id:<12} {', '.join(parts) if parts else 'none'}", file=out)
    print(f"Unparseable damage values: {report.unparseable_damage}", file=out)
    if report.hurdat2_years:
        print(f"\nHURDAT2 storm years {report.hurdat2_years[0]}-{report.hurdat2_years[1]}; hurricane hits per hub:", file=out)
        for hub in cfg.hubs:
            mine = [h for h in report.hurricane_hits if h.hub_id == hub.id]
            applies = "hurricane" not in hub.hazards_not_applicable
            note = "" if applies or not mine else "  <- hits at a hub configured as not applicable (check D7)"
            names = ", ".join(f"{h.storm_name} {h.year}" for h in mine)
            print(f"  {hub.id:<12} {'applies' if applies else 'n/a':<8} {len(mine):>3}  {names}{note}", file=out)
    print("\nNWS offices (D31): records of the kept types per office, and months with no records at all:", file=out)
    for hub in cfg.hubs:
        offices = report.hub_offices.get(hub.id, Counter())
        other = {w: n for w, n in offices.items() if w != hub.wfo}
        warn = f"  <- also records from {other} (check wfo in hubs.toml)" if other else ""
        gaps = report.office_gap_months.get(hub.wfo, [])
        print(f"  {hub.id:<12} {hub.wfo} {offices.get(hub.wfo, 0):>5} records; {len(gaps)} months with none{warn}", file=out)
