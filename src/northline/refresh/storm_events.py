"""NOAA Storm Events: list the yearly details files, filter to hub areas, parse damage.

Each record states its own area type (CZ_TYPE): a county record (C) matches a hub on state and
county FIPS; a zone record (Z) matches on state FIPS and zone name. We never assume which event
types are county- or zone-based (research.md R10). Narrative columns are never kept. Damage
strings ("25.00K", "1.2M", "0.5B", "0") become US dollars; a blank or unparseable value stays
None, meaning "not reported", never 0 (FR-011a).
"""

from __future__ import annotations

import csv
import gzip
import io
import re
from collections import Counter
from dataclasses import dataclass, field

from northline.config import Hub

DETAILS_RE = re.compile(r"StormEvents_details-ftp_v1\.0_d(\d{4})_c(\d{8})\.csv\.gz")
_DAMAGE_RE = re.compile(r"^\s*(\d+(?:\.\d*)?|\.\d+)\s*([KMB]?)\s*$", re.IGNORECASE)
_MULTIPLIER = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def latest_details_files(index_html: str) -> dict[int, str]:
    """From the NCEI directory listing, the newest details file name per data year."""
    best: dict[int, tuple[str, str]] = {}
    for match in DETAILS_RE.finditer(index_html):
        year, created = int(match.group(1)), match.group(2)
        if year not in best or created > best[year][0]:
            best[year] = (created, match.group(0))
    return {year: name for year, (_, name) in sorted(best.items())}


def parse_damage(text: str | None) -> float | None:
    """'25.00K' -> 25000.0; '' -> None (not reported); unparseable -> None."""
    if text is None or text.strip() == "":
        return None
    m = _DAMAGE_RE.match(text)
    if not m:
        return None
    return round(float(m.group(1)) * _MULTIPLIER[m.group(2).upper()], 2)


def _is_unparseable(text: str | None) -> bool:
    return text is not None and text.strip() != "" and parse_damage(text) is None


def _ymd(yearmonth: str, day: str) -> str:
    ym = yearmonth.strip()
    return f"{ym[:4]}-{ym[4:6]}-{int(day):02d}"


@dataclass
class HubArea:
    hub_id: str
    state_fips: str
    county_fips: str  # 3 digits
    zones: frozenset[str]

    @classmethod
    def from_hub(cls, hub: Hub) -> "HubArea":
        return cls(
            hub_id=hub.id,
            state_fips=hub.county_fips[:2],
            county_fips=hub.county_fips[2:],
            zones=frozenset(z.strip().upper() for z in hub.zones),
        )


@dataclass
class EventsFileResult:
    rows: list[tuple] = field(default_factory=list)
    # (event_id, hub_id, event_type, begin_date, end_date, state, cz_type, cz_fips, cz_name,
    #  source_file, damage_property_usd, damage_crops_usd)
    matched: Counter = field(default_factory=Counter)  # (hub_id, event_type, year) -> records
    unparseable_damage: int = 0
    records_read: int = 0
    last_begin_date: str | None = None  # latest begin date of any record in the file
    office_months: Counter = field(default_factory=Counter)  # (wfo, "YYYY-MM") -> records of any type (D31)
    hub_offices: Counter = field(default_factory=Counter)  # (hub_id, wfo) -> records of the kept types


def match_hubs(record: dict, areas: list[HubArea]) -> list[str]:
    """Hub IDs this record belongs to, by its own CZ_TYPE."""
    cz_type = (record.get("CZ_TYPE") or "").strip().upper()
    state_fips = (record.get("STATE_FIPS") or "").strip().zfill(2)
    cz_fips = (record.get("CZ_FIPS") or "").strip().zfill(3)
    cz_name = (record.get("CZ_NAME") or "").strip().upper()
    hubs = []
    for a in areas:
        if a.state_fips != state_fips:
            continue
        if cz_type == "C" and a.county_fips == cz_fips:
            hubs.append(a.hub_id)
        elif cz_type == "Z" and cz_name in a.zones:
            hubs.append(a.hub_id)
    return hubs


def filter_details(csv_text: str, source_file: str, hubs: list[Hub], event_types: set[str]) -> EventsFileResult:
    """Keep records of `event_types` that match a hub's county or zones, and count every record
    of the hubs' NWS offices by month, whatever its type or area (D31)."""
    areas = [HubArea.from_hub(h) for h in hubs]
    offices = {h.wfo for h in hubs}
    result = EventsFileResult()
    for rec in csv.DictReader(io.StringIO(csv_text)):
        result.records_read += 1
        wfo = (rec.get("WFO") or "").strip().upper()
        ym = (rec.get("BEGIN_YEARMONTH") or "").strip()
        if wfo in offices and len(ym) == 6:
            result.office_months[(wfo, f"{ym[:4]}-{ym[4:]}")] += 1
        try:
            any_begin = _ymd(rec["BEGIN_YEARMONTH"], rec["BEGIN_DAY"])
            if result.last_begin_date is None or any_begin > result.last_begin_date:
                result.last_begin_date = any_begin
        except (KeyError, ValueError):
            pass
        etype = (rec.get("EVENT_TYPE") or "").strip()
        if etype not in event_types:
            continue
        hub_ids = match_hubs(rec, areas)
        if not hub_ids:
            continue
        prop_text, crop_text = rec.get("DAMAGE_PROPERTY"), rec.get("DAMAGE_CROPS")
        result.unparseable_damage += _is_unparseable(prop_text) + _is_unparseable(crop_text)
        begin = _ymd(rec["BEGIN_YEARMONTH"], rec["BEGIN_DAY"])
        end = _ymd(rec["END_YEARMONTH"], rec["END_DAY"])
        for hub_id in hub_ids:
            result.rows.append(
                (
                    int(rec["EVENT_ID"]),
                    hub_id,
                    etype,
                    begin,
                    end,
                    (rec.get("STATE") or "").strip(),
                    (rec.get("CZ_TYPE") or "").strip().upper(),
                    (rec.get("CZ_FIPS") or "").strip().zfill(3),
                    (rec.get("CZ_NAME") or "").strip().upper(),
                    source_file,
                    parse_damage(prop_text),
                    parse_damage(crop_text),
                )
            )
            result.matched[(hub_id, etype, int(begin[:4]))] += 1
            result.hub_offices[(hub_id, wfo)] += 1
    return result


def decompress(data: bytes) -> str:
    return gzip.decompress(data).decode("utf-8", errors="replace")
