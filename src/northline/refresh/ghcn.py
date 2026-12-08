"""GHCN-Daily station data: download, quality filtering and conversion to observed US units.

Values in GHCN-Daily are metric (snowfall in mm, temperature in tenths of a degree C). US
stations observe in inches and whole degrees F, so converting back recovers the observed value
(research.md R9): snowfall mm / 25.4 rounded to 0.1 in (25 mm counts as 1.0 in), temperature
rounded to whole F. A value with any quality flag becomes NULL; a trace of snow (measurement
flag T) is a valid 0.0 in. Every calendar day from `first_date` to the file's last date gets a
row, with NULL where nothing was reported, so missing days are never read as zero (FR-017).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

ELEMENTS = ("SNOW", "TMIN", "TMAX")


class StationMismatch(ValueError):
    """The configured station is missing from NCEI's list or its name differs."""


@dataclass(frozen=True)
class StationMeta:
    station_id: str
    lat: float
    lon: float
    name: str


@dataclass(frozen=True)
class ParsedStation:
    rows: list[tuple]  # (station_id, date, element, value, raw_value, qflag, mflag)
    first_date: date
    last_date: date
    reported_days: int


def station_csv_url(base_url: str, station_id: str) -> str:
    return f"{base_url.rstrip('/')}/{station_id}.csv"


def parse_stations_txt(text: str, wanted: set[str] | None = None) -> dict[str, StationMeta]:
    """Parse NCEI ghcnd-stations.txt (fixed-width) into station metadata."""
    out: dict[str, StationMeta] = {}
    for line in text.splitlines():
        if len(line) < 41:
            continue
        sid = line[0:11]
        if wanted is not None and sid not in wanted:
            continue
        out[sid] = StationMeta(
            station_id=sid,
            lat=float(line[12:20]),
            lon=float(line[21:30]),
            name=line[41:71].strip(),
        )
    return out


def check_station(stations: dict[str, StationMeta], station_id: str, expected_name: str) -> StationMeta:
    """Fail if the station is unknown to NCEI or its name differs from the configured name."""
    meta = stations.get(station_id)
    if meta is None:
        raise StationMismatch(f"station {station_id} is not in the NCEI station list")
    if meta.name != expected_name:
        raise StationMismatch(
            f"station {station_id}: NCEI name {meta.name!r} differs from configured {expected_name!r}"
        )
    return meta


def _round(value: Decimal, places: str) -> float:
    return float(value.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def convert(element: str, raw: int) -> float:
    """Convert a raw GHCN-Daily value to observed US units."""
    if element == "SNOW":
        return _round(Decimal(raw) / Decimal("25.4"), "0.1")
    if element in ("TMIN", "TMAX"):
        celsius = Decimal(raw) / 10
        return _round(celsius * 9 / 5 + 32, "1")
    raise ValueError(f"unsupported element {element}")


def _parse_value(element: str, raw_text: str, attributes: str) -> tuple[float | None, int | None, str | None, str | None]:
    raw_text = raw_text.strip()
    parts = (attributes or "").split(",")
    mflag = (parts[0].strip() if len(parts) > 0 else "") or None
    qflag = (parts[1].strip() if len(parts) > 1 else "") or None
    if raw_text == "":
        return None, None, qflag, mflag
    raw = int(raw_text)
    if qflag is not None:
        return None, raw, qflag, mflag  # failed a quality check: unknown, never zero
    if raw == -9999:
        return None, raw, qflag, mflag
    return convert(element, raw), raw, qflag, mflag


def parse_daily_csv(text: str, station_id: str, first_date: date, last_date: date | None = None) -> ParsedStation:
    """Parse an NCEI access CSV into one row per day and element from `first_date`.

    The window ends at `last_date` if given, otherwise at the last date in the file.
    """
    reader = csv.DictReader(io.StringIO(text))
    by_day: dict[date, dict[str, tuple]] = {}
    file_last: date | None = None
    for rec in reader:
        d = date.fromisoformat(rec["DATE"])
        file_last = d if file_last is None or d > file_last else file_last
        if d < first_date or (last_date is not None and d > last_date):
            continue
        by_day[d] = {
            el: _parse_value(el, rec.get(el, "") or "", rec.get(f"{el}_ATTRIBUTES", "") or "") for el in ELEMENTS
        }
    end = last_date or file_last
    if end is None or end < first_date:
        raise ValueError(f"station {station_id}: no data on or after {first_date}")
    rows: list[tuple] = []
    d = first_date
    while d <= end:
        values = by_day.get(d)
        for el in ELEMENTS:
            value, raw, qflag, mflag = values[el] if values else (None, None, None, None)
            rows.append((station_id, d.isoformat(), el, value, raw, qflag, mflag))
        d += timedelta(1)
    return ParsedStation(rows=rows, first_date=first_date, last_date=end, reported_days=len(by_day))
