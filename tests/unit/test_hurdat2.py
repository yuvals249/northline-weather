"""HURDAT2 parsing and hurricane hits (T037, research.md R11, D7), on synthetic tracks, no network.

The hub is at 26.0 N, 80.0 W. At that latitude one degree of longitude is about 53.9 nmi, so
fixes 2 degrees either side of the hub are about 108 nmi away: only the hourly interpolation
between them can find the hit.
"""

import math

import pytest

from northline.refresh.hurdat2 import (
    HurdatError, haversine_nmi, hits_for_hub, hourly_track, latest_file, parse, years_covered,
)

HUB = ("golf", 26.0, -80.0)
RULE = {"radius_nmi": 50.0, "min_wind_kt": 64.0}


def storm_text(storm_id, name, rows):
    lines = [f"{storm_id}, {name:>18}, {len(rows):>6},"]
    for day, hhmm, rec, status, lat, lon, wind in rows:
        lines.append(f"{day}, {hhmm}, {rec:>1}, {status}, {lat:>5}, {lon:>6}, {wind:>3}, -999, -999, -999, -999")
    return "\n".join(lines) + "\n"


def west_along_26n(storm_id="AL012022", name="ALPHA", winds=(100, 100), lat="26.0N"):
    return storm_text(storm_id, name, [
        ("20220928", "0000", "", "HU", lat, "78.0W", winds[0]),
        ("20220928", "0600", "", "HU", lat, "82.0W", winds[1]),
    ])


def hits(text, hub=HUB, **rule):
    return hits_for_hub(parse(text), *hub, **{**RULE, **rule})


def test_parse_reads_headers_coordinates_and_missing_wind():
    text = storm_text("AL092008", "IKE", [
        ("20080913", "0000", "", "HU", "28.3N", "94.0W", 95),
        ("20080913", "0700", "L", "HU", "29.3N", "94.7W", 95),  # landfall record, not on a 6-hour fix
        ("20080913", "1200", "", "TS", "30.3S", "95.2E", -99),
    ]) + west_along_26n()
    ike, alpha = parse(text)
    assert (ike.storm_id, ike.name, ike.year, len(ike.fixes)) == ("AL092008", "IKE", 2008, 3)
    assert ike.fixes[1].time.hour == 7 and (ike.fixes[1].lat, ike.fixes[1].lon) == (29.3, -94.7)
    assert (ike.fixes[2].lat, ike.fixes[2].lon, ike.fixes[2].wind_kt) == (-30.3, 95.2, None)
    assert alpha.storm_id == "AL012022" and years_covered([ike, alpha]) == (2008, 2022)


def test_parse_rejects_a_short_file():
    with pytest.raises(HurdatError):
        parse("AL012022, ALPHA, 3,\n20220928, 0000, , HU, 26.0N, 78.0W, 100, -999\n")


def test_haversine():
    assert haversine_nmi(26.0, -80.0, 27.0, -80.0) == pytest.approx(60.04, abs=0.01)  # one degree of latitude
    assert haversine_nmi(26.0, -80.0, 26.0, -81.0) == pytest.approx(60.04 * math.cos(math.radians(26)), abs=0.1)
    assert haversine_nmi(26.0, -80.0, 26.0, -80.0) == 0.0


def test_hourly_interpolation_finds_a_hit_between_fixes():
    (storm,) = parse(west_along_26n())
    track = hourly_track(storm)
    assert len(track) == 7 and track[3].lon == pytest.approx(-80.0) and track[3].time.hour == 3
    # both fixes are about 108 nmi away: raw fixes alone would miss the hub
    assert min(haversine_nmi(26.0, -80.0, f.lat, f.lon) for f in storm.fixes) > 100
    (hit,) = hits(west_along_26n())
    assert (hit.storm_id, hit.storm_name, hit.year, hit.hub_id) == ("AL012022", "ALPHA", 2022, "golf")
    assert hit.closest_nmi == 0.0 and hit.hit_time == "2022-09-28T03:00Z" and hit.max_wind_kt_within_radius == 100
    assert hit.row() == ("AL012022", "ALPHA", 2022, "golf", 0.0, 100, "2022-09-28T03:00Z")


def test_wind_threshold_uses_the_interpolated_wind():
    assert hits(west_along_26n(winds=(60, 60))) == []  # tropical storm strength: not a hurricane hit
    (hit,) = hits(west_along_26n(winds=(60, 70)))  # 65 kt at 03:00, over the hub
    assert hit.hit_time == "2022-09-28T03:00Z"
    assert hits(west_along_26n(winds=(60, 64))) == []  # 62 kt over the hub; 64 kt only at the far fix


def test_radius_boundary():
    # a track 0.75 degrees north passes about 45 nmi from the hub; 1.0 degree north about 60 nmi
    (near,) = hits(west_along_26n(lat="26.75N"))
    assert near.closest_nmi == pytest.approx(45.0, abs=0.1)
    assert hits(west_along_26n(lat="27.0N")) == []
    assert len(hits(west_along_26n(lat="27.0N"), radius_nmi=61.0)) == 1  # the radius comes from config


def test_closest_qualifying_point_and_max_wind_within_radius():
    # strengthens as it approaches: 64 kt is reached only after the closest point
    text = storm_text("AL022024", "BRAVO", [
        ("20241009", "0000", "", "HU", "26.0N", "77.0W", 50),
        ("20241009", "0600", "", "HU", "26.0N", "80.0W", 62),
        ("20241009", "1200", "", "HU", "26.0N", "83.0W", 110),
    ])
    (hit,) = hits(text)
    # 06:00 is over the hub but only 62 kt; 07:00 has 70 kt, half a degree (27 nmi) west
    assert hit.hit_time == "2024-10-09T07:00Z" and hit.closest_nmi == pytest.approx(27.0, abs=0.1)
    # within 50 nmi: 05:00 (60 kt), 06:00 (62), 07:00 (70); 08:00 (78 kt) is 54 nmi away
    assert hit.max_wind_kt_within_radius == 70


def test_one_hit_per_storm_and_hub_and_other_hubs():
    text = west_along_26n() + west_along_26n("AL032024", "CHARLIE")
    assert [h.storm_id for h in hits(text)] == ["AL012022", "AL032024"]
    assert hits(text, hub=("alpha", 41.0, -88.0)) == []


def test_latest_file_from_the_nhc_listing():
    html = (
        '<a href="hurdat2-1851-2023-051124.txt">x</a> <a href="hurdat2-1851-2024-040425.txt">x</a>'
        ' <a href="hurdat2-1851-2024-021825.txt">x</a> <a href="hurdat2-nepac-1949-2024-031725.txt">x</a>'
    )
    assert latest_file(html) == "hurdat2-1851-2024-040425.txt"
    # NHC also writes 8-digit release dates (MMDDYYYY)
    html2 = '<a href="hurdat2-1851-2025-02272026.txt">x</a> <a href="hurdat2-1851-2025-092326.txt">x</a>'
    assert latest_file(html2) == "hurdat2-1851-2025-092326.txt"
    with pytest.raises(HurdatError):
        latest_file("<html></html>")
