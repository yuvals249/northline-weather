"""HURDAT2 Atlantic best track: parse storms and find hurricane hits per hub (research.md R11, D7).

A storm hits a hub if any point on its track, linearly interpolated to hourly positions between
best-track fixes, lies within `radius_nmi` nautical miles of the hub's station with maximum
sustained winds of `min_wind_kt` or more (configured: 50 nmi and 64 kt). Distance is the
haversine great-circle distance. One hit per storm and hub, with:

- `closest_nmi` and `hit_time`: the closest qualifying hourly point (within the radius at hit
  strength; the earliest if two are equally close), time in UTC as "YYYY-MM-DDTHH:MMZ";
- `max_wind_kt_within_radius`: the highest interpolated wind at any hourly point within the
  radius (rounded to whole knots).

The file format (NHC, "hurdat2-format" PDF): a header line "AL092008, IKE, 51," followed by that
many data lines "20080913, 0700, L, HU, 29.3N, 94.7W, 95, 952, ...". Only the date, time,
latitude, longitude and maximum wind are used. A missing wind (-99) is never read as a value: an
hour next to a fix with no wind has no wind, so it cannot qualify.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

EARTH_RADIUS_NMI = 3440.065  # mean Earth radius in nautical miles
_HEADER = re.compile(r"^\s*([A-Z]{2}\d{6})\s*,\s*([^,]*?)\s*,\s*(\d+)\s*,")
_FILE_NAME = re.compile(r'href="(hurdat2-1851-(\d{4})-(\d{6}|\d{8})\.txt)"')


class HurdatError(ValueError):
    pass


@dataclass(frozen=True)
class Fix:
    time: datetime  # UTC
    lat: float
    lon: float
    wind_kt: float | None  # None when the file says -99 (unknown)


@dataclass(frozen=True)
class Storm:
    storm_id: str  # for example AL092008
    name: str
    year: int
    fixes: tuple[Fix, ...]


@dataclass(frozen=True)
class Hit:
    storm_id: str
    storm_name: str
    year: int
    hub_id: str
    closest_nmi: float
    max_wind_kt_within_radius: int
    hit_time: str  # "YYYY-MM-DDTHH:MMZ", UTC

    def row(self) -> tuple:
        return (
            self.storm_id,
            self.storm_name,
            self.year,
            self.hub_id,
            self.closest_nmi,
            self.max_wind_kt_within_radius,
            self.hit_time,
        )


def _coord(text: str) -> float:
    text = text.strip()
    value, hemi = float(text[:-1]), text[-1].upper()
    if hemi not in "NSEW":
        raise HurdatError(f"bad coordinate {text!r}")
    return -value if hemi in "SW" else value


def parse(text: str) -> list[Storm]:
    """All storms in a HURDAT2 file, in file order."""
    storms: list[Storm] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = _HEADER.match(line)
        if not m:
            raise HurdatError(f"line {i + 1}: expected a storm header, got {line[:40]!r}")
        storm_id, name, count = m.group(1), m.group(2), int(m.group(3))
        fixes = []
        for j in range(i + 1, i + 1 + count):
            if j >= len(lines):
                raise HurdatError(f"storm {storm_id}: file ends after {j - i - 1} of {count} data lines")
            parts = [p.strip() for p in lines[j].split(",")]
            try:
                when = datetime.strptime(parts[0] + parts[1].zfill(4), "%Y%m%d%H%M")
                wind = int(parts[6])
            except (ValueError, IndexError) as exc:
                raise HurdatError(f"line {j + 1}: {exc}") from exc
            fixes.append(Fix(when, _coord(parts[4]), _coord(parts[5]), None if wind < 0 else float(wind)))
        storms.append(Storm(storm_id, name, int(storm_id[4:]), tuple(fixes)))
        i += 1 + count
    return storms


def haversine_nmi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_NMI * math.asin(min(1.0, math.sqrt(a)))


def hourly_track(storm: Storm) -> list[Fix]:
    """Positions and winds every hour from the first fix to the last, linear between fixes.

    Fixes that are not on the hour (landfall records such as 0730) are kept as they are, so the
    track passes through every best-track point."""
    points: list[Fix] = []
    fixes = sorted(storm.fixes, key=lambda f: f.time)
    for a, b in zip(fixes, fixes[1:]):
        span = (b.time - a.time).total_seconds()
        if span <= 0:
            continue
        points.append(a)
        t = a.time.replace(minute=0) + timedelta(hours=1)
        while t < b.time:
            f = (t - a.time).total_seconds() / span
            wind = None if a.wind_kt is None or b.wind_kt is None else a.wind_kt + f * (b.wind_kt - a.wind_kt)
            points.append(Fix(t, a.lat + f * (b.lat - a.lat), a.lon + f * (b.lon - a.lon), wind))
            t += timedelta(hours=1)
    if fixes:
        points.append(fixes[-1])
    return points


def hits_for_hub(
    storms: list[Storm], hub_id: str, lat: float, lon: float, radius_nmi: float, min_wind_kt: float
) -> list[Hit]:
    hits: list[Hit] = []
    for storm in storms:
        within = []
        for p in hourly_track(storm):
            d = haversine_nmi(lat, lon, p.lat, p.lon)
            if d <= radius_nmi:
                within.append((p, d))
        qualifying = [(p, d) for p, d in within if p.wind_kt is not None and p.wind_kt >= min_wind_kt]
        if not qualifying:
            continue
        best, dist = min(qualifying, key=lambda pd: (pd[1], pd[0].time))
        max_wind = max(p.wind_kt for p, _ in within if p.wind_kt is not None)
        hits.append(
            Hit(
                storm_id=storm.storm_id,
                storm_name=storm.name,
                year=best.time.year,
                hub_id=hub_id,
                closest_nmi=round(dist, 1),
                max_wind_kt_within_radius=int(math.floor(max_wind + 0.5)),
                hit_time=best.time.strftime("%Y-%m-%dT%H:%MZ"),
            )
        )
    return hits


def latest_file(index_html: str) -> str:
    """The newest Atlantic HURDAT2 file named in the NHC directory listing
    (hurdat2-1851-YYYY-MMDDYY.txt, or MMDDYYYY in some releases): the latest last season, then
    the latest release date."""
    found = []
    for name, last_year, stamp in _FILE_NAME.findall(index_html):
        mm, dd, yy = stamp[:2], stamp[2:4], stamp[4:]
        found.append((int(last_year), (yy if len(yy) == 4 else f"20{yy}") + mm + dd, name))
    if not found:
        raise HurdatError("no hurdat2-1851-YYYY-MMDDYY.txt file in the NHC listing")
    return max(found)[2]


def years_covered(storms: list[Storm]) -> tuple[int, int]:
    """First and last storm years in the file (the basis of hurricane coverage)."""
    if not storms:
        raise HurdatError("the file has no storms")
    years = [s.year for s in storms]
    return min(years), max(years)
